"""Local topic suggestions. No platform credentials, network or automatic submission."""
import json
import re
from typing import Literal
from unicodedata import normalize
from uuid import UUID, uuid4

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import select

from app.api.access import COOKIE, content_session, fingerprint, transaction
from app.contracts.script import ScriptContent
from app.external.draft_suggestions import Brief, Generator, OfflineGenerator, RateLimited
from app.external.model import ADAPTER, ChatAdapter, Simulation
from app.external.openai_chat import ContractFixture
from app.persistence import tables as db
from app.services import benchmark, model_usage, scripting, studio
from app.services.common import DomainError, add, audit, payload_hash
from app.services.publication import lock_record

router = APIRouter(prefix="/topics", tags=["Offline script suggestions"])
VERSION = "offline-v1"


def install(api, prefix):
    api.state.suggestion_box = Fernet(Fernet.generate_key())
    api.state.generator = OfflineGenerator()
    api.state.model = ChatAdapter(Simulation())
    from app.api.model_usage import router as model_router
    api.include_router(model_router, prefix=prefix)
    from app.api.rewrite import router as rewrite_router
    from app.api.transcript import router as transcript_router
    from app.api.discovery import router as discovery_router
    api.include_router(discovery_router, prefix=prefix)
    api.include_router(transcript_router, prefix=prefix)
    api.include_router(rewrite_router, prefix=prefix)
    api.include_router(router, prefix=prefix)


