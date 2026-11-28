"""Ollama backend (local server, https://ollama.com). Uses the REST API with ``requests``.

Ollama manages GPU memory itself, so this backend runs in the pipeline's own thread
(needs_subprocess = False). The model is kept loaded for 10 minutes while working and is
unloaded with ``keep_alive: 0`` at the end so the VRAM is free for the next stage.
"""
from __future__ import annotations

import json
import time

from .. import catalog
from .base import TranslatorFatalError
from .protocol import LLMTranslator

DEFAULT_URL = catalog.engine("ollama")["default_base_url"] or "http://localhost:11434"
NOT_RUNNING = ("Ollama is not running - start the Ollama app (or run 'ollama serve'). "
               "Download it from https://ollama.com")


def _url(base_url: str | None) -> str:
    u = (base_url or DEFAULT_URL).strip().rstrip("/")
    if u.endswith("/api"):
        u = u[:-4]
    if u.endswith("/v1"):          # people paste the OpenAI-compatible URL
        u = u[:-3]
    if not u.startswith(("http://", "https://")):
        u = "http://" + u
    return u


def is_running(base_url: str | None = None, timeout: float = 2.0) -> bool:
    import requests
    try:
        r = requests.get(_url(base_url) + "/api/version", timeout=timeout)
        return r.status_code == 200
    except requests.RequestException:
        return False


def list_models(base_url: str | None = None, timeout: float = 5.0) -> list[str]:
    """Installed model names (e.g. ["qwen3:8b", "gemma3:12b"]); [] if Ollama is not reachable."""
    import requests
    try:
        r = requests.get(_url(base_url) + "/api/tags", timeout=timeout)
        r.raise_for_status()
        return sorted(m.get("name") or m.get("model") for m in r.json().get("models", [])
                      if m.get("name") or m.get("model"))
    except (requests.RequestException, ValueError):
        return []


def running_models(base_url: str | None = None, timeout: float = 3.0) -> list[str] | None:
    """Models currently loaded in memory (/api/ps); None if the endpoint is unavailable."""
    import requests
    try:
        r = requests.get(_url(base_url) + "/api/ps", timeout=timeout)
        if r.status_code != 200:
            return None
        return [m.get("name") or m.get("model") for m in r.json().get("models", [])]
    except (requests.RequestException, ValueError):
        return None


def _same_model(a: str, b: str) -> bool:
    def n(x: str) -> str:
        return x if ":" in x else x + ":latest"
    return n(a.strip()) == n(b.strip())


def has_model(name: str, base_url: str | None = None) -> bool:
    return any(_same_model(name, m) for m in list_models(base_url))


def unload_model(base_url: str | None, model: str, timeout: float = 15.0) -> None:
    """Free the model's VRAM now (keep_alive 0). Silent on errors; no-op if it is not loaded."""
    import requests
    if not model:
        return
    loaded = running_models(base_url)
    if loaded is not None and not any(_same_model(model, m) for m in loaded if m):
        return
    try:
        requests.post(_url(base_url) + "/api/generate", json={"model": model, "keep_alive": 0},
                      timeout=timeout)
    except requests.RequestException:
        pass


def pull_model(name: str, base_url: str | None = None, reporter=None, timeout: float = 3600.0) -> None:
    """Download a model with streaming progress (like 'ollama pull')."""
    import requests
    reporter_log = (lambda m, lvl="info": reporter.log(m, lvl)) if reporter else (lambda m, lvl="info": None)
    reporter_log(f"Downloading Ollama model {name} (first run only)... this can take a while.")
    try:
        with requests.post(_url(base_url) + "/api/pull", json={"model": name, "name": name, "stream": True},
                           stream=True, timeout=(10, timeout)) as r:
            if r.status_code != 200:
                raise TranslatorFatalError(f"Could not download '{name}': {r.text[:300]}. "
                                           f"Check the name, or run: ollama pull {name}")
            last_status, last_t = "", 0.0
            for line in r.iter_lines():
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if ev.get("error"):
                    raise TranslatorFatalError(f"Could not download '{name}': {ev['error']}. "
                                               f"Try: ollama pull {name}")
                status = ev.get("status", "")
                total, done = ev.get("total") or 0, ev.get("completed") or 0
                if total and reporter is not None and time.monotonic() - last_t > 0.5:
                    last_t = time.monotonic()
                    reporter.progress(min(1.0, done / total),
                                      f"Downloading {name}: {done / 2**20:,.0f} / {total / 2**20:,.0f} MB")
                is_layer = status.startswith("pulling ") and status != "pulling manifest"
                if status and status != last_status and not is_layer:
                    reporter_log(f"  {status}")
                last_status = status
    except requests.RequestException as e:
        raise TranslatorFatalError(f"Could not download '{name}' from Ollama: {e}") from e
    reporter_log(f"Model {name} is ready.")


