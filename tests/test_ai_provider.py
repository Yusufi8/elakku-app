"""Phase 3: local AI or Claude with the person's own key, behind one interface. No real API calls are made."""
from types import SimpleNamespace

import httpx
import pytest

from app import ai
from app.connectors import secrets


@pytest.fixture(autouse=True)
def private_store(tmp_path, monkeypatch):
    """Keys go to a throwaway file, never the real system keyring; settings to a throwaway folder."""
    monkeypatch.setattr(secrets, "_keyring", lambda: None)
    monkeypatch.setattr(secrets, "FALLBACK", tmp_path / "secrets.json")
    monkeypatch.setattr(ai, "AI_SETTINGS", tmp_path / "ai.json")


class FakeClaude:
    """Stands in for anthropic.Anthropic: records each request and answers with `reply`."""
    calls = []

    def __init__(self, reply=None, stop="end_turn", error=None):
        self.reply, self.stop, self.error = reply, stop, error

    def __call__(self, **client_kwargs):
        outer = self

        class Messages:
            def create(self, **kwargs):
                FakeClaude.calls.append({"client": client_kwargs, **kwargs})
                if outer.error:
                    raise outer.error
                return SimpleNamespace(stop_reason=outer.stop, content=[
                    SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=outer.reply)])
        return SimpleNamespace(beta=SimpleNamespace(messages=Messages()))


def use_claude(monkeypatch, fake, model="claude-opus-5-5"):
    import anthropic
    FakeClaude.calls = []
    monkeypatch.setattr(anthropic, "Anthropic", fake)
    ai.save_ai_settings("claude", model, "sk-ant-test-key")


def test_local_ai_is_the_default_and_claude_needs_a_key():
    assert ai.ai_settings() == {"provider": "local", "model": "claude-opus-5-5", "free_models": {}, "free_auth": {}}
    with pytest.raises(ValueError, match="sk-ant-"):
        ai.save_ai_settings("claude", "claude-opus-5-5", "not-a-key")
    ai.save_ai_settings("claude", "claude-opus-5-5")
    status = ai.ai_status()
    assert status["provider"] == "claude" and not status["available"] and "API key" in status["message"]


def test_claude_answers_json_with_the_saved_key_and_refusal_fallback(monkeypatch):
    use_claude(monkeypatch, FakeClaude('Here you go: {"changes": [], "note": "ok"}'))
    status = ai.ai_status()
    assert status["available"] and status["model"] == "claude-opus-5-5"
    assert ai.chat_json("system", "user", status["model"]) == {"changes": [], "note": "ok"}
    call = FakeClaude.calls[-1]
    assert call["client"]["api_key"] == "sk-ant-test-key" and call["model"] == "claude-opus-5-5"
    assert call["fallbacks"] == "default" and call["betas"] == ["server-side-fallback-2026-07-01"]
    assert call["output_config"] == {"effort": "medium"} and "temperature" not in call


def test_haiku_has_no_server_side_fallback(monkeypatch):
    use_claude(monkeypatch, FakeClaude('{"ok": true}'), model="claude-haiku-5-5")
    ai.chat_json("s", "u", "claude-haiku-5-5")
    assert "fallbacks" not in FakeClaude.calls[-1]


def test_claude_problems_become_messages_for_the_person(monkeypatch):
    import anthropic
    use_claude(monkeypatch, FakeClaude("", stop="refusal"))
    with pytest.raises(ai.AIError, match="declined"):
        ai.chat_json("s", "u", "claude-opus-5-5")
    offline = anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
    use_claude(monkeypatch, FakeClaude(error=offline))
    with pytest.raises(ai.AIError, match="internet"):
        ai.chat_json("s", "u", "claude-opus-5-5")


def test_cv_suggestions_from_claude_are_still_checked(monkeypatch):
    use_claude(monkeypatch, FakeClaude('{"changes": [{"id": "s.0.text", "text": "Led a team of 12 at Infosys.", "why": "x"}]}'))
    doc = {"header": {"headline": "Odoo Developer"}, "sections": [{"key": "summary", "text": "Odoo developer.", "visible": True}]}
    profile = {"skills": {"technical": ["odoo"]}, "employment": [], "projects": []}
    out = ai.propose_changes(doc, "make the summary stronger", profile)
    assert out["ok"] and out["changes"] and out["changes"][0]["warnings"]


