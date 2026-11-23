import json

import httpx
import pytest

from app.evaluation.prompting import PublicQuestion, build_user_prompt
from app.evaluation.providers import base as base_mod
from app.evaluation.providers.adapters import AnthropicVisionModel, GeminiVisionModel, OpenAIVisionModel, RandomBaseline

Q = PublicQuestion("Q1", "How many resistors are visible?", "integer")
IMG = b"\x89PNG fake"


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(base_mod.time, "sleep", lambda s: None)


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_public_question_has_no_gold_field():
    assert "gold" not in " ".join(PublicQuestion.__dataclass_fields__)


def test_openai_success_and_request_shape():
    seen = {}

    def h(req):
        seen["body"] = json.loads(req.content)
        seen["auth"] = req.headers["authorization"]
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"answer": 3, "confidence": 0.6}'}}],
                                         "usage": {"prompt_tokens": 900, "completion_tokens": 12}})
    m = OpenAIVisionModel("gpt-test", api_key="sk-x", client=_client(h))
    r = m.evaluate_question(IMG, "image/png", Q)
    assert r.status == "ok" and r.input_tokens == 900 and "answer" in r.raw_text
    body = seen["body"]
    assert body["model"] == "gpt-test" and body["temperature"] == 0
    content = body["messages"][1]["content"]
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert seen["auth"] == "Bearer sk-x"


def test_retry_on_rate_limit_then_success():
    calls = {"n": 0}

    def h(req):
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(429, headers={"retry-after": "0"}, json={"error": "rate"})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"answer": 1}'}}]})
    m = OpenAIVisionModel("gpt-test", api_key="k", client=_client(h), settings_={"max_retries": 3})
    assert m.evaluate_question(IMG, "image/png", Q).status == "ok" and calls["n"] == 3


def test_persistent_server_error_is_api_failure():
    m = OpenAIVisionModel("gpt-test", api_key="k", client=_client(lambda r: httpx.Response(503, text="down")), settings_={"max_retries": 2})
    r = m.evaluate_question(IMG, "image/png", Q)
    assert r.status == "api_error" and "503" in r.error


def test_timeout_reported():
    def h(req):
        raise httpx.ReadTimeout("slow", request=req)
    m = OpenAIVisionModel("gpt-test", api_key="k", client=_client(h), settings_={"max_retries": 1})
    assert m.evaluate_question(IMG, "image/png", Q).status == "timeout"


def test_temperature_unsupported_adapts_once():
    bodies = []

    def h(req):
        b = json.loads(req.content)
        bodies.append(b)
        if "temperature" in b:
            return httpx.Response(400, json={"error": {"message": "Unsupported value: 'temperature'"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"answer": 2}'}}]})
    m = OpenAIVisionModel("o-test", api_key="k", client=_client(h))
    r = m.evaluate_question(IMG, "image/png", Q)
    assert r.status == "ok" and len(bodies) == 2 and "temperature" not in bodies[1]


def test_unconfigured_provider_fails_cleanly():
    r = OpenAIVisionModel("gpt-test", api_key=None).evaluate_question(IMG, "image/png", Q)
    assert r.status == "api_error" and "not configured" in r.error


def test_gemini_and_anthropic_bodies():
    captured = []

    def h(req):
        captured.append((str(req.url), json.loads(req.content), dict(req.headers)))
        if "generativelanguage" in str(req.url):
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": '{"answer": 4}'}]}}],
                                             "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 2}})
        return httpx.Response(200, json={"content": [{"type": "text", "text": '{"answer": 4}'}], "usage": {"input_tokens": 5, "output_tokens": 1}})
    g = GeminiVisionModel("gemini-x", api_key="g", client=_client(h)).evaluate_question(IMG, "image/png", Q)
    a = AnthropicVisionModel("claude-x", api_key="a", client=_client(h)).evaluate_question(IMG, "image/png", Q)
    assert g.status == a.status == "ok"
    gurl, gbody, ghead = captured[0]
    assert "models/gemini-x:generateContent" in gurl and ghead["x-goog-api-key"] == "g"
    assert gbody["contents"][0]["parts"][0]["inline_data"]["mime_type"] == "image/png"
    _, abody, ahead = captured[1]
    assert abody["messages"][0]["content"][0]["type"] == "image" and ahead["x-api-key"] == "a"


def test_mock_never_sees_gold_and_is_labelled():
    m = RandomBaseline("random-baseline")
    assert m.is_mock
    r = m.evaluate_question(IMG, "image/png", Q)
    assert r.status == "ok" and r.provider_settings["mock"] is True


def test_prompt_contains_only_question_and_format():
    p = build_user_prompt(PublicQuestion("Q", "Which quadrant?", "choice", ("upper_left", "lower_right")))
    assert "Which quadrant?" in p and "upper_left" in p
