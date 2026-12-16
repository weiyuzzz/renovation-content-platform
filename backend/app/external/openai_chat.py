"""OpenAI Chat Completions transport. The workspace binds only the local fixture."""
from http.client import HTTPSConnection
import json

from pydantic import SecretStr

from app.external.draft_suggestions import RateLimited

MODELS = ("gpt-4.1", "gpt-4.1-mini")


class OpenAIChat:
    def __init__(self, key: SecretStr):
        if not key.get_secret_value().strip():
            raise ValueError("Missing provider credential")
        self._key = key

    def send(self, body, timeout):
        conn = HTTPSConnection("api.openai.com", timeout=timeout)
        try:
            conn.request("POST", "/v1/chat/completions", body, {
                "Content-Type": "application/json",
                "Authorization": "Bearer " + self._key.get_secret_value(),
            })
            response = conn.getresponse()
            if response.status == 429:
                raise RateLimited()
            if response.status != 200:
                raise OSError("Provider unavailable")
            return response.read(100001)
        finally:
            conn.close()

    def complete(self, payload, *, timeout):
        if payload["model"] not in MODELS:
            raise ValueError("Unsupported model")
        body = json.dumps(dict(payload, store=False, max_completion_tokens=1400), ensure_ascii=False).encode()
        raw = self.send(body, timeout)
        if len(raw) > 100000:
            raise ValueError("Oversized provider response")
        data = json.loads(raw)
        if not isinstance(data.get("choices"), list) or len(data["choices"]) != 1:
            raise ValueError("Expected one completion")
        choice = data["choices"][0]
        msg = choice["message"]
        if msg.get("refusal") or msg.get("tool_calls") or msg.get("function_call"):
            raise ValueError("No draft")
        usage = data["usage"]
        return json.dumps(dict(
            choices=[dict(finish_reason=choice["finish_reason"], message=dict(role=msg["role"], content=msg["content"]))],
            usage={key: usage[key] for key in ("prompt_tokens", "completion_tokens")}), ensure_ascii=False)


class ContractFixture(OpenAIChat):
    """Use the provider serializer and parser but never construct an HTTP connection."""
    def __init__(self):
        pass

    def send(self, body, timeout):
        from app.external.model import Simulation
        payload = json.loads(body)
        data = json.loads(Simulation().complete(payload, timeout=timeout))
        data.update(model=payload["model"], object="chat.completion")
        data["usage"]["total_tokens"] = 600
        return json.dumps(data, ensure_ascii=False).encode()
