"""Prompt builders for the LLM translation protocol (JSON in, JSON out)."""
from __future__ import annotations

import json

from .. import languages
from ..config import TranslationConfig

# One short few-shot example per common target; others use the Spanish one, labelled "format only".
_EX_SOURCE = ["So what I'm trying to do,", "is just get a timeline of that night."]
_EXAMPLES = {
    "ar": ["ما أحاول فعله،", "هو فقط وضع تسلسل زمني لتلك الليلة."],
    "fr": ["Ce que j'essaie de faire,", "c'est juste établir la chronologie de cette nuit-là."],
    "es": ["Lo que intento hacer,", "es solo armar una cronología de esa noche."],
    "de": ["Was ich versuche,", "ist nur, den zeitlichen Ablauf dieser Nacht zu klären."],
    "it": ["Quello che sto cercando di fare,", "è solo ricostruire la cronologia di quella notte."],
    "pt": ["O que estou tentando fazer,", "é só montar uma cronologia daquela noite."],
    "ru": ["Я просто пытаюсь", "восстановить хронологию той ночи."],
    "tr": ["Yapmaya çalıştığım şey,", "sadece o gecenin zaman çizelgesini çıkarmak."],
    "zh": ["我想做的，", "只是理清那天晚上的时间线。"],
    "ja": ["私がやろうとしているのは、", "その夜の時系列を整理することだけです。"],
    "ko": ["제가 하려는 건,", "그날 밤의 타임라인을 정리하는 것뿐이에요."],
    "hi": ["मैं बस यह करने की कोशिश कर रहा हूँ,", "कि उस रात की समय-रेखा बना सकूँ।"],
    "fa": ["کاری که می‌خواهم بکنم،", "فقط تهیه یک جدول زمانی از آن شب است."],
}


def parse_glossary(text: str) -> list[tuple[str, str]]:
    """Lines of "source term = target term" (also accepts "=>" and "->")."""
    out: list[tuple[str, str]] = []
    for line in (text or "").splitlines():
        line = line.strip().lstrip("-*• ").strip()
        if not line or line.startswith("#"):
            continue
        for sep in ("=>", "->", "="):
            if sep in line:
                a, b = line.split(sep, 1)
                if a.strip() and b.strip():
                    out.append((a.strip(), b.strip()))
                break
    return out


def _lang_label(code: str) -> str:
    L = languages.get(code)
    return f"{L.name} ({L.native})" if L.native and L.native != L.name else L.name


def _common_rules(source_lang: str, target_lang: str, cfg: TranslationConfig) -> list[str]:
    L = languages.get(target_lang)
    rules = [
        "Translate faithfully and completely: never add, explain, summarise or omit meaning.",
        f"Write natural, concise, spoken {L.name} in subtitle style. Idioms become natural "
        f"{L.name} equivalents; translate meaning, not word by word. Pure hesitations (uh, um) "
        "may be dropped.",
        "Keep names, terms and the way people address each other consistent across the whole video.",
        f"Write in {L.name} script only. Never output text in another language or script, except "
        "names, numbers, code or URLs that must stay as they are.",
    ]
    gl = parse_glossary(cfg.glossary)
    if gl:
        rules.append("Glossary - always use these exact translations:\n" +
                     "\n".join(f"    {a} = {b}" for a, b in gl))
    if L.prompt_note:
        rules.append(L.prompt_note)
    return rules


def _extras(cfg: TranslationConfig) -> str:
    parts = []
    if (cfg.video_context or "").strip():
        parts.append(f"About this video: {cfg.video_context.strip()}")
    if (cfg.custom_instructions or "").strip():
        parts.append(f"Additional instructions from the user:\n{cfg.custom_instructions.strip()}")
    return ("\n\n" + "\n\n".join(parts)) if parts else ""


def example(target_lang: str) -> tuple[list[str], list[str], bool]:
    """(source segments, target segments, is_exact_language)."""
    base = languages.get(target_lang).code
    base = {"zh-TW": "zh", "yue": "zh"}.get(base, base)
    if base in _EXAMPLES:
        return _EX_SOURCE, _EXAMPLES[base], True
    return _EX_SOURCE, _EXAMPLES["es"], False


