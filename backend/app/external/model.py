"""Chat Completions adapter. Only local transports are bound in the workspace."""
from concurrent.futures import ThreadPoolExecutor
import json
from threading import BoundedSemaphore
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.contracts.script import ScriptContent
from app.external.draft_suggestions import Brief, OfflineGenerator, RateLimited

ADAPTER = "sim-chat-v1"
MAX_TOKENS = 2000
TOKENS_PER_FEN = 400
RESERVE_FEN = MAX_TOKENS // TOKENS_PER_FEN
_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="model-trial")
_slots = BoundedSemaphore(4)


class Transport(Protocol):
    def complete(self, payload: dict, *, timeout: float) -> str: ...


class Simulation:
    def complete(self, payload, *, timeout):
        brief = Brief.model_validate_json(payload["messages"][-1]["content"])
        fields = json.loads(OfflineGenerator().generate(brief))
        fields["content_provider"] = "本机模拟模型 · 待人工核实"
        content = json.dumps(fields, ensure_ascii=False)
        return json.dumps(dict(choices=[dict(finish_reason="stop", message=dict(role="assistant", content=content))],
                               usage=dict(prompt_tokens=120, completion_tokens=480)), ensure_ascii=False)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Message(Strict):
    role: Literal["assistant"]
    content: str = Field(max_length=60000)


class Choice(Strict):
    finish_reason: Literal["stop"]
    message: Message


class Usage(Strict):
    prompt_tokens: int = Field(gt=0, le=MAX_TOKENS)
    completion_tokens: int = Field(gt=0, le=MAX_TOKENS)


class Response(Strict):
    choices: list[Choice] = Field(min_length=1, max_length=1)
    usage: Usage


class ChatAdapter:
    def __init__(self, transport: Transport, timeout=3.0):
        self.transport = transport
        self.timeout = timeout

    def generate(self, brief: Brief, *, model=ADAPTER, prompt="") -> tuple[str, Usage]:
        payload = dict(model=model, messages=[
            dict(role="system", content="仅生成装修脚本草稿。未知信息留空，不含个人信息或联系方式。" + prompt),
            dict(role="user", content=brief.model_dump_json()),
        ], response_format=dict(type="json_schema", json_schema=dict(
            name="script", schema=ScriptContent.model_json_schema(), strict=True)))
        if not _slots.acquire(blocking=False):
            raise RateLimited()
        try:
            task = _pool.submit(self.transport.complete, payload, timeout=self.timeout)
        except Exception:
            _slots.release()
            raise
        task.add_done_callback(lambda _: _slots.release())
        raw = task.result(timeout=self.timeout)
        if not isinstance(raw, str) or len(raw.encode()) > 100000:
            raise ValueError()
        response = Response.model_validate_json(raw)
        usage = response.usage
        if usage.prompt_tokens + usage.completion_tokens > MAX_TOKENS:
            raise ValueError()
        return response.choices[0].message.content, usage
