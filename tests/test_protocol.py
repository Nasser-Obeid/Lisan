"""LLM translation protocol: parsing, validation, every fallback path, OOM shrink, refine, cache resume."""
from __future__ import annotations

import json
import re

import pytest

from lisan.config import TranslationConfig
from lisan.models import TranslationItem
from lisan.progress import CallbackReporter
from lisan.translate import prompts
from lisan.translate.base import TranslatorFatalError, split_into_chunks
from lisan.translate.cache import TranslationCache, make_key
from lisan.translate.protocol import (LLMTranslator, clean_segment, extract_json, parse_response,
                                      script_problem, validate_segments)

AR = "مرحبا بكم في هذا الاختبار"


def ar_words(n: int) -> str:
    base = ["مرحبا", "بكم", "في", "هذا", "الاختبار", "اليوم", "معا", "جدا"]
    return " ".join(base[i % len(base)] for i in range(max(1, n)))


def request_items(user: str) -> list[dict]:
    """Pull the JSON payload out of a protocol user message."""
    payload = json.loads(user[user.index("{"):user.rindex("}") + 1])
    return payload.get("items", [])


def good_json(user: str, lang: str = "ar") -> str:
    items = request_items(user)
    out = []
    for it in items:
        segs = it.get("segments") or it.get("draft")
        if lang == "ar":
            out.append({"id": it["id"], "segments": [ar_words(len(s.split())) for s in segs]})
        else:
            out.append({"id": it["id"], "segments": ["FR " + s for s in segs]})
    return json.dumps({"items": out}, ensure_ascii=False)


class Scripted(LLMTranslator):
    """Fake backend: ``responder(call_index, system, user, expect_json) -> str``."""
    backend_id = "fake"

    def __init__(self, responder, cfg=None, logs=None):
        cfg = cfg or TranslationConfig(backend="fake", model="m", batch_size=4, max_retries=2)
        self.logs = logs if logs is not None else []
        super().__init__(cfg, CallbackReporter(lambda k, p: self.logs.append((k, p))))
        self.responder = responder
        self.calls: list[tuple[str, str, bool]] = []

    def complete(self, system, user, max_tokens):
        assert max_tokens > 0
        self.calls.append((system, user, self.expect_json))
        return self.responder(len(self.calls) - 1, system, user, self.expect_json)

    def warnings(self):
        return [p["message"] for k, p in self.logs if k == "log" and p["level"] == "warning"]


ITEMS = [
    TranslationItem(0, ["So what I'm trying to do,", "is just get a timeline."]),
    TranslationItem(1, ["When did you move in", "with your mom again?"]),
    TranslationItem(2, ["Okay."]),
]


# ----------------------------------------------------------------------------- unit: parsing
def test_extract_json_think_fences_trailing_commas():
    raw = ('<think>\nLet me think about {braces} here.\n</think>\nSure! Here it is:\n```json\n'
           '{"items": [{"id": 1, "segments": ["a", "b",],},],}\n```\nHope this helps.')
    assert extract_json(raw) == {"items": [{"id": 1, "segments": ["a", "b"]}]}


def test_extract_json_unterminated_think_and_garbage():
    assert extract_json("<think>still thinking {\"items\": []}") is None
    assert extract_json("no json at all") is None
    assert extract_json('</think>{"items": []}') == {"items": []}


def test_parse_response_shapes():
    assert parse_response('{"items":[{"id":"2","segments":"x"}]}', [1, 2]) == {2: ["x"]}
    assert parse_response('[{"segments":["a"]},{"segments":["b"]}]', [1, 2]) == {1: ["a"], 2: ["b"]}
    assert parse_response('{"segments": ["only"]}', [5]) == {5: ["only"]}
    assert parse_response('{"1": ["a"], "2": ["b"]}', [1, 2]) == {1: ["a"], 2: ["b"]}
    assert parse_response("garbage", [1]) == {}


