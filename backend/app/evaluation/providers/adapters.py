"""Concrete provider adapters (REST, following each provider's public HTTP API).

The official Python SDKs are thin wrappers over these same endpoints; REST keeps the dependency
footprint small and makes request bodies auditable. Model identifiers are always configuration.
"""
from __future__ import annotations

import hashlib
import json
import random

from app.evaluation.prompting import PublicQuestion
from app.evaluation.providers.base import BaseVisionModel, ProviderResult


class OpenAIVisionModel(BaseVisionModel):
    """OpenAI Chat Completions with image_url data URI (https://platform.openai.com/docs/guides/images-vision)."""
    provider_name = "openai"
    default_base = "https://api.openai.com/v1"

    def build_request(self, image_b64, mime, system, user):
        base = (self.base_url or self.default_base).rstrip("/")
        body = {
            "model": self.model_id,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": [
                    {"type": "text", "text": user},
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image_b64}",
                                                        "detail": self.settings.get("image_detail", "high")}},
                ]},
            ],
        }
        tok_key = self.settings.get("max_tokens_param", "max_completion_tokens")
        body[tok_key] = self.settings.get("max_tokens", 400)
        if self.settings.get("temperature", 0) is not None:
            body["temperature"] = self.settings.get("temperature", 0)
        if self.settings.get("json_mode", True):
            body["response_format"] = {"type": "json_object"}
        if self.settings.get("seed") is not None:
            body["seed"] = self.settings["seed"]
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        headers.update(self.settings.get("extra_headers", {}))
        return f"{base}/chat/completions", headers, body

    def adapt_after_error(self, status, text, body):
        t = text.lower()
        nb = dict(body)
        changed = False
        if "temperature" in t and "temperature" in nb:
            nb.pop("temperature")   # some reasoning models only support default temperature
            changed = True
        if "max_completion_tokens" in t and "max_completion_tokens" in nb:
            nb["max_tokens"] = nb.pop("max_completion_tokens")
            changed = True
        if "response_format" in t and "response_format" in nb:
            nb.pop("response_format")
            changed = True
        return nb if changed else None

    def extract(self, data):
        msg = data["choices"][0]["message"]
        text = msg.get("content") or msg.get("refusal") or ""
        u = data.get("usage") or {}
        return text, u.get("prompt_tokens"), u.get("completion_tokens")


class OpenAICompatibleVisionModel(OpenAIVisionModel):
    """Any OpenAI-compatible endpoint (vLLM, OpenRouter, LM Studio, TGI...)."""
    provider_name = "openai_compatible"
    default_base = "http://localhost:8000/v1"

    def build_request(self, image_b64, mime, system, user):
        url, headers, body = super().build_request(image_b64, mime, system, user)
        if self.settings.get("max_tokens_param") is None:
            body["max_tokens"] = body.pop("max_completion_tokens", self.settings.get("max_tokens", 400))
        if not self.settings.get("json_mode", False):
            body.pop("response_format", None)
        return url, headers, body


class OpenRouterVisionModel(OpenAICompatibleVisionModel):
    provider_name = "openrouter"
    default_base = "https://openrouter.ai/api/v1"


class GeminiVisionModel(BaseVisionModel):
    """Google Gemini generateContent (https://ai.google.dev/api/generate-content)."""
    provider_name = "gemini"
    default_base = "https://generativelanguage.googleapis.com/v1beta"

    def build_request(self, image_b64, mime, system, user):
        base = (self.base_url or self.default_base).rstrip("/")
        gen = {"temperature": self.settings.get("temperature", 0), "maxOutputTokens": self.settings.get("max_tokens", 400)}
        if self.settings.get("json_mode", True):
            gen["responseMimeType"] = "application/json"
        if self.settings.get("thinking_budget") is not None:
            gen["thinkingConfig"] = {"thinkingBudget": self.settings["thinking_budget"]}
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"inline_data": {"mime_type": mime, "data": image_b64}}, {"text": user}]}],
            "generationConfig": gen,
        }
        headers = {"x-goog-api-key": self.api_key, "Content-Type": "application/json"}
        return f"{base}/models/{self.model_id}:generateContent", headers, body

    def extract(self, data):
        cands = data.get("candidates") or []
        if not cands:
            fb = data.get("promptFeedback", {})
            return f"REFUSAL: blocked {json.dumps(fb)}", None, None
        parts = cands[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        u = data.get("usageMetadata") or {}
        return text, u.get("promptTokenCount"), u.get("candidatesTokenCount")


class AnthropicVisionModel(BaseVisionModel):
    """Anthropic Messages API with base64 image blocks (https://docs.anthropic.com/en/docs/build-with-claude/vision)."""
    provider_name = "anthropic"
    default_base = "https://api.anthropic.com/v1"

    def build_request(self, image_b64, mime, system, user):
        base = (self.base_url or self.default_base).rstrip("/")
        body = {
            "model": self.model_id,
            "max_tokens": self.settings.get("max_tokens", 400),
            "system": system,
            "messages": [{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": mime, "data": image_b64}},
                {"type": "text", "text": user},
            ]}],
        }
        if self.settings.get("temperature", 0) is not None:
            body["temperature"] = self.settings.get("temperature", 0)
        headers = {"x-api-key": self.api_key, "anthropic-version": self.settings.get("anthropic_version", "2023-06-01"),
                   "content-type": "application/json"}
        return f"{base}/messages", headers, body

    def adapt_after_error(self, status, text, body):
        if "temperature" in text.lower() and "temperature" in body:
            nb = dict(body)
            nb.pop("temperature")
            return nb
        return None

    def extract(self, data):
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        u = data.get("usage") or {}
        return text, u.get("input_tokens"), u.get("output_tokens")


