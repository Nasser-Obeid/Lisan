"""Language table used everywhere (GUI pickers, prompts, NLLB codes, line breaking, MKV tags).

``code`` is the ISO 639-1 code Whisper uses (plus "yue" and "zh-TW").
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    code: str            # ISO 639-1 / Whisper code
    name: str            # English name
    native: str          # endonym, shown in the GUI
    nllb: str            # NLLB-200 / FLORES-200 code
    iso639_2: str        # 3-letter code for MKV/MP4 track metadata
    rtl: bool = False    # right-to-left script
    no_spaces: bool = False  # script written without spaces between words (break by character)
    cps: float = 17.0    # comfortable reading speed, characters per second
    line_chars: int = 42 # default max characters per line
    prompt_note: str = ""    # extra guidance for LLM translators


_L = Language
LANGUAGES: list[Language] = [
    _L("en", "English", "English", "eng_Latn", "eng"),
    _L("ar", "Arabic", "العربية", "arb_Arab", "ara", rtl=True, cps=15, line_chars=40,
       prompt_note="Use Modern Standard Arabic (Fusha), not dialect. No diacritics (tashkeel). "
                   "Use Western digits (0-9). Transliterate names into Arabic script."),
    _L("zh", "Chinese (Simplified)", "简体中文", "zho_Hans", "chi", no_spaces=True, cps=9, line_chars=18,
       prompt_note="Use Simplified Chinese characters and full-width Chinese punctuation."),
    _L("zh-TW", "Chinese (Traditional)", "繁體中文", "zho_Hant", "chi", no_spaces=True, cps=9, line_chars=18,
       prompt_note="Use Traditional Chinese characters (Taiwan usage)."),
    _L("yue", "Cantonese", "粵語", "yue_Hant", "chi", no_spaces=True, cps=9, line_chars=18),
    _L("ja", "Japanese", "日本語", "jpn_Jpan", "jpn", no_spaces=True, cps=10, line_chars=20),
    _L("ko", "Korean", "한국어", "kor_Hang", "kor", cps=12, line_chars=24),
    _L("es", "Spanish", "Español", "spa_Latn", "spa"),
    _L("fr", "French", "Français", "fra_Latn", "fre"),
    _L("de", "German", "Deutsch", "deu_Latn", "ger"),
    _L("it", "Italian", "Italiano", "ita_Latn", "ita"),
    _L("pt", "Portuguese", "Português", "por_Latn", "por"),
    _L("ru", "Russian", "Русский", "rus_Cyrl", "rus"),
    _L("uk", "Ukrainian", "Українська", "ukr_Cyrl", "ukr"),
    _L("tr", "Turkish", "Türkçe", "tur_Latn", "tur"),
    _L("fa", "Persian", "فارسی", "pes_Arab", "per", rtl=True, cps=15, line_chars=40),
    _L("ur", "Urdu", "اردو", "urd_Arab", "urd", rtl=True, cps=15, line_chars=40),
    _L("he", "Hebrew", "עברית", "heb_Hebr", "heb", rtl=True, cps=15, line_chars=40),
    _L("hi", "Hindi", "हिन्दी", "hin_Deva", "hin", cps=15),
    _L("bn", "Bengali", "বাংলা", "ben_Beng", "ben", cps=15),
    _L("pa", "Punjabi", "ਪੰਜਾਬੀ", "pan_Guru", "pan", cps=15),
    _L("ta", "Tamil", "தமிழ்", "tam_Taml", "tam", cps=14),
    _L("te", "Telugu", "తెలుగు", "tel_Telu", "tel", cps=14),
    _L("mr", "Marathi", "मराठी", "mar_Deva", "mar", cps=15),
    _L("gu", "Gujarati", "ગુજરાતી", "guj_Gujr", "guj", cps=15),
    _L("kn", "Kannada", "ಕನ್ನಡ", "kan_Knda", "kan", cps=14),
    _L("ml", "Malayalam", "മലയാളം", "mal_Mlym", "mal", cps=14),
    _L("si", "Sinhala", "සිංහල", "sin_Sinh", "sin", cps=14),
    _L("ne", "Nepali", "नेपाली", "npi_Deva", "nep", cps=15),
    _L("id", "Indonesian", "Bahasa Indonesia", "ind_Latn", "ind"),
    _L("ms", "Malay", "Bahasa Melayu", "zsm_Latn", "may"),
    _L("tl", "Filipino (Tagalog)", "Filipino", "tgl_Latn", "tgl"),
    _L("vi", "Vietnamese", "Tiếng Việt", "vie_Latn", "vie"),
    _L("th", "Thai", "ไทย", "tha_Thai", "tha", no_spaces=True, cps=12, line_chars=35),
    _L("lo", "Lao", "ລາວ", "lao_Laoo", "lao", no_spaces=True, cps=12, line_chars=35),
    _L("km", "Khmer", "ខ្មែរ", "khm_Khmr", "khm", no_spaces=True, cps=12, line_chars=35),
    _L("my", "Burmese", "မြန်မာ", "mya_Mymr", "bur", no_spaces=True, cps=12, line_chars=35),
    _L("nl", "Dutch", "Nederlands", "nld_Latn", "dut"),
    _L("pl", "Polish", "Polski", "pol_Latn", "pol"),
    _L("cs", "Czech", "Čeština", "ces_Latn", "cze"),
    _L("sk", "Slovak", "Slovenčina", "slk_Latn", "slo"),
    _L("sl", "Slovenian", "Slovenščina", "slv_Latn", "slv"),
    _L("hr", "Croatian", "Hrvatski", "hrv_Latn", "hrv"),
    _L("sr", "Serbian", "Српски", "srp_Cyrl", "srp"),
    _L("bs", "Bosnian", "Bosanski", "bos_Latn", "bos"),
    _L("mk", "Macedonian", "Македонски", "mkd_Cyrl", "mac"),
    _L("bg", "Bulgarian", "Български", "bul_Cyrl", "bul"),
    _L("ro", "Romanian", "Română", "ron_Latn", "rum"),
    _L("hu", "Hungarian", "Magyar", "hun_Latn", "hun"),
    _L("el", "Greek", "Ελληνικά", "ell_Grek", "gre"),
    _L("sv", "Swedish", "Svenska", "swe_Latn", "swe"),
    _L("no", "Norwegian", "Norsk", "nob_Latn", "nor"),
    _L("da", "Danish", "Dansk", "dan_Latn", "dan"),
    _L("fi", "Finnish", "Suomi", "fin_Latn", "fin"),
    _L("is", "Icelandic", "Íslenska", "isl_Latn", "ice"),
    _L("et", "Estonian", "Eesti", "est_Latn", "est"),
    _L("lv", "Latvian", "Latviešu", "lvs_Latn", "lav"),
    _L("lt", "Lithuanian", "Lietuvių", "lit_Latn", "lit"),
    _L("ca", "Catalan", "Català", "cat_Latn", "cat"),
    _L("gl", "Galician", "Galego", "glg_Latn", "glg"),
    _L("eu", "Basque", "Euskara", "eus_Latn", "baq"),
    _L("cy", "Welsh", "Cymraeg", "cym_Latn", "wel"),
    _L("sq", "Albanian", "Shqip", "als_Latn", "alb"),
    _L("hy", "Armenian", "Հայերեն", "hye_Armn", "arm"),
    _L("ka", "Georgian", "ქართული", "kat_Geor", "geo"),
    _L("az", "Azerbaijani", "Azərbaycanca", "azj_Latn", "aze"),
    _L("kk", "Kazakh", "Қазақ", "kaz_Cyrl", "kaz"),
    _L("uz", "Uzbek", "Oʻzbek", "uzn_Latn", "uzb"),
    _L("tg", "Tajik", "Тоҷикӣ", "tgk_Cyrl", "tgk"),
    _L("mn", "Mongolian", "Монгол", "khk_Cyrl", "mon"),
    _L("be", "Belarusian", "Беларуская", "bel_Cyrl", "bel"),
    _L("ps", "Pashto", "پښتو", "pbt_Arab", "pus", rtl=True, cps=15, line_chars=40),
    _L("sd", "Sindhi", "سنڌي", "snd_Arab", "snd", rtl=True, cps=15, line_chars=40),
    _L("ku", "Kurdish (Kurmanji)", "Kurdî", "kmr_Latn", "kur"),
    _L("sw", "Swahili", "Kiswahili", "swh_Latn", "swa"),
    _L("am", "Amharic", "አማርኛ", "amh_Ethi", "amh", cps=14),
    _L("ha", "Hausa", "Hausa", "hau_Latn", "hau"),
    _L("yo", "Yoruba", "Yorùbá", "yor_Latn", "yor"),
    _L("so", "Somali", "Soomaali", "som_Latn", "som"),
    _L("af", "Afrikaans", "Afrikaans", "afr_Latn", "afr"),
]

BY_CODE: dict[str, Language] = {l.code: l for l in LANGUAGES}

# Whisper names some codes differently or supports languages not in the table above.
_ALIASES = {"jw": "id", "iw": "he", "nn": "no", "nb": "no", "zh-cn": "zh", "zh-hans": "zh",
            "zh-hant": "zh-TW", "zh-tw": "zh-TW", "fil": "tl"}

#: codes Whisper accepts for forced source language (subset that exists in our table)
WHISPER_SOURCE_CODES = [l.code for l in LANGUAGES if l.code not in ("zh-TW",)]


def get(code: str) -> Language:
    """Return the Language for ``code``; unknown codes get a generic left-to-right entry."""
    if not code:
        return BY_CODE["en"]
    c = _ALIASES.get(code.lower(), code)
    if c in BY_CODE:
        return BY_CODE[c]
    lc = c.lower()
    for l in LANGUAGES:
        if l.code.lower() == lc:
            return l
    return Language(code=c, name=c, native=c, nllb="", iso639_2="und")


def name(code: str) -> str:
    return get(code).name


def is_rtl(code: str) -> bool:
    return get(code).rtl


def whisper_code(code: str) -> str:
    """Code to pass to Whisper's ``language=`` argument."""
    return {"zh-TW": "zh"}.get(code, code)
