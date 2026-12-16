"""Process-local, per-login OAuth grants and single-flight reads in the trial lab."""
from contextlib import contextmanager
from dataclasses import dataclass, field
from secrets import compare_digest, token_urlsafe
from threading import RLock
from time import monotonic, sleep
from urllib.parse import urlencode

from app.external import trial_readers as readers
from app.services.common import DomainError


def invalid():
    return DomainError(409, "AUTH_CHANGED", "授权已变化或过期，请重新授权和预检。")


@dataclass
class Schedule:
    mode: str
    minutes: int
    due: float = field(default_factory=monotonic)
    result: dict | None = None
    paused: bool = False
    key: str = ""
    lease: str = ""

    def status(self):
        return dict(minutes=self.minutes, paused=self.paused, result=self.result,
                    next_seconds=None if self.paused else max(0, int(self.due - monotonic())))


@dataclass
class Channel:
    created: float = field(default_factory=monotonic)
    revision: str = "startup"
    mode: str = "startup"
    config: readers.Credentials | None = None
    deadline: float = 0
    pending: tuple[float, str, str | None, str | None] | None = None
    exchanging: str | None = None
    busy: bool = False
    schedule: Schedule | None = None

    def reset(self, mode):
        self.pending = self.exchanging = self.config = None
        self.schedule = None
        self.deadline = 0
        self.mode, self.revision = mode, token_urlsafe(24)

    def check(self, revision):
        if revision != self.revision or self.mode in ("expired", "off"):
            raise invalid()


class Sessions:
    def __init__(self):
        self.channels = {}
        self.lock = RLock()

    def logout(self, session):
        with self.lock:
            for provider in ("feishu", "douyin"):
                self.channels.pop((session, provider), None)

    @contextmanager
    def channel(self, key):
        with self.lock:
            now = monotonic()
            for k, row in list(self.channels.items()):
                if now - row.created >= 8 * 3600:
                    del self.channels[k]
                elif row.deadline and row.deadline <= now:
                    # Expiry of the old token must not invalidate a fresh authorization in progress.
                    row.schedule = None
                    row.config, row.deadline, row.mode = None, 0, "expired"
                elif row.pending and row.pending[0] <= now:
                    row.pending = None
            yield self.channels.setdefault(key, Channel())

    def status(self, key, config, origin):
        with self.channel(key) as row:
            provider = key[1]
            startup = config.available()[provider]
            return dict(grant=row.revision, schedule=row.schedule.status() if row.schedule else None, mode=row.mode, busy=row.busy, startup=startup,
                        oauth=bool(origin and readers.client(config, provider)),
                        available=row.mode == "oauth" or (row.mode == "startup" and startup),
                        remaining=max(0, int(row.deadline - monotonic())))

    def due(self):
        with self.lock:
            return [(key, row.schedule) for key, row in self.channels.items()
                    if row.schedule and not row.busy and not row.schedule.paused and row.schedule.due <= monotonic()]

    def start(self, key, config, origin, simulate):
        provider = key[1]
        path = "/connections/callback/" + provider
        state = token_urlsafe(32)
        if simulate:
            code = token_urlsafe(24)
            url = path + "?" + urlencode(dict(state=state, code=code))
            redirect = None
        else:
            if not origin or not readers.client(config, provider):
                raise DomainError(409, "NOT_CONFIGURED", "请在本机演练启动器配置授权应用。")
            redirect = origin + path
            url = readers.authorize_url(config, provider, redirect, state)
            code = None
        with self.channel(key) as row:
            row.exchanging = None
            row.pending = (monotonic() + 300, state, code, redirect)
        return url

    def consume(self, key, state, code):
        with self.channel(key) as row:
            if not row.pending or not compare_digest(row.pending[1], state):
                raise invalid()
            deadline, _, mock, redirect = row.pending
            row.pending = None
            if not code or (mock and not compare_digest(mock.encode(), code.encode())):
                raise DomainError(422, "DENIED", "授权已取消或回调无效。")
            row.exchanging = state
            return deadline, redirect

    def finish(self, key, state, deadline, config, ttl):
        with self.channel(key) as row:
            if row.exchanging != state or deadline <= monotonic():
                raise invalid()
            row.reset("oauth" if config else "mock")
            row.config = config
            row.deadline = monotonic() + ttl
            return row.mode

    @contextmanager
    def reading(self, key, mode, config):
        with self.channel(key) as row:
            row.check(row.revision)
            if row.busy:
                raise DomainError(409, "BUSY", "当前平台正在同步，请勿重复操作。")
            if (row.mode == "mock") != (mode == "mock"):
                raise invalid()
            row.busy = True
            snapshot = row.revision, row.config or config
        try:
            yield snapshot
        finally:
            with self.lock:
                row.busy = False


def sample(provider, failure, attempt):
    if failure == "always" or (failure == "once" and attempt == 1):
        raise DomainError(503, "TRANSIENT", "模拟超时，已达重试上限，可重新同步。")
    if provider == "feishu":
        rows = [{"记录ID": "sim-01", "IP标准名": "演练 IP 1", "标题": "【模拟】开工交底", "主体内容": "演练施工细节"}]
    else:
        rows = [{"抖音号": "mock-account", "作品ID": "mock-video",
                 "采集时间": "2025-09-21T12:00:00+08:00", "播放量": 100}]
    return "trial-simulated", rows, False

def fetch_sample(provider, mode, config, failure, meta, validate):
    for attempt in range(1, 4):
        validate()
        meta["attempts"] = attempt
        try:
            if mode == "mock":
                return sample(provider, failure, attempt)
            return readers.read(provider, config)
        except DomainError as error:
            if error.code != "TRANSIENT" or attempt == 3:
                raise
            sleep(0.25 * attempt)