def test_parse_response_mismatched_ids_use_order():
    # 0-based ids: mixing ids and positions used to give sentence 2 the translation of sentence 3
    raw = '{"items":[{"id":0,"segments":["a"]},{"id":1,"segments":["b"]},{"id":2,"segments":["c"]}]}'
    assert parse_response(raw, [1, 2, 3]) == {1: ["a"], 2: ["b"], 3: ["c"]}
    raw = '{"items":[{"id":1,"segments":["a"]},{"id":1,"segments":["b"]},{"id":3,"segments":["c"]}]}'
    assert parse_response(raw, [1, 2, 3]) == {1: ["a"], 2: ["b"], 3: ["c"]}
    # correct ids in a different order are still trusted
    raw = '{"items":[{"id":2,"segments":["b"]},{"id":1,"segments":["a"]}]}'
    assert parse_response(raw, [1, 2]) == {1: ["a"], 2: ["b"]}


def test_script_check_allows_names_and_acronyms_from_source():
    assert script_problem("I talked to Michael Jordan", "تحدثت إلى Michael Jordan", "ar") is None
    assert script_problem("I talked to Michael Jordan", "我和Michael Jordan谈过", "zh") is None
    assert script_problem("the FBI agent said", "قال عميل FBI", "ar") is None
    # lower-case source words leaking untranslated still count
    assert script_problem("I talked to Michael Jordan", "I talked to Michael Jordan", "ar")
    assert script_problem("we went to the store yesterday", "ذهبنا to the store yesterday", "ar")


def test_clean_segment_arabic_and_labels():
    assert clean_segment("Arabic: \"مَرْحَبًا ٣\"", "ar") == "مرحبا 3"
    assert clean_segment("  Translation:  Bonjour   tout le monde ", "fr") == "Bonjour tout le monde"
    assert clean_segment("<think>x</think>Hola", "es") == "Hola"
    # quotes are kept when the source itself is quoted
    assert clean_segment('"Run!"', "fr", src='"Run!"') == '"Run!"'


def test_script_checks():
    assert script_problem("Hello there my friend", "Hello there my friend", "ar")       # mostly Latin
    assert script_problem("John Smith,", "John Smith,", "ar") is None                   # a name
    assert script_problem("Visit www.example.com", "www.example.com", "ar") is None      # a URL
    assert script_problem("It costs 25.", "25", "ar") is None                           # a number
    assert "Chinese" in script_problem("Hello", "Bonjour 你好", "fr")                     # CJK leak
    assert script_problem("Hello", "Привет", "fr")                                      # Cyrillic leak
    assert "Korean" in script_problem("Hello", "مرحبا 안녕", "ar")
    assert script_problem("Hello", "こんにちは世界", "ja") is None
    assert script_problem("Hello", "你好世界", "zh") is None
    assert script_problem("Hello", "こんにちは", "zh")                                     # kana in Chinese


def test_validate_segments():
    src = ["one two", "three four"]
    assert validate_segments(src, ["a b"], "fr").startswith("returned 1 segments")
    assert "empty" in validate_segments(src, ["a", " "], "fr")
    assert validate_segments(src, None, "fr") == "item missing from the answer"
    assert "not translated" in validate_segments(["this is my long sentence"],
                                                 ["this is my long sentence"], "fr", "en")
    assert validate_segments(src, ["un deux", "trois quatre"], "fr", "en") is None


def test_prompt_contents():
    cfg = TranslationConfig(glossary="Lisan = لسان\nbad line", video_context="Police interview",
                            custom_instructions="Use formal address.")
    sp = prompts.build_system_prompt("en", "ar", cfg)
    for needle in ("Arabic", "EXACTLY the same number of segments", "Lisan = لسان", "Police interview",
                   "Use formal address.", "Modern Standard Arabic", '"items"', "Example"):
        assert needle in sp
    user = prompts.build_user_message([(1, ["a", "b"])], [("prev", "سابق")], ["next one"], "ar")
    payload = json.loads(user[user.index("{"):])
    assert payload["context"][0]["translation"] == "سابق"
    assert payload["items"] == [{"id": 1, "segments": ["a", "b"]}]
    assert payload["next"] == ["next one"]
    assert prompts.parse_glossary("a => b\n# c = d\n- e -> f") == [("a", "b"), ("e", "f")]


