"""Provider abstraction for multimodal models."""
from __future__ import annotations

import base64
import random
import time
from dataclasses import dataclass, field

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.evaluation.prompting import PublicQuestion, build_user_prompt, system_prompt_for

log = get_logger("providers")

RETRYABLE = {408, 409, 425, 429, 500, 502, 503, 504, 529}


@dataclass
class ProviderResult:
    status: str                      # ok | api_error | timeout | refusal (set later by parser)
    raw_text: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: float | None = None
    error: str | None = None
    provider_settings: dict = field(default_factory=dict)


class ProviderError(Exception):
    pass


class BaseVisionModel:
    provider_name = "base"
    is_mock = False

    def __init__(self, model_id: str, api_key: str | None = None, base_url: str | None = None, settings_: dict | None = None,
                 client: httpx.Client | None = None):
        self.model_id = model_id
        self.api_key = api_key
        self.base_url = base_url
        self.settings = settings_ or {}
        self.timeout = float(self.settings.get("timeout_s", settings.request_timeout_s))
        self.max_retries = int(self.settings.get("max_retries", settings.max_retries))
        self.client = client or httpx.Client(timeout=self.timeout)
        self._last_usage: tuple[int | None, int | None] = (None, None)
        self._last_latency: float | None = None

    # -- interface -------------------------------------------------------------
    def configured(self) -> bool:
        return bool(self.api_key)

    def build_request(self, image_b64: str, mime: str, system: str, user: str) -> tuple[str, dict, dict]:
        raise NotImplementedError

    def extract(self, data: dict) -> tuple[str, int | None, int | None]:
        raise NotImplementedError

    def provider_settings(self) -> dict:
        return {"temperature": self.settings.get("temperature", 0), "max_tokens": self.settings.get("max_tokens", 400)}

    # -- shared behaviour ------------------------------------------------------
    def send_image(self, image_bytes: bytes, mime: str, question: PublicQuestion) -> ProviderResult:
        if not self.configured():
            return ProviderResult("api_error", error="provider not configured (missing API key)")
        b64 = base64.b64encode(image_bytes).decode()
        url, headers, body = self.build_request(b64, mime, system_prompt_for(question), build_user_prompt(question))
        return self._post_with_retry(url, headers, body)

    def evaluate_question(self, image_bytes: bytes, mime: str, question: PublicQuestion) -> ProviderResult:
        return self.send_image(image_bytes, mime, question)

    def get_usage(self):
        return self._last_usage

    def get_latency(self):
        return self._last_latency

    def adapt_after_error(self, status: int, text: str, body: dict) -> dict | None:
        """Hook: return a modified body to retry once (e.g. model rejects temperature)."""
        return None

    def _post_with_retry(self, url: str, headers: dict, body: dict) -> ProviderResult:
        attempt = 0
        adapted = False
        last_err = None
        while attempt <= self.max_retries:
            t0 = time.perf_counter()
            try:
                resp = self.client.post(url, headers=headers, json=body, timeout=self.timeout)
            except httpx.TimeoutException as e:
                last_err = ("timeout", f"timeout: {e}")
            except httpx.HTTPError as e:
                last_err = ("api_error", f"transport error: {e}")
            else:
                latency = (time.perf_counter() - t0) * 1000
                self._last_latency = latency
                if resp.status_code == 200:
                    try:
                        data = resp.json()
                        text, tin, tout = self.extract(data)
                    except Exception as e:  # malformed provider payload
                        return ProviderResult("api_error", raw_text=resp.text[:4000], latency_ms=latency, error=f"unparseable provider payload: {e}",
                                              provider_settings=self.provider_settings())
                    self._last_usage = (tin, tout)
                    return ProviderResult("ok", raw_text=text, input_tokens=tin, output_tokens=tout, latency_ms=latency,
                                          provider_settings=self.provider_settings())
                if not adapted and resp.status_code == 400:
                    nb = self.adapt_after_error(resp.status_code, resp.text, body)
                    if nb is not None:
                        body, adapted = nb, True
                        continue
                if resp.status_code not in RETRYABLE:
                    return ProviderResult("api_error", raw_text=resp.text[:4000], latency_ms=latency,
                                          error=f"HTTP {resp.status_code}", provider_settings=self.provider_settings())
                last_err = ("api_error", f"HTTP {resp.status_code}: {resp.text[:300]}")
                ra = resp.headers.get("retry-after")
                if ra:
                    try:
                        time.sleep(min(30.0, float(ra)))
                    except ValueError:
                        pass
            attempt += 1
            if attempt <= self.max_retries:
                time.sleep(min(20.0, (2 ** attempt) * 0.5 + random.random() * 0.25))
        status, err = last_err or ("api_error", "unknown")
        return ProviderResult(status, error=err, provider_settings=self.provider_settings())
