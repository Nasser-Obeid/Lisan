"""Ollama and OpenAI-compatible clients against a local fake HTTP server (no network needed)."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from lisan.config import TranslationConfig
from lisan.models import TranslationItem
from lisan.progress import CallbackReporter
from lisan.translate import BACKENDS, get_translator, translate_languages
from lisan.translate.base import TranslatorFatalError
from lisan.translate import ollama, openai_compat


class FakeServer:
    """``handler(method, path, body_dict, headers) -> (status, payload, extra_headers)``;
    a list payload is streamed as JSON lines."""

    def __init__(self, handler):
        self.handler = handler
        self.requests: list[tuple[str, str, dict]] = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _do(self, method):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                body = json.loads(raw) if raw else {}
                outer.requests.append((method, self.path, body))
                status, payload, extra = outer.handler(method, self.path, body, dict(self.headers))
                if isinstance(payload, list):
                    data = b"".join(json.dumps(x).encode() + b"\n" for x in payload)
                else:
                    data = json.dumps(payload).encode() if not isinstance(payload, str) else payload.encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._do("GET")

            def do_POST(self):
                self._do("POST")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def server():
    made = []

    def make(handler):
        s = FakeServer(handler)
        made.append(s)
        return s
    yield make
    for s in made:
        s.close()


def answer_items(user: str, prefix: str = "FR ") -> str:
    payload = json.loads(user[user.index("{"):user.rindex("}") + 1])
    return json.dumps({"items": [{"id": it["id"], "segments": [prefix + s for s in it["segments"]]}
                                 for it in payload["items"]]})


ITEMS = [TranslationItem(0, ["Hello there,", "my friend."]), TranslationItem(1, ["See you soon."])]


def rec():
    logs = []
    return logs, CallbackReporter(lambda k, p: logs.append((k, p)))


# ----------------------------------------------------------------------------- Ollama
def test_ollama_full_flow_with_pull_and_think_fallback(server, tmp_path):
    state = {"installed": False, "loaded": False}

    def h(method, path, body, headers):
        if path == "/api/version":
            return 200, {"version": "0.5.0"}, None
        if path == "/api/tags":
            return 200, {"models": [{"name": "qwen3:8b"}] if state["installed"] else []}, None
        if path == "/api/pull":
            state["installed"] = True
            return 200, [{"status": "pulling manifest"},
                         {"status": "pulling abc", "digest": "abc", "total": 100, "completed": 50},
                         {"status": "pulling abc", "digest": "abc", "total": 100, "completed": 100},
                         {"status": "success"}], None
        if path == "/api/chat":
            if "think" in body:
                return 400, {"error": "invalid option: think"}, None
            assert body["stream"] is False and body["keep_alive"] == "10m"
            assert body["options"]["num_ctx"] == 8192 and "num_predict" in body["options"]
            assert body["format"] == "json"
            assert body["messages"][1]["content"].endswith("/no_think")    # qwen3 without think param
            state["loaded"] = True
            return 200, {"message": {"role": "assistant",
                                     "content": "<think></think>" + answer_items(body["messages"][1]["content"])}}, None
        if path == "/api/ps":
            return 200, {"models": [{"name": "qwen3:8b"}] if state["loaded"] else []}, None
        if path == "/api/generate":
            assert body["keep_alive"] == 0
            state["loaded"] = False
            return 200, {"done": True}, None
        return 404, {"error": "?"}, None

    srv = server(h)
    cfg = TranslationConfig(backend="ollama", model="qwen3:8b", base_url=srv.url + "/", target_languages=["fr"])
    logs, rep = rec()
    tr = get_translator(cfg, rep)
    assert tr.needs_subprocess is False
    tr.load()
    assert any(p[1] == "/api/pull" for p in srv.requests)
    out = translate_languages(tr, ITEMS, "en", ["fr"], str(tmp_path), rep)
    assert out["fr"][0] == ["FR Hello there,", "FR my friend."]
    tr.unload()
    assert state["loaded"] is False
    assert any("Downloading Ollama model" in p["message"] for k, p in logs if k == "log")
    assert any(k == "progress" and "Downloading" in p["message"] for k, p in logs)
    # helpers
    assert ollama.is_running(srv.url) and ollama.list_models(srv.url) == ["qwen3:8b"]
    n = len(srv.requests)
    ollama.unload_model(srv.url, "qwen3:8b")          # not loaded any more: no /api/generate call
    assert not any(r[1] == "/api/generate" for r in srv.requests[n:])


def test_ollama_not_running_and_unknown_model(server):
    cfg = TranslationConfig(backend="ollama", model="qwen3:8b", base_url="http://127.0.0.1:9")
    with pytest.raises(TranslatorFatalError, match="Ollama is not running"):
        get_translator(cfg).load()
    assert ollama.is_running("http://127.0.0.1:9", timeout=0.5) is False
    assert ollama.list_models("http://127.0.0.1:9", timeout=0.5) == []

    def h(method, path, body, headers):
        if path == "/api/version":
            return 200, {"version": "0.9"}, None
        if path == "/api/tags":
            return 200, {"models": []}, None
        if path == "/api/pull":
            return 200, [{"status": "pulling manifest"}, {"error": "pull model manifest: file does not exist"}], None
        return 404, {}, None
    srv = server(h)
    with pytest.raises(TranslatorFatalError, match="ollama pull nonexistent:1b"):
        get_translator(TranslationConfig(backend="ollama", model="nonexistent:1b", base_url=srv.url)).load()


# ----------------------------------------------------------------------------- OpenAI-compatible
def test_openai_retry_after_and_param_adaptation(server, monkeypatch):
    sleeps = []
    monkeypatch.setattr(openai_compat.OpenAICompatTranslator, "sleep_cancellable",
                        lambda self, s: sleeps.append(s))
    state = {"n": 0}

    def h(method, path, body, headers):
        assert path == "/v1/chat/completions"
        assert headers.get("Authorization") == "Bearer sk-test"
        state["n"] += 1
        if state["n"] == 1:
            return 429, {"error": {"message": "rate limited"}}, {"Retry-After": "3"}
        if state["n"] == 2:
            return 503, {"error": "overloaded"}, None
        if "max_tokens" in body:
            return 400, {"error": {"message": "Unsupported parameter: 'max_tokens'. Use 'max_completion_tokens'"}}, None
        assert body["response_format"] == {"type": "json_object"}
        return 200, {"choices": [{"message": {"content": answer_items(body["messages"][1]["content"])}}]}, None

    srv = server(h)
    cfg = TranslationConfig(backend="openai", model="gpt-x", base_url=srv.url + "/v1", api_key="sk-test")
    logs, rep = rec()
    tr = get_translator(cfg, rep)
    tr.load()
    res = tr.translate(ITEMS, "en", "fr")
    assert res[1] == ["FR See you soon."]
    assert sleeps[0] == 3.0 and len(sleeps) == 2
    assert tr._token_param == "max_completion_tokens"


def test_openai_401_is_fatal_and_key_required(server, monkeypatch):
    srv = server(lambda m, p, b, h: (401, {"error": {"message": "Incorrect API key"}}, None))
    cfg = TranslationConfig(backend="openai", model="gpt-x", base_url=srv.url, api_key="bad")
    with pytest.raises(TranslatorFatalError, match="401"):
        get_translator(cfg).translate(ITEMS, "en", "fr")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(TranslatorFatalError, match="API key"):
        get_translator(TranslationConfig(backend="openai", base_url="https://api.example.com/v1")).load()
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env")
    t = get_translator(TranslationConfig(backend="openai", base_url="https://api.example.com/v1"))
    assert t.api_key == "sk-env"
    get_translator(TranslationConfig(backend="openai", base_url="http://localhost:1234/v1")).load()   # local: no key


def test_backends_catalog_and_factory():
    ids = [b["id"] for b in BACKENDS]
    assert ids == ["ollama", "transformers", "openai", "nllb", "none"]
    assert "qwen3:8b" in BACKENDS[0]["suggested_models"]
    assert get_translator(TranslationConfig(backend="transformers")).needs_subprocess
    assert get_translator(TranslationConfig(backend="nllb")).needs_subprocess
    with pytest.raises(ValueError):
        get_translator(TranslationConfig(backend="none"))
    import sys
    assert "torch" not in sys.modules and "transformers" not in sys.modules


class _T:
    """Minimal tensor stand-in: a list of rows."""
    def __init__(self, rows):
        self.rows = rows
        self.shape = (len(rows), len(rows[0]))

    def to(self, _dev):
        return self

    def __getitem__(self, i):
        return self.rows[i]


def test_transformers_complete_filters_kwargs_and_decodes_new_tokens(monkeypatch):
    import contextlib
    import sys
    import types
    from lisan.translate.transformers_llm import TransformersTranslator
    torch = types.ModuleType("torch")
    torch.inference_mode = contextlib.nullcontext
    monkeypatch.setitem(sys.modules, "torch", torch)
    seen = {}

    class Tok:
        pad_token_id, eos_token_id = None, 2

        def apply_chat_template(self, msgs, tokenize=False, add_generation_prompt=True, **kw):
            seen["template_kw"] = kw
            return "PROMPT"

        def __call__(self, text, return_tensors=None, add_special_tokens=True):
            if return_tensors:
                return {"input_ids": _T([[5, 6, 7]]), "attention_mask": _T([[1, 1, 1]]),
                        "token_type_ids": _T([[0, 0, 0]])}
            return {"input_ids": [1] * 10}

        def decode(self, ids, skip_special_tokens=True):
            return "|".join(map(str, ids))

    class Model:
        def generate(self, **kw):
            seen["gen"] = kw
            return [[5, 6, 7, 42, 43]]

    tr = TransformersTranslator(TranslationConfig(backend="transformers", temperature=0.1))
    tr.tok, tr.model = Tok(), Model()
    assert tr.complete("sys", "user", 512) == "42|43"            # only the new tokens
    assert "token_type_ids" not in seen["gen"] and "attention_mask" in seen["gen"]
    assert seen["gen"]["do_sample"] is False and seen["gen"]["pad_token_id"] == 2
    assert seen["template_kw"].get("enable_thinking") is False


def test_openai_reasoning_model_out_of_budget_retries_bigger(server):
    budgets = []

    def h(method, path, body, headers):
        budgets.append(body["max_tokens"])
        if len(budgets) == 1:     # all tokens went to hidden reasoning
            return 200, {"choices": [{"message": {"content": ""}, "finish_reason": "length"}]}, None
        return 200, {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}, None

    srv = server(h)
    tr = get_translator(TranslationConfig(backend="openai", model="r1", base_url=srv.url + "/v1",
                                          api_key="k"))
    assert tr.complete("s", "u", 300) == "ok"
    assert budgets == [300, 2048]