def test_split_into_chunks_counts():
    out = split_into_chunks("ما أحاول فعله هو فقط وضع تسلسل زمني", ["So what I'm trying to do,",
                                                                   "is just get a timeline."], "ar")
    assert len(out) == 2 and all(out)


# ----------------------------------------------------------------------------- protocol paths
def test_good_batch_single_request():
    tr = Scripted(lambda i, s, u, j: good_json(u))
    res = tr.translate(ITEMS, "en", "ar")
    assert len(tr.calls) == 1
    assert set(res) == {0, 1, 2}
    assert all(len(res[it.sentence_id]) == len(it.chunks) for it in ITEMS)
    assert re.search(r"[؀-ۿ]", res[0][0])
    assert tr.calls[0][2] is True     # JSON mode requested


def test_wrong_count_goes_to_single_retry():
    def responder(i, s, u, j):
        items = request_items(u)
        if i == 0:   # batch answer: item 2 has one segment instead of two
            data = json.loads(good_json(u))
            data["items"][1]["segments"] = [ar_words(5)]
            return json.dumps(data, ensure_ascii=False)
        assert len(items) == 1 and "rejected" in u    # fallback 1: retried alone with a reminder
        return good_json(u)
    tr = Scripted(responder)
    res = tr.translate(ITEMS, "en", "ar")
    assert len(tr.calls) == 2
    assert len(res[1]) == 2 and all(res[1])


def test_think_and_fences_are_tolerated():
    tr = Scripted(lambda i, s, u, j: "<think>hmm</think>\n```json\n" + good_json(u)[:-1] + ",}\n```")
    res = tr.translate(ITEMS, "en", "ar")
    assert len(tr.calls) == 1 and all(res[it.sentence_id] for it in ITEMS)


def test_garbage_falls_back_to_plain_text_then_split():
    def responder(i, s, u, j):
        if j:
            return "I am sorry, I cannot produce JSON today."
        m = re.search(r"\[TRANSLATE\] (.*)", u)
        return "Arabic: " + ar_words(len(m.group(1).split()))
    tr = Scripted(responder)
    res = tr.translate(ITEMS, "en", "ar")
    # 1 batch + 2 retries x 3 items + 1 plain per item
    assert len(tr.calls) == 1 + 2 * 3 + 3
    for it in ITEMS:
        assert len(res[it.sentence_id]) == len(it.chunks)
        assert any(res[it.sentence_id])
        assert not any("Arabic:" in t for t in res[it.sentence_id])


def test_wrong_script_rejected_then_source_kept_with_warning():
    tr = Scripted(lambda i, s, u, j: json.dumps({"items": [{"id": x["id"], "segments": x["segments"]}
                                                           for x in request_items(u)]})
                  if j else "Sorry, here is English text instead.")
    res = tr.translate(ITEMS[:1], "en", "ar")
    assert res[0] == ITEMS[0].chunks                     # worst case: source text kept
    assert any("keeping the original text" in w for w in tr.warnings())


def test_cjk_leak_rejected_for_french():
    def responder(i, s, u, j):
        if i == 0:
            return json.dumps({"items": [{"id": x["id"], "segments": ["Bonjour 你好" for _ in x["segments"]]}
                                         for x in request_items(u)]}, ensure_ascii=False)
        return good_json(u, "fr")
    tr = Scripted(responder)
    res = tr.translate(ITEMS[:1], "en", "fr")
    assert res[0] == ["FR " + c for c in ITEMS[0].chunks]


def test_request_error_is_not_fatal_but_fatal_error_is():
    def flaky(i, s, u, j):
        if i == 0:
            raise RuntimeError("HTTP 500 temporary")
        return good_json(u)
    tr = Scripted(flaky)
    res = tr.translate(ITEMS, "en", "ar")
    assert all(res[it.sentence_id] != it.chunks for it in ITEMS)

    def fatal(i, s, u, j):
        raise TranslatorFatalError("Ollama is not running")
    with pytest.raises(TranslatorFatalError):
        Scripted(fatal).translate(ITEMS, "en", "ar")


def test_repeated_failures_become_fatal():
    def always(i, s, u, j):
        raise RuntimeError("bad request: unknown parameter")
    with pytest.raises(TranslatorFatalError, match="keep failing"):
        Scripted(always).translate(ITEMS, "en", "ar")