def build_system_prompt(source_lang: str, target_lang: str, cfg: TranslationConfig) -> str:
    src = languages.name(source_lang) if source_lang else "the original"
    tgt = _lang_label(target_lang)
    tname = languages.name(target_lang)
    rules = _common_rules(source_lang, target_lang, cfg)
    rules[1:1] = [
        "Each item is ONE sentence split into segments that appear on screen one after another. "
        "Return EXACTLY the same number of segments for every item, in the same order. Each output "
        "segment translates its source segment. Move words between ADJACENT segments only when "
        f"{tname} grammar or word order requires it. Never leave a segment empty, never merge or "
        "split segments.",
    ]
    rules.append('"context" holds earlier lines with their translations and "next" holds the lines '
                 "that follow. They are for reference only: do not translate them or include them.")
    rules.append('Output ONLY a JSON object: {"items": [{"id": <id>, "segments": ["...", "..."]}]}. '
                 "No explanations, no markdown, no extra keys.")
    ex_src, ex_tgt, exact = example(target_lang)
    ex_in = json.dumps({"items": [{"id": 1, "segments": ex_src}]}, ensure_ascii=False)
    ex_out = json.dumps({"items": [{"id": 1, "segments": ex_tgt}]}, ensure_ascii=False)
    label = "Example" if exact else "Example (into Spanish; shows the FORMAT only)"
    body = "\n".join(f"- {r}" for r in rules)
    return (f"You are an expert subtitle translator. You translate {src} dialogue into {tgt}.\n\n"
            f"Rules:\n{body}{_extras(cfg)}\n\n{label}:\nInput: {ex_in}\nOutput: {ex_out}")


def build_user_message(items: list[tuple[int, list[str]]], context: list[tuple[str, str]],
                       lookahead: list[str], target_lang: str, reminder: str = "") -> str:
    """``items`` = [(local_id, source segments)], ``context`` = [(source, translation)]."""
    payload: dict = {}
    if context:
        payload["context"] = [{"source": s, "translation": t} for s, t in context]
    payload["items"] = [{"id": i, "segments": segs} for i, segs in items]
    if lookahead:
        payload["next"] = lookahead
    counts = ", ".join(f"id {i}: {len(s)}" for i, s in items)
    msg = (f"Translate every item into {languages.name(target_lang)}. Segments per item - {counts}.\n"
           + json.dumps(payload, ensure_ascii=False, indent=1))
    if reminder:
        msg += f"\n\nIMPORTANT: {reminder}"
    return msg


def build_refine_system(source_lang: str, target_lang: str, cfg: TranslationConfig) -> str:
    tname = languages.name(target_lang)
    src = languages.name(source_lang) if source_lang else "source"
    rules = _common_rules(source_lang, target_lang, cfg)
    rules.insert(0, f"Compare each draft with its {src} source. Fix mistranslations, omissions, "
                    "additions, awkward or unnatural phrasing and inconsistent names. If a draft is "
                    "already correct, return it unchanged.")
    rules.append("Keep EXACTLY the same number of segments per item; each segment must still match "
                 "its source segment. Never leave a segment empty.")
    rules.append('Output ONLY a JSON object: {"items": [{"id": <id>, "segments": ["...", "..."]}]}.')
    body = "\n".join(f"- {r}" for r in rules)
    return (f"You are a senior {tname} subtitle editor and bilingual proofreader.\n\n"
            f"Rules:\n{body}{_extras(cfg)}")


def build_refine_user(items: list[tuple[int, list[str], list[str]]], target_lang: str) -> str:
    payload = {"items": [{"id": i, "source": s, "draft": d} for i, s, d in items]}
    return (f"Proofread these {languages.name(target_lang)} subtitle drafts and return the final "
            "segments.\n" + json.dumps(payload, ensure_ascii=False, indent=1))


def build_plain_system(source_lang: str, target_lang: str, cfg: TranslationConfig) -> str:
    src = languages.name(source_lang) if source_lang else "the original"
    tgt = _lang_label(target_lang)
    rules = _common_rules(source_lang, target_lang, cfg)
    rules.append("Output ONLY the translation of the line marked [TRANSLATE], on a single line. "
                 "No quotes, labels, notes or explanations.")
    body = "\n".join(f"- {r}" for r in rules)
    return (f"You are an expert subtitle translator. You translate {src} dialogue into {tgt}.\n\n"
            f"Rules:\n{body}{_extras(cfg)}")


def build_plain_user(text: str, context: list[tuple[str, str]], lookahead: list[str],
                     reminder: str = "") -> str:
    parts = []
    if context:
        parts.append("Previous lines (context, already translated):")
        for s, t in context:
            parts.append(f"  {s}\n  -> {t}")
    if lookahead:
        parts.append("Next line (context only, do NOT translate): " + " ".join(lookahead))
    parts.append(f"[TRANSLATE] {text}")
    if reminder:
        parts.append(f"IMPORTANT: {reminder}")
    return "\n".join(parts)
