"""Any OpenAI-compatible /chat/completions endpoint (OpenAI, Gemini, OpenRouter, DeepSeek, Groq,
Mistral, LM Studio, vLLM, llama.cpp server...). Uses no local VRAM: runs in-thread."""
from __future__ import annotations

import email.utils
import os
import random
import time

from .. import catalog
from .base import TranslatorFatalError
from .protocol import LLMTranslator

DEFAULT_URL = catalog.engine("openai")["default_base_url"] or "https://api.openai.com/v1"
RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 520, 522, 524, 529}


def _is_local(url: str) -> bool:
    u = url.lower()
    return any(h in u for h in ("localhost", "127.0.0.1", "0.0.0.0", "[::1]", "192.168.", "10.0.", ".local"))


def _retry_after(headers) -> float | None:
    v = headers.get("Retry-After") if headers else None
    if not v:
        return None
    try:
        return max(0.0, float(v))
    except ValueError:
        try:
            dt = email.utils.parsedate_to_datetime(v)
            return max(0.0, dt.timestamp() - time.time())
        except (TypeError, ValueError):
            return None


class OpenAICompatTranslator(LLMTranslator):
    needs_subprocess = False
    backend_id = "openai"
    max_attempts = 6

    def __init__(self, cfg, reporter=None) -> None:
        super().__init__(cfg, reporter)
        self.base_url = (cfg.base_url or DEFAULT_URL).strip().rstrip("/")
        if self.base_url.endswith("/chat/completions"):
            self.base_url = self.base_url[: -len("/chat/completions")]
        self.api_key = (cfg.api_key or os.environ.get("OPENAI_API_KEY", "")).strip()
        self.model = (cfg.model or catalog.engine("openai")["default_model"]).strip()
        self._token_param = "max_tokens"
        self._send_temperature = True
        self._json_format_ok = True
        self._session = None

    def load(self) -> None:
        if not self.api_key and not _is_local(self.base_url):
            raise TranslatorFatalError(
                "No API key: enter it in the translation settings or set the OPENAI_API_KEY "
                "environment variable.")
        self.log(f"Using {self.model} at {self.base_url}")

    def unload(self) -> None:
        if self._session is not None:
            try:
                self._session.close()
            except Exception:
                pass
            self._session = None

    def _sess(self):
        if self._session is None:
            import requests
            self._session = requests.Session()
        return self._session

    def _payload(self, system: str, user: str, max_tokens: int) -> dict:
        p: dict = {"model": self.model,
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                   self._token_param: int(max_tokens)}
        if self._send_temperature:
            p["temperature"] = float(self.cfg.temperature)
        if self.expect_json and self._json_format_ok:
            p["response_format"] = {"type": "json_object"}
        return p

    def _adapt(self, status: int, text: str) -> bool:
        """Adjust parameters after a 400/422 that names one; True if worth retrying."""
        low = text.lower()
        if "max_tokens" in low and self._token_param == "max_tokens":
            self._token_param = "max_completion_tokens"
            return True
        if "temperature" in low and self._send_temperature:
            self._send_temperature = False
            return True
        if "response_format" in low or "json_object" in low or "json mode" in low:
            if self._json_format_ok:
                self._json_format_ok = False
                return True
        return False

    def complete(self, system: str, user: str, max_tokens: int) -> str:
        import requests
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if "openrouter.ai" in self.base_url:
            headers["X-Title"] = "Lisan"
        url = self.base_url + "/chat/completions"
        timeout = (15, max(30, int(self.cfg.request_timeout or 300)))
        last = ""
        adaptations = 0
        attempt = 0
        while attempt < self.max_attempts:
            try:
                r = self.post_cancellable(self._sess(), url, json=self._payload(system, user, max_tokens),
                                          headers=headers,
                                      timeout=timeout)
            except (requests.ConnectionError, requests.Timeout) as e:
                last = f"{type(e).__name__}: {e}"
                attempt += 1
                if attempt >= 3 and isinstance(e, requests.ConnectionError):
                    raise TranslatorFatalError(f"Cannot reach {self.base_url}: {e}. Check the server URL "
                                               "and your internet connection.") from e
                self.sleep_cancellable(min(30.0, 2.0 ** attempt))
                continue
            status, text = r.status_code, r.text or ""
            if status == 200:
                try:
                    data = r.json()
                    choice = (data.get("choices") or [{}])[0]
                    msg = choice.get("message") or {}
                    content = msg.get("content")
                    if isinstance(content, list):      # some servers return content parts
                        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
                    content = content or choice.get("text") or ""
                except (ValueError, KeyError, IndexError, AttributeError) as e:
                    raise RuntimeError(f"Unexpected response from {self.base_url}: {text[:200]}") from e
                if not content.strip() and choice.get("finish_reason") == "length":
                    # Reasoning models spend the token budget on hidden reasoning first.
                    if max_tokens < 16000:
                        max_tokens = min(16000, max(2048, int(max_tokens) * 4))
                        self.log(f"{self.model} used its whole token budget before answering; "
                                 f"retrying with {max_tokens} tokens.", "warning")
                        continue
                    raise RuntimeError(f"{self.model} returned no text (token limit reached).")
                return content
            if status == 401:
                raise TranslatorFatalError("The API key was rejected (401 Unauthorized). Check the key "
                                           "in the translation settings or OPENAI_API_KEY.")
            if status == 403:
                raise TranslatorFatalError(f"Access denied (403): {text[:300]}")
            if status == 404:
                raise TranslatorFatalError(f"Not found (404): check the model name '{self.model}' and the "
                                           f"base URL '{self.base_url}'. Server said: {text[:200]}")
            if status in (400, 422) and adaptations < 4 and self._adapt(status, text):
                adaptations += 1
                continue
            if status == 402 or "insufficient_quota" in text:
                raise TranslatorFatalError(f"The API account has no credit or quota left: {text[:200]}")
            if status in RETRY_STATUS:
                attempt += 1
                delay = _retry_after(r.headers)
                if delay is None:
                    delay = min(60.0, 2.0 ** attempt) + random.uniform(0, 0.5)
                last = f"HTTP {status}: {text[:200]}"
                if attempt < self.max_attempts:
                    self.log(f"Server busy ({status}); retrying in {delay:.0f} s...", "warning")
                    self.sleep_cancellable(min(delay, 120.0))
                continue
            raise RuntimeError(f"HTTP {status} from {self.base_url}: {text[:300]}")
        raise RuntimeError(f"Request failed after {self.max_attempts} attempts ({last})")