# ---------------------------------------------------------------------- mock baselines
class _MockBase(BaseVisionModel):
    """Clearly labelled demo baselines. They never see the image or the gold answer."""
    is_mock = True

    def configured(self) -> bool:
        return True

    def provider_settings(self):
        return {"mock": True, "strategy": self.provider_name}

    def evaluate_question(self, image_bytes, mime, question: PublicQuestion) -> ProviderResult:
        ans = self.answer(question)
        raw = json.dumps(ans) if not isinstance(ans, str) else ans
        return ProviderResult("ok", raw_text=raw, input_tokens=0, output_tokens=0, latency_ms=1.0, provider_settings=self.provider_settings())

    send_image = evaluate_question


class RandomBaseline(_MockBase):
    """Uniform random answer of the right type (chance-level reference)."""
    provider_name = "mock_random"

    def answer(self, q: PublicQuestion):
        seed = int(hashlib.sha256(f"{self.model_id}:{q.question_id}:{self.settings.get('repeat', 0)}".encode()).hexdigest()[:12], 16)
        r = random.Random(seed)
        if r.random() < 0.04:
            return "I think the answer might be something like that."  # exercise invalid-format handling
        t = q.answer_type
        if t == "integer":
            a = r.randint(-2, 3) if "negative" in q.question_text else r.randint(0, 8)
        elif t == "yes_no":
            a = r.choice(["yes", "no"])
        elif t == "choice":
            a = r.choice(list(q.options or ["?"]))
        elif t == "label":
            a = r.choice("RCDQLUJ") + str(r.randint(1, 9))
        elif t == "bbox":
            x1, y1 = r.uniform(0, 0.8), r.uniform(0, 0.8)
            a = [round(x1, 3), round(y1, 3), round(x1 + r.uniform(0.03, 0.2), 3), round(y1 + r.uniform(0.03, 0.2), 3)]
        elif t == "number":
            a = round(r.uniform(0, 100), 1)
        elif t == "text":
            a = r.choice(["Chart", "Results", "Data Overview"])
        elif t == "ranking":
            a = list(q.options or [])
            r.shuffle(a)
        else:
            a = {}
            for k, v in dict(q.answer_schema or ()).items():
                a[k] = r.randint(0, 6) if v == "integer" else r.choice(v.split("|"))
        return {"answer": a, "confidence": round(r.uniform(0.3, 0.95), 2)}


class ConstantBaseline(_MockBase):
    """Always gives the same prior answer per answer type (majority-style reference)."""
    provider_name = "mock_constant"

    def answer(self, q: PublicQuestion):
        t = q.answer_type
        if t == "integer":
            a = 0 if "negative" in q.question_text else 2
        elif t == "yes_no":
            a = "yes"
        elif t == "choice":
            a = (q.options or ["?"])[0]
        elif t == "label":
            a = "R1"
        elif t == "bbox":
            a = [0.25, 0.25, 0.75, 0.75]
        elif t == "number":
            a = 50
        elif t == "text":
            a = "Chart"
        elif t == "ranking":
            a = list(q.options or [])
        else:
            a = {k: (2 if v == "integer" else v.split("|")[0]) for k, v in dict(q.answer_schema or ()).items()}
        return {"answer": a, "confidence": 0.5}


PROVIDERS = {
    "openai": OpenAIVisionModel, "gemini": GeminiVisionModel, "anthropic": AnthropicVisionModel,
    "openrouter": OpenRouterVisionModel, "openai_compatible": OpenAICompatibleVisionModel,
    "mock_random": RandomBaseline, "mock_constant": ConstantBaseline,
}