class Accept(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticket: str = Field(min_length=1, max_length=100000)
    confirmed: StrictBool


def source(conn, actor, topic_id):
    topic = lock_record(conn, actor, db.topic, topic_id)
    ip_id = topic["target_ip_id"]
    scripting.require_access(actor, ip_id, write=True)
    if topic["status"] == "discarded":
        raise DomainError(409, "DISCARDED", "已废弃选题不能生成或采纳建议。")
    ip = lock_record(conn, actor, db.ip, ip_id)
    snapshot = {k: topic[k] for k in ("id", "target_ip_id", "title", "description", "status", "analysis_id")}
    snapshot.update({k: ip[k] for k in ("voice", "positioning", "audience", "must_topics", "avoid_topics")})
    snapshot["studio"] = studio.current(conn, actor, ip_id)
    return snapshot


def existing(conn, actor, topic):
    return conn.execute(select(db.script).where(
        db.script.c.topic_id == topic["id"], db.script.c.ip_id == topic["target_ip_id"],
        db.script.c.seed_namespace == actor.seed_namespace,
    ).order_by(db.script.c.created_at, db.script.c.id).limit(1)).mappings().first()


def binding(request, actor, topic, ref):
    return payload_hash(dict(actor=actor.id, session=fingerprint(request, request.cookies[COOKIE]),
                             source=topic, adapter=ADAPTER if ref else VERSION, reservation=ref))


def validate(raw):
    if not isinstance(raw, str) or len(raw.encode()) > 60000:
        raise ValueError()
    content = ScriptContent.model_validate_json(raw, strict=True)
    rendered = normalize("NFKC", content.model_dump_json())
    if not (content.main_content or "").strip() or re.search(r"1[3-9](?:[ -]*\d){9}|https?://|[\w.+-]+@[\w.-]+", rendered, re.I):
        raise ValueError()
    return content


@router.post("/{topic_id}/suggestion")
def suggest(request: Request, topic_id: UUID, mode: Literal["offline", "simulation"] = "offline"):
    with content_session(request) as (conn, actor):
        topic = source(conn, actor, str(topic_id))
        ref = model_usage.reserve(conn, actor, topic) if mode == "simulation" else None
        digest = binding(request, actor, topic, ref)
    text = topic["title"] + (topic["description"] or "")
    brief = Brief(scene=next((k for k in ("防水", "瓷砖", "收纳") if k in text), "工地"),
                  tone="口语" if "口语" in topic["voice"] else "讲解")
    template = topic["studio"]
    settings = template["settings"]
    plan = studio.direction(topic, settings)
    usage = None
    try:
        if ref:
            adapter = request.app.state.model
            if settings["model"] != "local":
                adapter = ChatAdapter(ContractFixture(), settings["timeout"])
            elif template["revision"]:
                adapter = ChatAdapter(adapter.transport, settings["timeout"])
            raw, usage = adapter.generate(brief, model=ADAPTER if settings["model"] == "local" else settings["model"],
                                          prompt=studio.prompt(plan))
        else:
            generator: Generator = request.app.state.generator
            raw = generator.generate(brief)
        content = studio.personalize(validate(raw), plan)
    except Exception as error:
        if isinstance(error, RateLimited):
            failure = DomainError(429, "SUGGESTION_LIMIT", "请求过于频繁，请稍后重试。")
        elif ref and isinstance(error, TimeoutError):
            failure = DomainError(504, "MODEL_TIMEOUT", "模拟响应超时，可切换到离线模板。")
        else:
            failure = DomainError(502, "SUGGESTION_FAILED", "生成失败，请重试或手动创建草稿。")
        # Only settle the server-created reservation. No user data is returned after revocation.
        with transaction(request) as conn:
            if ref:
                model_usage.settle(conn, actor, topic, ref, "failed", reason=failure.code)
            else:
                add(conn, db.audit, actor, actor_id=actor.id, ip_id=topic["target_ip_id"], action="assistant.preview",
                    object_type="topic", object_id=topic["id"], request_id=str(uuid4()), outcome="failed",
                    after_json=dict(adapter=VERSION, code=failure.code))
        raise failure from None

    try:
        with content_session(request) as (conn, current_actor):
            current_topic = source(conn, current_actor, str(topic_id))
            if digest != binding(request, current_actor, current_topic, ref):
                raise DomainError(409, "STALE", "选题或人设已变化，请重新生成。")
            if ref:
                model_usage.check(conn, current_actor, current_topic, ref, "reserved")
            return preview(request, conn, current_actor, current_topic, digest, content, ref, usage)
    except DomainError as error:
        if ref:
            with transaction(request) as conn:
                model_usage.settle(conn, actor, topic, ref, "invalidated", usage, error.code)
        raise


def preview(request, conn, actor, topic, digest, content, ref, usage):
    current = existing(conn, actor, topic)
    fields = content.model_dump(mode="json")
    words, matches, outcome = scripting.assess(conn, actor, dict(title=topic["title"], draft_content=fields), "general")
    ticket = None
    if not current:
        data = dict(binding=digest, fields=fields, words=words["id"], model=ref)
        ticket = request.app.state.suggestion_box.encrypt(json.dumps(data, ensure_ascii=False).encode()).decode()
        if len(ticket) > 100000:
            raise DomainError(502, "OVERSIZE", "建议过长，请重新生成。")
    cost = model_usage.settle(conn, actor, topic, ref, "comparison" if current else "preview", usage) if ref else 0
    adapter = ADAPTER if ref else VERSION
    template = topic["studio"]
    model = template["settings"]["model"] if ref else "offline"
    quality = studio.quality(content, topic, "review" if matches else outcome)
    audit(conn, actor, "assistant.preview", "topic", topic["id"], ip_id=topic["target_ip_id"],
          after=dict(adapter=adapter, outcome=outcome, word_version=words["version_no"],
                     template=template["revision"], model=model, checks_passed=quality["passed"]))
    return dict(title=topic["title"], fields=fields, ticket=ticket, matches=matches, outcome=outcome,
                adapter=adapter, cost_fen=cost, usage=usage, word_version=words["version_no"],
                quality=quality, template=template["revision"], model=model,
                prompt=studio.prompt(studio.direction(topic, template["settings"])),
                current=dict(id=current["id"], title=current["title"], fields=current["draft_content"]) if current else None)


def verified(request, actor, topic, body):
    if not body.confirmed:
        raise DomainError(422, "CONFIRM", "请先确认本次操作。")
    try:
        data = json.loads(request.app.state.suggestion_box.decrypt(body.ticket.encode(), ttl=300))
    except InvalidToken:
        raise DomainError(409, "INVALID_TICKET", "建议已失效，请重新生成。") from None
    if data["binding"] != binding(request, actor, topic, data["model"]):
        raise DomainError(409, "STALE", "来源或登录状态已变化，请重新生成。")
    return data


class Reject(Accept):
    reason: Literal["facts", "style", "risk"]


@router.post("/{topic_id}/suggestion/reject")
def reject(request: Request, topic_id: UUID, body: Reject):
    with content_session(request) as (conn, actor):
        topic = source(conn, actor, str(topic_id))
        data = verified(request, actor, topic, body)
        if not data["model"]:
            raise DomainError(422, "NOT_MODEL", "仅模拟模型建议可记录不采纳原因。")
        model_usage.review(conn, actor, topic, data["model"], reason=body.reason)
        return {"state": "rejected"}


@router.post("/{topic_id}/suggestion/accept")
def accept(request: Request, topic_id: UUID, body: Accept):
    with content_session(request) as (conn, actor):
        topic = source(conn, actor, str(topic_id))
        data = verified(request, actor, topic, body)
        ref = data["model"]
        current = existing(conn, actor, topic)
        if current:
            return dict(id=current["id"], created=False)
        words, _ = scripting.current_word_set(conn, actor, "general")
        if words["id"] != data["words"]:
            raise DomainError(409, "STALE_WORDS", "词库已更新，请重新生成。")
        if ref:
            model_usage.check(conn, actor, topic, ref, "preview")
        content = ScriptContent.model_validate(data["fields"])
        result = benchmark.topic_draft(conn, actor, topic["id"], suggestion=content)
        if ref:
            model_usage.review(conn, actor, topic, ref, script_id=result["id"])
        check = scripting.scan(conn, actor, scripting.script_record(conn, actor, result["id"]), "general")
        audit(conn, actor, "assistant.accept", "script", result["id"], ip_id=topic["target_ip_id"],
              after=dict(adapter=ADAPTER if ref else VERSION, topic_id=topic["id"], revision=1,
                         template=topic["studio"]["revision"], word_version=check["word_version"],
                         remaining=len(check["matches"]), outcome=check["outcome"]))
        return dict(id=result["id"], created=True)


class Demo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: StrictBool


@router.post("/assistant-demo")
def demo(request: Request, body: Demo):
    from app.api.benchmark import AnalysisInput, TopicInput
    from app.external.competitor import CompetitorDataset
    from app.services.common import find_ref, store_ref
    from app.services.imports import import_competitor

    with content_session(request) as (conn, actor):
        actor.require_operator()
        if not body.confirmed:
            raise DomainError(422, "CONFIRM", "请确认创建演练选题。")
        ref = ("trial", "assistant-v1", "topic", "waterproof")
        prior = find_ref(conn, actor, *ref)
        if prior:
            return dict(id=prior["internal_id"])
        ip = conn.scalar(select(db.ip.c.id).where(db.ip.c.canonical_name == "演练 IP 1",
                                                db.ip.c.seed_namespace.is_(None)))
        if not ip:
            raise DomainError(409, "NO_DEMO_IP", "请在新演练目录使用样例，或使用自己的选题。")
        dataset = CompetitorDataset(
            accounts=[dict(source_key="v3-demo", platform="douyin", name="【模拟】装修观察")],
            videos=[dict(source_key="v3-waterproof", account_key="v3-demo",
                         url="https://example.invalid/waterproof", collected_at="2025-09-20T08:00:00Z")])
        import_competitor(conn, actor, dataset, "mock")
        video = find_ref(conn, actor, "competitor", "p0-mock-competitor", "benchmark_video", "v3-waterproof")
        analysis = benchmark.create_analysis(conn, actor, video["internal_id"], AnalysisInput(
            target_ip_id=ip, hook_type="问题", structure=["提问", "现场核对", "总结"], tempo="逐项讲解",
            conversion_action="保存清单", conclusion="用镜头解释验收记录。"))
        topic = benchmark.create_topic(conn, actor, analysis["id"], TopicInput(
            title="【模拟】瓦工进场前如何验收防水", description="从地漏和管根开始，最后核对验收记录。"))
        store_ref(conn, actor, *ref, topic["id"], None)
        return topic
