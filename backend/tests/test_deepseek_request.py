"""The DeepSeek request must use a current model name, even with an old .env value."""
from __future__ import annotations

import httpx

from backend.app.core.config import get_settings
from backend.app.infra.model_gateway import gateway
from backend.app.infra.probes import providers


def test_deepseek_requests_use_current_model_without_thinking(monkeypatch):
    sent: list[dict] = []

    def fake_post(url, *, headers, json, timeout):
        sent.append(json)
        return httpx.Response(200, json={"choices": [{"message": {"content": "好"}}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    settings = get_settings()
    monkeypatch.setattr(settings, "deepseek_api_key", "test-key")
    monkeypatch.setattr(settings, "deepseek_model", "deepseek-flash")

    assert providers.run_platform_probe(platform_id="deepseek", question_text="问题").status == "ok"
    provider, model, key, base_url = gateway._resolve_provider("deepseek:deepseek-chat")
    gateway._invoke_once(
        provider=provider, model=model, api_key=key, base_url=base_url, system_prompt="s", user_prompt="u"
    )

    assert [body["model"] for body in sent] == ["deepseek-flash", "deepseek-flash"]
    assert all(body["thinking"] == {"type": "disabled"} for body in sent)