class OllamaTranslator(LLMTranslator):
    needs_subprocess = False
    backend_id = "ollama"

    def __init__(self, cfg, reporter=None) -> None:
        super().__init__(cfg, reporter)
        self.base_url = _url(cfg.base_url)
        self.model = (cfg.model or catalog.engine("ollama")["default_model"]).strip()
        self._send_think = True
        self._pulled = False
        self._session = None

    # ------------------------------------------------------------------ lifecycle
    def _sess(self):
        if self._session is None:
            import requests
            self._session = requests.Session()
        return self._session

    def load(self) -> None:
        if not is_running(self.base_url, timeout=4.0):
            raise TranslatorFatalError(NOT_RUNNING)
        if not has_model(self.model, self.base_url):
            self._auto_pull()
        self.log(f"Using Ollama model {self.model}")

    def _auto_pull(self) -> None:
        if self._pulled:
            raise TranslatorFatalError(f"Ollama model not found - run: ollama pull {self.model}")
        self._pulled = True
        pull_model(self.model, self.base_url, self.reporter)

    def unload(self) -> None:
        unload_model(self.base_url, self.model)
        if self._session is not None:
            try:
                self._session.close()
            except Exception:
                pass
            self._session = None

    # ------------------------------------------------------------------ request
    def complete(self, system: str, user: str, max_tokens: int) -> str:
        import requests
        is_qwen3 = "qwen3" in self.model.lower()
        for _attempt in range(3):
            u = user
            if not self._send_think and is_qwen3:
                u = user + " /no_think"
            payload = {
                "model": self.model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": u}],
                "stream": False,
                "keep_alive": "10m",
                "options": {"temperature": float(self.cfg.temperature), "num_ctx": 8192,
                            "num_predict": int(max_tokens)},
            }
            if self._send_think:
                payload["think"] = False
            if self.expect_json:
                payload["format"] = "json"
            try:
                r = self.post_cancellable(self._sess(), self.base_url + "/api/chat", json=payload,
                                      timeout=(10, max(30, int(self.cfg.request_timeout or 300))))
            except requests.ConnectionError as e:
                raise TranslatorFatalError(NOT_RUNNING) from e
            except requests.Timeout as e:
                raise RuntimeError(f"Ollama did not answer within {self.cfg.request_timeout} s") from e
            text = r.text or ""
            low = text.lower()
            if r.status_code == 400 and "think" in low and self._send_think:
                self._send_think = False          # older Ollama or a model without thinking support
                continue
            if r.status_code == 404 or ("not found" in low and "model" in low and r.status_code >= 400):
                self._auto_pull()
                continue
            if r.status_code >= 400:
                err = text
                try:
                    err = r.json().get("error", text)
                except ValueError:
                    pass
                if "requires more system memory" in str(err).lower():
                    raise TranslatorFatalError(f"Ollama: {err}. Choose a smaller model (e.g. qwen3:4b) "
                                               "or close other programs.")
                raise RuntimeError(f"Ollama error {r.status_code}: {str(err)[:300]}")
            try:
                data = r.json()
            except ValueError as e:
                raise RuntimeError(f"Ollama returned invalid JSON: {text[:200]}") from e
            msg = data.get("message") or {}
            return msg.get("content") or data.get("response") or ""
        raise RuntimeError("Ollama request failed after retries")