def test_oom_shrinks_batch():
    released = []

    def responder(i, s, u, j):
        if len(request_items(u)) > 1:
            raise RuntimeError("CUDA out of memory. Tried to allocate 1.2 GiB")
        return good_json(u)

    class OOMy(Scripted):
        def on_oom(self):
            released.append(True)

    cfg = TranslationConfig(backend="fake", model="m", batch_size=8)
    tr = OOMy(responder, cfg)
    res = tr.translate(ITEMS, "en", "ar")
    assert tr.batch_size == 1
    assert released
    assert all(res[it.sentence_id] != it.chunks for it in ITEMS)
    assert any("reducing the batch" in w for w in tr.warnings())


def test_refine_pass_replaces_drafts():
    def responder(i, s, u, j):
        if "proofreader" in s:
            items = request_items(u)
            assert all("draft" in it and "source" in it for it in items)
            return json.dumps({"items": [{"id": it["id"], "segments": ["مراجعة " + d for d in it["draft"]]}
                                         for it in items]}, ensure_ascii=False)
        return good_json(u)
    cfg = TranslationConfig(backend="fake", model="m", batch_size=4, refine=True)
    tr = Scripted(responder, cfg)
    res = tr.translate(ITEMS, "en", "ar")
    assert len(tr.calls) == 2
    assert all(t.startswith("مراجعة") for t in res[0])


def test_context_and_lookahead_are_sent():
    cfg = TranslationConfig(backend="fake", model="m", batch_size=1, context_sentences=2)
    tr = Scripted(lambda i, s, u, j: good_json(u), cfg)
    tr.translate(ITEMS, "en", "ar")
    second = json.loads(tr.calls[1][1][tr.calls[1][1].index("{"):])
    assert second["context"][0]["source"] == ITEMS[0].text
    assert second["next"] == [ITEMS[2].text]


def test_cache_resume(tmp_path):
    cfg = TranslationConfig(backend="fake", model="m", batch_size=2)
    cache = TranslationCache(tmp_path, "ar")
    tr = Scripted(lambda i, s, u, j: good_json(u), cfg)
    first = tr.translate(ITEMS, "en", "ar", cache=cache)
    assert (tmp_path / "translations.ar.json").exists()
    assert len(tr.calls) == 2                          # 2 batches (2 + 1 sentences)

    def boom(i, s, u, j):
        raise AssertionError("should come from the cache")
    again = Scripted(boom, cfg).translate(ITEMS, "en", "ar", cache=TranslationCache(tmp_path, "ar"))
    assert again == first

    # partial resume: drop one entry, only that sentence is requested again
    data = json.loads((tmp_path / "translations.ar.json").read_text(encoding="utf-8"))
    key = make_key(cfg, "ar", ITEMS[1].chunks, "en")
    del data["entries"][key]
    (tmp_path / "translations.ar.json").write_text(json.dumps(data), encoding="utf-8")
    tr3 = Scripted(lambda i, s, u, j: good_json(u), cfg)
    tr3.translate(ITEMS, "en", "ar", cache=TranslationCache(tmp_path, "ar"))
    assert len(tr3.calls) == 1 and len(request_items(tr3.calls[0][1])) == 1


def test_cache_key_depends_on_settings():
    a = TranslationConfig(backend="ollama", model="qwen3:8b")
    b = TranslationConfig(backend="ollama", model="qwen3:8b", glossary="x = y")
    assert make_key(a, "ar", ["hi"]) != make_key(b, "ar", ["hi"])
    assert make_key(a, "ar", ["hi"]) != make_key(a, "fr", ["hi"])
    assert make_key(a, "ar", ["hi", "there"]) != make_key(a, "ar", ["hi there"])


def test_failed_sentences_are_not_cached(tmp_path):
    cfg = TranslationConfig(backend="fake", model="m", max_retries=0)
    tr = Scripted(lambda i, s, u, j: "nope", cfg)
    tr.translate(ITEMS[:1], "en", "ar", cache=TranslationCache(tmp_path, "ar"))
    assert len(TranslationCache(tmp_path, "ar")) == 0