def test_removing_the_key_goes_back_to_local(monkeypatch):
    use_claude(monkeypatch, FakeClaude('{"ok": true}'))
    ai.forget_claude_key()
    assert ai.ai_settings()["provider"] == "local" and ai.claude_key() == ""


class FakeFreeAI:
    """Stands in for Gemini's or Groq's OpenAI-style API: a model list and chat answers."""

    def __init__(self, models, reply='{"ok": true}', status=200):
        self.models, self.reply, self.status, self.posts = models, reply, status, []

    def get(self, url, headers=None, timeout=None):
        key = headers.get("x-goog-api-key") or headers["Authorization"].removeprefix("Bearer ")
        if "wrong" in key or (key.startswith("AQ.") and "x-goog-api-key" not in headers):
            return httpx.Response(401, json={"error": "bad key"})  # Google's newer keys only in its own header
        return httpx.Response(200, json={"data": [{"id": m} for m in self.models]})

    def post(self, url, json=None, headers=None, timeout=None):
        self.posts.append({"url": url, "body": json, "auth": headers.get("Authorization") or headers["x-goog-api-key"]})
        if self.status != 200:
            return httpx.Response(self.status, json={"error": "nope"})
        return httpx.Response(200, json={"choices": [{"message": {"content": self.reply}}]})


def test_gemini_is_free_and_picks_its_best_chat_model_itself(monkeypatch):
    fake = FakeFreeAI(["models/gemini-3.6-flash-lite", "models/text-embedding-004", "models/gemini-3.6-flash",
                       "models/gemini-3.8-flash-preview", "models/gemini-2.5-flash", "models/gemini-3.6-pro"])
    monkeypatch.setattr(ai.httpx, "get", fake.get)
    monkeypatch.setattr(ai.httpx, "post", fake.post)
    with pytest.raises(ValueError, match="refused"):
        ai.save_ai_settings("gemini", api_key="AIza-wrong")
    ai.save_ai_settings("gemini", api_key="AIza-test-key")
    status = ai.ai_status()
    assert status["available"] and status["model"] == "gemini:gemini-3.6-flash"  # stable, not preview or lite
    assert "sent to Google Gemini" in status["message"]
    assert ai.chat_json("system", "user", status["model"], max_tokens=50) == {"ok": True}
    sent = fake.posts[-1]
    assert sent["url"].startswith("https://generativelanguage.googleapis.com/") and sent["auth"] == "Bearer AIza-test-key"
    assert sent["body"]["model"] == "gemini-3.6-flash" and sent["body"]["max_tokens"] == 50
    assert secrets.get_secret("gemini_api_key") == "AIza-test-key"
    ai.save_ai_settings("gemini")  # saving again without a key keeps the saved one
    assert ai.ai_status()["available"]
    ai.forget_claude_key()
    assert ai.ai_settings()["provider"] == "local" and not secrets.get_secret("gemini_api_key")


def test_groq_free_limits_become_a_message(monkeypatch):
    fake = FakeFreeAI(["whisper-large-v3", "llama-guard-4", "llama-3.1-8b-instant", "llama-3.3-70b-versatile"], status=429)
    monkeypatch.setattr(ai.httpx, "get", fake.get)
    monkeypatch.setattr(ai.httpx, "post", fake.post)
    ai.save_ai_settings("groq", api_key="gsk_test")
    status = ai.ai_status()
    assert status["model"] == "groq:llama-3.3-70b-versatile"
    with pytest.raises(ai.AIError, match="free limit"):
        ai.chat_json("s", "u", status["model"])
    assert ai.ai_settings()["free_models"] == {"groq": "llama-3.3-70b-versatile"}


def test_googles_newer_aq_keys_are_sent_the_way_google_takes_them(monkeypatch):
    fake = FakeFreeAI(["models/gemini-3.6-flash"])
    monkeypatch.setattr(ai.httpx, "get", fake.get)
    monkeypatch.setattr(ai.httpx, "post", fake.post)
    ai.save_ai_settings("gemini", api_key="AQ.new-style-key")
    assert ai.ai_settings()["free_auth"] == {"gemini": "google"}
    ai.chat_json("s", "u", ai.ai_status()["model"])
    assert fake.posts[-1]["auth"] == "AQ.new-style-key"
    with pytest.raises(ValueError, match="use Groq instead"):
        ai.save_ai_settings("gemini", api_key="AQ.wrong-key")
