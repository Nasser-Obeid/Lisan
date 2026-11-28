"""Cancel must interrupt a slow network translation request quickly (not wait for the timeout)."""
import threading
import time

import pytest

from lisan.config import TranslationConfig
from lisan.progress import CancelToken, Cancelled
from lisan.translate.base import Translator


class _SlowSession:
    def post(self, url, **kw):
        time.sleep(3.0)
        return "late"


class _T(Translator):
    def translate(self, items, source_lang, target_lang, cancel=None, cache=None):
        return {}


def test_post_cancellable_returns_quickly_on_cancel():
    t = _T(TranslationConfig())
    tok = CancelToken()
    t.cancel_token = tok
    threading.Timer(0.2, tok.cancel).start()
    t0 = time.monotonic()
    with pytest.raises(Cancelled):
        t.post_cancellable(_SlowSession(), "http://x")
    assert time.monotonic() - t0 < 1.5


def test_post_cancellable_passes_result_and_errors():
    class Ok:
        def post(self, url, **kw):
            return kw["json"]

    class Bad:
        def post(self, url, **kw):
            raise ValueError("boom")

    t = _T(TranslationConfig())
    t.cancel_token = CancelToken()
    assert t.post_cancellable(Ok(), "u", json={"a": 1}) == {"a": 1}
    with pytest.raises(ValueError):
        t.post_cancellable(Bad(), "u")
    t.cancel_token = None
    assert t.post_cancellable(Ok(), "u", json=2) == 2


def test_sleep_cancellable():
    t = _T(TranslationConfig())
    tok = CancelToken()
    t.cancel_token = tok
    threading.Timer(0.2, tok.cancel).start()
    t0 = time.monotonic()
    with pytest.raises(Cancelled):
        t.sleep_cancellable(5)
    assert time.monotonic() - t0 < 1.0
