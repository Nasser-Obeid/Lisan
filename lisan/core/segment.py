"""Words -> sentences -> chunks (on-screen cues), plus the shared text helpers.

Why this module exists
----------------------
Whisper's word stream is the only reliable source of *timing*, but its punctuation is
unreliable: on overlapping or noisy speech it often produces long lowercase stretches with no
punctuation at all. The old splitter cut on sentence punctuation, a 1.2 s silence and a 45-word
cap, so cues ended mid-phrase ("...move in with your mom again oh") and the translation was cut
in the same random places.

Lisan separates the two decisions:

* **Sentences** (``build_sentences``) are the *translation unit*. They are cut on real sentence
  punctuation (restored by ``core.punctuate`` when Whisper left it out), on very long silences,
  and on a safety cap that picks the best split point instead of cutting blindly.
* **Chunks** (``plan_chunks``) are the *display unit*. A dynamic program chooses, over every
  possible set of word boundaries, the split of a sentence into cues with the lowest total cost:
  hard limits on characters and duration, good boundaries at punctuation, pauses and conjunctions,
  bad boundaries after articles/prepositions/auxiliaries, a smooth shape cost and a per-cue cost
  so short sentences stay whole.

Everything here is pure Python (stdlib only) and deterministic, so it is fully unit-tested.

The module also hosts the language-aware text helpers used by ``punctuate``, ``align``,
``linebreak`` and ``timing`` (word joining, punctuation classes, per-language lexicons), so that
every stage agrees on what a "sentence end" or a "function word" is.
"""
from __future__ import annotations

import difflib
import math
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Iterable, Optional, Sequence

from .. import languages
from ..config import SegmentationConfig
from ..models import Chunk, Sentence, Word

# =============================================================================================
# Character classes
# =============================================================================================
#: Characters that end a sentence (Latin, CJK full-width, Arabic, Devanagari, Urdu, Myanmar,
#: Khmer, Ethiopic, Armenian). "…" is handled separately because an ellipsis is ambiguous.
SENTENCE_FINAL = set(".?!。？！؟۔।॥။។።։‼⁇⁈⁉")
#: Clause punctuation: a cue boundary right after these reads naturally.
CLAUSE_PUNCT = set(",;:，、；：،؛")
#: Dashes. "--" is normalised by checking the last character.
DASHES = set("-–—―")
#: Closing quotes/brackets that may follow sentence punctuation ('stop."', 'right?)').
CLOSERS = set("\"'”’»›)]}」』】》〉）］｝〕")
#: Opening quotes/brackets/inverted marks that attach to the *next* word.
OPENERS = set("\"'“‘«‹([{「『【《〈（［｛〔¿¡")
#: Characters that may never start a token (they belong to the previous token).
LEADING_FORBIDDEN = SENTENCE_FINAL | CLAUSE_PUNCT | set("…%)]}”’»›」』】》〉）］｝〕‰")

#: Characters that must not start a line in CJK typography (kinsoku): small kana, prolonged
#: sound mark, iteration marks, middle dot. Combined with LEADING_FORBIDDEN by line breaking.
NO_LINE_START = set("ー々ゝゞヽヾ・ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ")

ELLIPSIS_RE = re.compile(r"(?:\.\s*){2,}$|…$")
_BIDI_MARKS = re.compile("[‎‏‪-‮⁦-⁩﻿]")

# Contraction suffixes Whisper sometimes emits as separate tokens ("it" + "'s").
_CONTRACTION_SUFFIX = re.compile(r"^(?:['’](?:s|re|ll|ve|d|m|t)|n['’]t)$", re.IGNORECASE)


def is_letter_or_digit(ch: str) -> bool:
    """True for letters, digits and combining marks (Arabic/Devanagari vowel signs etc.)."""
    return unicodedata.category(ch)[0] in "LNM"


def strip_bidi(text: str) -> str:
    """Remove RLM/LRM and other invisible bidi controls (they are added only by the writers)."""
    return _BIDI_MARKS.sub("", text)


def core_of(token: str) -> str:
    """The token without leading/trailing punctuation, lower-cased ("Again?" -> "again")."""
    s, e = 0, len(token)
    while s < e and not is_letter_or_digit(token[s]):
        s += 1
    while e > s and not is_letter_or_digit(token[e - 1]):
        e -= 1
    return token[s:e].lower()


def norm_token(token: str) -> str:
    """Matching key: lower-case, every non letter/digit removed ("a.m." -> "am", "That's" -> "thats")."""
    return "".join(ch for ch in token.lower() if is_letter_or_digit(ch))


def split_affixes(token: str) -> tuple[str, str, str]:
    """Split a token into (leading punctuation, core, trailing punctuation)."""
    s, e = 0, len(token)
    while s < e and not is_letter_or_digit(token[s]):
        s += 1
    while e > s and not is_letter_or_digit(token[e - 1]):
        e -= 1
    if s >= e:                       # punctuation only
        return "", "", token
    return token[:s], token[s:e], token[e:]


def trailing_punct(token: str) -> str:
    """Trailing punctuation with closing quotes/brackets removed ('fine."' -> '.')."""
    t = token.rstrip()
    while t and t[-1] in CLOSERS:
        t = t[:-1]
    i = len(t)
    while i > 0 and not is_letter_or_digit(t[i - 1]):
        i -= 1
    return t[i:]


def has_sentence_final(token: str) -> bool:
    """True if the token ends in sentence-final punctuation or an ellipsis (closers ignored).

    This is the *lexical* test used to find unpunctuated runs; ``ends_sentence`` adds the
    context-dependent rules (abbreviations, decimals, ellipsis followed by lowercase...).
    """
    p = trailing_punct(token)
    return bool(p) and (p[-1] in SENTENCE_FINAL or p[-1] == "…")


def has_clause_punct(token: str) -> bool:
    p = trailing_punct(token)
    return bool(p) and p[-1] in CLAUSE_PUNCT


def ends_with_dash(token: str) -> bool:
    """True for "was—", "so -", "--" and broken-off words ("wh-"): the speaker stopped there."""
    t = token.rstrip()
    while t and t[-1] in CLOSERS:
        t = t[:-1]
    return bool(t) and t[-1] in DASHES


def is_cased(ch: str) -> bool:
    """True for characters of a bicameral script (Latin, Cyrillic, Greek, Armenian...)."""
    return ch.lower() != ch.upper()


def first_letter(token: str) -> str:
    for ch in token:
        if unicodedata.category(ch)[0] == "L":
            return ch
    return ""


def starts_upper(token: str) -> bool:
    ch = first_letter(token)
    return bool(ch) and ch.isupper()


def starts_lower(token: str) -> bool:
    ch = first_letter(token)
    return bool(ch) and ch.islower()


def capitalize_first(token: str) -> str:
    """Upper-case the first letter, leaving the rest untouched ("¿qué?" -> "¿Qué?")."""
    for i, ch in enumerate(token):
        if unicodedata.category(ch)[0] == "L":
            return token[:i] + ch.upper() + token[i + 1:]
        if ch.isdigit():
            return token
    return token


# --------------------------------------------------------------------- no-space scripts
_NO_SPACE_RANGES = (
    (0x2E80, 0x2FDF), (0x3040, 0x30FF), (0x3100, 0x312F), (0x31A0, 0x31FF), (0x3400, 0x4DBF),
    (0x4E00, 0x9FFF), (0xF900, 0xFAFF), (0xFF66, 0xFF9F), (0x20000, 0x2FA1F),
    (0x0E00, 0x0E7F),    # Thai
    (0x0E80, 0x0EFF),    # Lao
    (0x1780, 0x17FF),    # Khmer
    (0x1000, 0x109F),    # Myanmar
)


def is_no_space_char(ch: str) -> bool:
    """True for characters of scripts written without spaces between words."""
    o = ord(ch)
    return any(a <= o <= b for a, b in _NO_SPACE_RANGES)


def looks_no_space(text: str) -> bool:
    """Heuristic script detection: most letters belong to a no-space script."""
    letters = [ch for ch in text if unicodedata.category(ch)[0] in "LM"]
    if not letters:
        return False
    return sum(1 for ch in letters if is_no_space_char(ch)) >= 0.5 * len(letters)


def lang_no_space(lang: str) -> bool:
    return languages.get(lang).no_spaces


def _is_ascii_alnum(ch: str) -> bool:
    return ch.isascii() and ch.isalnum()


def needs_space(left: str, right: str, no_space: bool) -> bool:
    """Whether a space goes between two adjacent tokens when building display text.

    * No-space scripts: only between two Latin/digit tokens ("用 iPhone 15 拍的").
    * Spaced scripts: always, except before closing punctuation or contraction suffixes and
      after opening quotes/brackets/inverted marks.
    """
    if not left or not right:
        return False
    if no_space:
        return _is_ascii_alnum(left[-1]) and _is_ascii_alnum(right[0])
    if right[0] in LEADING_FORBIDDEN or right[0] in "…" or _CONTRACTION_SUFFIX.match(right):
        return False
    if left[-1] in OPENERS and left[-1] not in "\"'":
        return False
    if len(left) == 1 and left in "\"'":     # a lone straight quote opening a quotation
        return False
    return True


def join_words(texts: Iterable[str], lang: str = "en", no_space: Optional[bool] = None) -> str:
    """Join word tokens into display text, inserting spaces only where the script uses them."""
    if no_space is None:
        no_space = lang_no_space(lang)
    out: list[str] = []
    prev = ""
    for t in texts:
        t = t.strip()
        if not t:
            continue
        if out and needs_space(prev, t, no_space):
            out.append(" ")
        out.append(t)
        prev = t
    return "".join(out)


def tokenize_display(text: str, no_space: Optional[bool] = None) -> list[str]:
    """Split display text into word-like tokens (used for edited text and translations).

    Spaced scripts split on whitespace. No-space scripts split into grapheme clusters, keeping
    Latin/digit runs whole, attaching closing punctuation to the previous unit and opening
    punctuation to the next one.
    """
    text = " ".join(strip_bidi(text).split())
    if no_space is None:
        no_space = looks_no_space(text)
    if not no_space:
        return text.split()
    units: list[str] = []
    pending_open = ""
    for piece in text.split(" "):
        first_in_piece = True
        for g in graphemes(piece):
            c = g[0]
            if units and (c in LEADING_FORBIDDEN or c in NO_LINE_START):
                units[-1] += g                       # closing punctuation / prolonged sound mark
            elif c in OPENERS:
                pending_open += g
            elif (units and not first_in_piece and not pending_open
                  and _is_ascii_alnum(units[-1][-1]) and _is_ascii_alnum(c)):
                units[-1] += g                       # keep "iPhone", "2024" whole
            else:
                units.append(pending_open + g)
                pending_open = ""
            first_in_piece = False
    if pending_open:
        if units:
            units[-1] += pending_open
        else:
            units.append(pending_open)
    return units


def graphemes(text: str) -> list[str]:
    """Approximate grapheme clusters: base character plus combining marks / joiners.

    Good enough to never separate a Thai tone mark, an Arabic vowel sign or an emoji modifier
    from its base character (the full UAX #29 algorithm is not needed for subtitles).
    """
    out: list[str] = []
    join_next = False
    for ch in text:
        cat = unicodedata.category(ch)
        if out and (join_next or cat[0] == "M" or ch in "‍︎️" or
                    0x1F3FB <= ord(ch) <= 0x1F3FF):
            out[-1] += ch
        else:
            out.append(ch)
        join_next = ch == "‍"
    return out


# =============================================================================================
# Lexicons
# =============================================================================================
@dataclass(frozen=True)
class Lexicon:
    """Per-language word lists used to score boundaries.

    ``break_before``: a boundary *before* these reads naturally (conjunctions, relative pronouns,
    discourse markers). ``break_before_weak``: same idea, weaker evidence (fillers, interjections).
    ``no_end``: a cue/line ending *after* these leaves the reader hanging (articles, determiners,
    prepositions, auxiliaries, possessives, subject pronouns, conjunctions).
    ``units``: words that bind to a preceding number ("5 minutes", "2:30 p.m.").
    ``particles``: adverbial particles that bind to the verb before them ("move in", "pick up");
    a boundary before one, right after a content word, is mildly penalised.
    """
    break_before: frozenset[str] = frozenset()
    break_before_weak: frozenset[str] = frozenset()
    no_end: frozenset[str] = frozenset()
    units: frozenset[str] = frozenset()
    number_words: frozenset[str] = frozenset()
    particles: frozenset[str] = frozenset()


def _fs(s: str) -> frozenset[str]:
    return frozenset(s.split())


_COMMON_UNITS = ("% percent per cent dollars dollar bucks euros euro pounds pound yen km kilometers "
                 "kilometres miles mile meters metres m cm mm kg kilos kilograms grams g lb lbs feet "
                 "foot ft inches inch minutes minute min mins seconds second sec secs hours hour hr hrs "
                 "days day weeks week months month years year yrs o'clock am pm a.m p.m a.m. p.m. times "
                 "million millions billion billions thousand thousands hundred hundreds k degrees mph kph "
                 "gb mb tb fps px")

LEXICONS: dict[str, Lexicon] = {
    "en": Lexicon(
        break_before=_fs("and but or nor so because cause 'cause since although though while whereas "
                         "unless until till if when whenever where wherever which who whom whose that "
                         "then after before once however therefore otherwise meanwhile instead plus "
                         "yet okay ok alright anyway actually well now also oh"),
        # Weak: interjections that usually open a new utterance, and subject forms that can only
        # start a clause ("...was missing | I got out of jail" in run-on speech). Hesitation
        # fillers (uh, um, er) are deliberately absent: they sit *inside* phrases ("did you uh
        # move in"), so they are no evidence for a boundary on either side.
        break_before_weak=_fs("yeah yes wow i i'm i've i'll i'd that's it's there's we're "
                              "they're you're he's she's"),
        no_end=_fs("the a an this these those my your his her its our their of to in on at for with "
                   "from by about into onto over under through between without within upon than as "
                   "is am are was were be been being will would shall should can could may might must "
                   "do does did have has had don't doesn't didn't can't couldn't won't wouldn't "
                   "isn't aren't wasn't weren't haven't hasn't hadn't shouldn't i i'm i've i'll i'd "
                   "you're we're they're he's she's it's that's there's what's we've they've "
                   "gonna wanna gotta going very really just some any every each both either neither "
                   "other another same own several few many "
                   "such what which who whom whose whether if when because and or but nor so "
                   "that while although though since unless until we they he she no not "
                   "mr mrs ms dr st"),
        units=_fs(_COMMON_UNITS),
        number_words=_fs("one two three four five six seven eight nine ten eleven twelve thirteen "
                         "fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty "
                         "fifty sixty seventy eighty ninety hundred thousand million billion"),
        particles=_fs("in out up down off on over back away around through")),
    "es": Lexicon(
        break_before=_fs("y e o u pero porque pues entonces cuando aunque mientras si que donde "
                         "quien quienes cual cuales como sino luego después antes bueno vale así "
                         "además también ya o sea"),
        break_before_weak=_fs("ah oh sí yo"),
        no_end=_fs("el la los las un una unos unas lo al del de a en con por para sin sobre entre "
                   "hasta desde hacia según mi mis tu tus su sus nuestro nuestra nuestros nuestras "
                   "vuestro vuestra este esta estos estas ese esa esos esas aquel aquella que y e o u "
                   "pero ni si cuando porque como muy más no se me te le les nos es son está están "
                   "era fue ha han he has hay había va voy vamos ser estar yo"),
        units=_fs(_COMMON_UNITS + " minutos horas años días semanas meses euros dólares millones mil "
                  "por ciento kilómetros metros"),
        number_words=_fs("uno dos tres cuatro cinco seis siete ocho nueve diez veinte treinta cien "
                         "mil millón")),
    "fr": Lexicon(
        break_before=_fs("et mais ou donc car parce puis alors quand lorsque si qui que dont où comme "
                         "pourtant cependant bon enfin ensuite bref voilà sinon tandis"),
        break_before_weak=_fs("ah oh ben je j'ai"),
        no_end=_fs("le la les l' un une des du de d' au aux à en dans sur sous avec sans pour par "
                   "chez entre vers mon ma mes ton ta tes son sa ses notre nos votre vos leur leurs "
                   "ce cet cette ces je j' tu il elle on nous vous ils elles me te se ne n' que qu' "
                   "qui et ou mais si est sont suis es a ai as ont était très plus c'est"),
        units=_fs(_COMMON_UNITS + " minutes heures ans jours semaines mois euros dollars millions "
                  "mille pour cent kilomètres mètres h"),
        number_words=_fs("un deux trois quatre cinq six sept huit neuf dix vingt trente cent mille")),
    "de": Lexicon(
        break_before=_fs("und oder aber denn sondern weil dass wenn als ob obwohl während damit bevor "
                         "nachdem also dann doch jedoch trotzdem deshalb deswegen sonst naja okay gut "
                         "wo wie"),
        break_before_weak=_fs("ah oh na ja ich"),
        no_end=_fs("der die das den dem des ein eine einen einem einer eines mein meine meinen "
                   "meinem meiner dein deine sein seine seinen ihr ihre ihren unser unsere euer "
                   "kein keine keinen zu zum zur von vom mit bei beim nach aus in im an am auf für "
                   "über unter vor durch gegen ohne um ich du er sie es wir ist sind bin bist war "
                   "waren hat haben habe hast wird werden kann können muss müssen soll will und "
                   "oder aber sehr dass weil wenn als ob"),
        units=_fs(_COMMON_UNITS + " minuten stunden jahre jahren tage tagen wochen monate euro "
                  "millionen tausend prozent kilometer meter uhr"),
        number_words=_fs("eins zwei drei vier fünf sechs sieben acht neun zehn zwanzig dreißig "
                         "hundert tausend")),
    "pt": Lexicon(
        break_before=_fs("e ou mas porque porém pois então quando enquanto embora se que onde quem "
                         "como depois antes bem bom aliás contudo entretanto também"),
        break_before_weak=_fs("ah oh sim eu"),
        no_end=_fs("o a os as um uma uns umas de do da dos das em no na nos nas ao aos à às por "
                   "pelo pela pelos pelas para pra com sem sobre entre até meu minha meus minhas teu "
                   "tua seu sua seus suas nosso nossa nossos nossas este esta esse essa aquele "
                   "aquela que e ou mas se eu ele ela nós eles elas é são foi era está estão tem "
                   "têm vai vou muito mais não me te lhe"),
        units=_fs(_COMMON_UNITS + " minutos horas anos dias semanas meses reais euros milhões mil "
                  "por cento quilômetros metros"),
        number_words=_fs("um dois três quatro cinco seis sete oito nove dez vinte trinta cem mil")),
    "it": Lexicon(
        break_before=_fs("e o ma però perché quindi poi allora quando mentre sebbene anche se che "
                         "dove chi come cioè dunque comunque ecco beh insomma"),
        break_before_weak=_fs("ah oh sì io"),
        no_end=_fs("il lo la i gli le un uno una di del dello della dei degli delle a al allo alla "
                   "ai agli alle da dal dalla dai in nel nello nella nei nelle con su sul sulla per "
                   "tra fra mio mia miei mie tuo tua suo sua suoi sue nostro nostra questo questa "
                   "quello quella che e o ma se io tu lui lei noi voi è sono era ha hanno ho molto "
                   "più non mi ti si ci vi"),
        units=_fs(_COMMON_UNITS + " minuti ore anni giorni settimane mesi euro milioni mila per "
                  "cento chilometri metri"),
        number_words=_fs("uno due tre quattro cinque sei sette otto nove dieci venti trenta cento "
                         "mille")),
}

_EMPTY_LEXICON = Lexicon(units=_fs("% ‰"))


def lexicon_for(lang: str) -> Lexicon:
    """Lexicon for a language code ("pt-BR" -> "pt"). Unknown languages get punctuation/pause
    behaviour only (an empty lexicon), which is safe for any script."""
    base = (lang or "en").split("-")[0].lower()
    return LEXICONS.get(base, _EMPTY_LEXICON)


def is_number_token(token: str, lex: Lexicon) -> bool:
    c = core_of(token)
    if not c:
        return False
    if re.fullmatch(r"\d+(?:[.,:/]\d+)*(?:st|nd|rd|th|er|e|º|ª)?", c):
        return True
    return c in lex.number_words


# =============================================================================================
# Abbreviations and sentence ends
# =============================================================================================
#: Never end a sentence (titles and "e.g."-style abbreviations precede more text).
ABBREV_NEVER_END = frozenset(
    "mr. mrs. ms. mx. dr. prof. rev. hon. gen. col. capt. lt. sgt. cpl. gov. sen. rep. pres. "
    "st. mt. vs. v. e.g. i.e. cf. approx. ca. dept. sr. sra. srta. dra. "
    "ud. uds. mme. mlle. z.b. d.h. u.a. bzw. nr. str. hr. sig. dott. ing. avv. "
    "jan. feb. mar. apr. jun. jul. aug. sep. sept. oct. nov. dec.".split())
#: Abbreviations that precede a number ("No. 5", "Vol. 2"); otherwise ordinary words ("No.").
ABBREV_BEFORE_NUMBER = frozenset("no. nos. nr. vol. fig. pp. p. art. ch. sec. núm. n.".split())
#: May end a sentence: only if the next word starts a new sentence (capitalised, not "I").
ABBREV_AMBIGUOUS = frozenset(
    "etc. a.m. p.m. inc. ltd. co. corp. jr. llc. bros. u.s. u.k. e.u. u.n. usw.".split())
_MULTI_INITIAL = re.compile(r"^(?:[a-z]\.){2,}$")
_SINGLE_INITIAL = re.compile(r"^[A-Z]\.$")
_ORDINAL_DOT = re.compile(r"^\d+\.$")
_ALWAYS_CAPITALISED = frozenset({"i", "i'm", "i've", "i'll", "i'd"})


def ends_sentence(word: str, next_word: Optional[str], pause: float = 0.0,
                  lang: str = "en") -> bool:
    """Does ``word`` end a sentence, given the following word and the pause before it?

    Handles abbreviations ("Dr.", "a.m.", "e.g.", "U.S."), initials ("J. K. Rowling"),
    decimals split across tokens ("3." + "5"), German ordinals ("am 5. Mai"), ellipses (an
    ellipsis followed by a lowercase word is a trail-off, not a sentence end), "?!" and closing
    quotes or brackets after the punctuation.
    """
    t = strip_bidi(word).strip()
    if not t:
        return False
    stripped = t
    while stripped and stripped[-1] in CLOSERS:
        stripped = stripped[:-1]
    if not stripped:
        return False
    nxt = (next_word or "").strip()
    next_upper = starts_upper(nxt)

    # Ellipsis: "I was, uh... going" continues; "I don't know... Anyway" ends.
    if ELLIPSIS_RE.search(stripped):
        if not nxt:
            return True
        fl = first_letter(nxt)
        if fl and is_cased(fl):
            return next_upper and (core_of(nxt) not in _ALWAYS_CAPITALISED or pause >= 0.6)
        return pause >= 0.5 or not fl

    last = stripped[-1]
    if last not in SENTENCE_FINAL:
        return False
    if last != ".":
        return True                                   # ? ! 。 ؟ ?! ... are unambiguous

    low = stripped.lower()
    if low in ABBREV_NEVER_END:
        return not nxt
    if low in ABBREV_BEFORE_NUMBER and nxt[:1].isdigit():
        return False
    if _SINGLE_INITIAL.match(stripped) and (next_upper or not nxt):
        return not nxt
    if low in ABBREV_AMBIGUOUS or _MULTI_INITIAL.match(low):
        if not nxt:
            return True
        if not next_upper:
            return False
        if core_of(nxt) in _ALWAYS_CAPITALISED:
            return pause >= 0.6
        return True
    if _ORDINAL_DOT.match(stripped):
        if nxt and nxt[0].isdigit():                  # "3." "5" -> 3.5 split by the tokenizer
            return False
        if lang.split("-")[0].lower() == "de" and nxt:   # "am 5. Mai"
            return False
    return True


# =============================================================================================
# 1. Sanitising Whisper word timings
# =============================================================================================
_MIN_WORD = 0.04          # shortest plausible word duration (s)


def _typical_duration(text: str) -> float:
    """Rough spoken duration of a word: ~75 ms per letter, clamped (used to trim DTW artefacts)."""
    n = max(1, len(norm_token(text)))
    return min(0.15 + 0.075 * n, 0.9)


def _max_plausible(text: str) -> float:
    """Longer than this and the word almost certainly absorbed a silence."""
    n = max(1, len(norm_token(text)))
    return max(1.2, 0.6 + 0.12 * n)


def _is_punct_only(t: str) -> bool:
    return bool(t) and not any(is_letter_or_digit(ch) for ch in t)


def sanitize_words(words: list[Word]) -> list[Word]:
    """Fix Whisper word-timestamp artefacts. Returns new Word objects; the input is untouched.

    1. Strip whitespace/bidi marks, drop empty tokens, and glue punctuation-only tokens ("," "?"
       "..." "”") onto the previous word and opening ones ("¿" "“" "(") onto the next word.
       Contraction suffixes emitted separately ("it" + "'s") are glued too.
    2. Replace NaN/missing times and make starts monotonic (the text order is never changed).
    3. Trim implausibly long words at the edges of speech. Whisper's DTW alignment often lets the
       first word after a silence start inside the silence, or the last word before a silence
       end inside it. That would make cues appear early or linger, and would hide the pause the
       segmenter relies on. The word is cut to a typical duration on the silence side.
    4. Remove overlaps: the earlier word ends where the next one starts.
    5. Give zero/negative-duration words a small positive duration when there is room.
    """
    # ---- 1. text clean-up and punctuation gluing
    items: list[list] = []      # [text, start, end, prob]
    pending_prefix = ""
    pending_start: Optional[float] = None
    for w in words:
        t = strip_bidi(w.text or "").strip()
        t = " ".join(t.split())
        if not t:
            continue
        s, e = _num(w.start), _num(w.end)
        if _is_punct_only(t):
            if all(ch in OPENERS for ch in t) and t not in ("'", '"'):
                pending_prefix += t
                if pending_start is None:
                    pending_start = s
                continue
            if items:
                prev = items[-1]
                prev[0] += t
                if e is not None and (prev[2] is None or e > prev[2]) and t not in ("'", '"'):
                    # A trailing "." rarely carries real audio; only extend a little.
                    prev[2] = e if prev[2] is None else min(e, prev[2] + 0.3)
                continue
            pending_prefix += t
            continue
        if _CONTRACTION_SUFFIX.match(t) and items:
            items[-1][0] += t
            if e is not None:
                items[-1][2] = e
            continue
        if pending_prefix:
            t = pending_prefix + t
            if pending_start is not None and s is not None and pending_start < s and s - pending_start < 0.5:
                s = pending_start
            pending_prefix, pending_start = "", None
        items.append([t, s, e, float(w.prob) if w.prob == w.prob else 1.0])
    if pending_prefix and items:
        items[-1][0] += pending_prefix
    if not items:
        return []

    # ---- 2. missing times and monotonic starts
    n = len(items)
    last_known = 0.0
    for i, it in enumerate(items):
        if it[1] is None:
            it[1] = items[i - 1][2] if i and items[i - 1][2] is not None else last_known
        if it[2] is None:
            nxt = next((items[j][1] for j in range(i + 1, n) if items[j][1] is not None), None)
            it[2] = max(it[1], nxt if nxt is not None else it[1] + _typical_duration(it[0]))
        it[1] = max(0.0, it[1])
        if i:
            it[1] = max(it[1], items[i - 1][1])
        if it[2] < it[1]:
            it[2] = it[1]
        last_known = it[2]

    # ---- 3. implausibly long words at speech edges
    for i, it in enumerate(items):
        dur = it[2] - it[1]
        limit = _max_plausible(it[0])
        if dur <= limit:
            continue
        typical = _typical_duration(it[0])
        gap_before = it[1] - items[i - 1][2] if i else math.inf
        gap_after = items[i + 1][1] - it[2] if i + 1 < n else math.inf
        if gap_after >= 0.3 and gap_after >= gap_before:
            it[2] = it[1] + typical              # end stretched into the silence after
        elif gap_before >= 0.3:
            it[1] = it[2] - typical              # start pulled into the silence before
        elif dur > 2.5 * limit:
            # Continuous speech on both sides but absurdly long: typically the first word of a
            # Whisper segment that inherited the segment start. Keep the end (the onset of the
            # next word is reliable) and move the start.
            it[1] = it[2] - typical

    # ---- 4. overlaps (the order of words is fixed; only boundaries move)
    for i in range(1, n):
        prev, cur = items[i - 1], items[i]
        if cur[1] < prev[2]:
            if cur[1] >= prev[1] + _MIN_WORD:
                prev[2] = cur[1]
            else:
                # The next word starts (almost) together with this one: split the union.
                lo, hi = prev[1], max(prev[2], cur[2])
                mid = lo + (hi - lo) * 0.5
                prev[2] = mid
                cur[1] = mid
                cur[2] = max(cur[2], mid)
        if cur[2] < cur[1]:
            cur[2] = cur[1]

    # ---- 5. zero durations
    for i, it in enumerate(items):
        if it[2] - it[1] >= _MIN_WORD:
            continue
        room_end = items[i + 1][1] if i + 1 < n else it[1] + 10.0
        want = min(_typical_duration(it[0]), 0.2)
        it[2] = min(it[1] + want, max(room_end, it[2]))
        if it[2] - it[1] < _MIN_WORD and i:
            prev = items[i - 1]
            prev_dur = prev[2] - prev[1]
            if prev_dur > 3 * _MIN_WORD:
                take = min(want, prev_dur * 0.4)
                new_start = max(prev[2] - take, prev[1] + _MIN_WORD)
                if new_start < it[1]:
                    prev[2] = new_start
                    it[1] = new_start
                    it[2] = max(it[2], it[1])
    return [Word(text=t, start=round(s, 4), end=round(e, 4), prob=p) for t, s, e, p in items]


def _num(x) -> Optional[float]:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v or v in (math.inf, -math.inf):
        return None
    return v


NEUTRAL_BOUNDARY = 1.3

# =============================================================================================
# Boundary scoring (shared by build_sentences' safety cap and plan_chunks)
# =============================================================================================
def _pause(words: Sequence[Word], k: int) -> float:
    """Silence between words[k-1] and words[k]."""
    return max(0.0, words[k].start - words[k - 1].end)


def boundary_cost(words: Sequence[Word], k: int, lex: Lexicon) -> float:
    """Cost of a cue boundary between ``words[k-1]`` and ``words[k]`` (lower is better, >= 0).

    A boundary without any evidence costs ``NEUTRAL_BOUNDARY`` (1.3). Evidence that it is natural
    (punctuation, a pause, a following conjunction) brings it down to ~0.3 or 0; evidence that it
    splits a tight phrase raises it (+2.5 after "the"/"of"/"my"...). Because the gap between a
    neutral and a good boundary (~1.0) is larger than the cost of one more cue (~0.3-0.5 with
    its shape), the planner would rather make one more, well-formed cue than cut a clause in the
    middle - exactly the failure the user saw ("...move in with your mom again oh"). A split
    after a function word is taken only when nothing else fits the hard limits.
    """
    left, right = words[k - 1].text, words[k].text
    lc, rc = core_of(left), core_of(right)
    cost = NEUTRAL_BOUNDARY

    # Punctuation on the left word: the writer already marked a phrase boundary.
    p = trailing_punct(left)
    if p:
        if p[-1] in SENTENCE_FINAL or p.endswith("…") or ELLIPSIS_RE.search(p):
            cost -= 1.3
        elif p[-1] in ";:；：؛":
            cost -= 1.2
        elif p[-1] in CLAUSE_PUNCT:
            cost -= 1.1
    if ends_with_dash(left):
        cost -= 1.0
    if right and right[0] in OPENERS and right[0] not in "¿¡":
        cost -= 0.7                                    # before a quotation
    elif right and right[0] in "¿¡":
        cost -= 1.1                                    # Spanish question/exclamation starts

    # Pause: people pause between phrases. The longer, the more natural the cut.
    gap = _pause(words, k)
    if gap >= 0.25:
        cost -= min(1.0, 0.4 + (gap - 0.25) * 1.0)

    # Lexical evidence (only for languages with a lexicon).
    if rc in lex.break_before:
        cost -= 1.0
    elif rc in lex.break_before_weak:
        cost -= 0.5
    if lc in lex.no_end and not p:
        cost += 2.5                                    # "...the | car", "...want to | go"
    elif rc in lex.particles and not p and gap < 0.25:
        cost += 0.5                                    # "move | in", "pick | up"
    if is_number_token(left, lex) and not p and (rc in lex.units or is_number_token(right, lex)
                                                 or right.startswith("%")):
        cost += 2.5                                    # "5 | minutes", "2 | 30 a.m."
    if left and left[-1] in OPENERS:
        cost += 3.0                                    # never end a cue on an opening quote
    return max(0.0, cost)


# =============================================================================================
# 2. Sentences
# =============================================================================================
def _keeps_fragment(cur: Sequence[Word], nxt: Word, gap: float, sentence_pause: float) -> bool:
    """A long silence normally ends a sentence. Exception: one or two words without sentence
    punctuation, followed by a lowercase continuation ("I [3 s] want my mom to be okay").
    Such a fragment cannot be translated on its own, so it stays in the sentence; the chunk
    planner still puts it in its own cue because of the pause. Very long silences (more than
    twice ``sentence_pause``) always split.
    """
    return (len(cur) <= 2 and gap < 2 * sentence_pause and not has_sentence_final(cur[-1].text)
            and not has_clause_punct(cur[-1].text) and starts_lower(nxt.text))


def build_sentences(words: list[Word], cfg: SegmentationConfig, language: str) -> list[Sentence]:
    """Group words into sentences (the translation unit).

    A sentence ends:
    * after sentence-final punctuation (see ``ends_sentence`` for abbreviations etc.);
    * at a silence of at least ``cfg.sentence_pause`` seconds;
    * at the ``cfg.max_sentence_words`` safety cap. The cap does not cut blindly: it picks the
      best boundary in the second half of the window (pause, comma, conjunction...), so even an
      unpunctuated monologue is cut where a listener would hear a break. For no-space scripts the
      cap is doubled because Whisper's "words" there are single characters or short pieces.

    Sentence ids are consecutive from 0. ``words`` should already be sanitised.
    """
    lex = lexicon_for(language)
    no_space = lang_no_space(language)
    cap = max(4, int(cfg.max_sentence_words or 60))
    if no_space:
        cap *= 2
    sentence_pause = cfg.sentence_pause if cfg.sentence_pause > 0 else math.inf

    groups: list[list[Word]] = []
    cur: list[Word] = []
    n = len(words)
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < n else None
        gap = (nxt.start - w.end) if nxt is not None else math.inf
        if nxt is not None and gap >= sentence_pause and _keeps_fragment(cur, nxt, gap, sentence_pause):
            pass                      # "I ... [3 s] ... want my mom to be okay": one sentence
        elif nxt is None or gap >= sentence_pause or \
                ends_sentence(w.text, nxt.text if nxt else None, gap, language):
            groups.append(cur)
            cur = []
            continue
        if len(cur) >= cap:
            # Choose the best split point in the second half of the window.
            lo = max(1, len(cur) // 2)
            best_k, best_c = len(cur), math.inf
            for k in range(lo, len(cur) + 1):
                if k == len(cur):
                    seq = cur + [nxt]
                else:
                    seq = cur
                c = boundary_cost(seq, k, lex) - 0.002 * k       # tie-break: later is better
                if c < best_c:
                    best_k, best_c = k, c
            groups.append(cur[:best_k])
            cur = cur[best_k:]
    if cur:
        groups.append(cur)

    sentences: list[Sentence] = []
    for g in groups:
        text = join_words((w.text for w in g), no_space=no_space)
        if not text:
            continue
        sentences.append(Sentence(id=len(sentences), start=g[0].start, end=g[-1].end,
                                  text=text, words=list(g)))
    return sentences


# =============================================================================================
# 3. Chunk planning (dynamic programming)
# =============================================================================================
HARD = 1000.0              # cost of violating a hard limit (only taken when nothing else fits)
CHUNK_COST = 0.3           # every extra cue costs this: short sentences stay whole
SHAPE_UNDER = 4.0          # weight of the squared deviation below the ideal fill
SHAPE_OVER = 5.0           # ... and above it: full cues hurt sync and leave no translation room
IDEAL_FILL = 0.5          # ideal fraction of the char/duration limit: about one full line,
                          # leaving headroom for translations that run longer than the source
MIN_WORDS = 3              # fewer words than this in a non-whole chunk is penalised


def effective_line_chars(cfg: SegmentationConfig, lang: str) -> int:
    """Characters per line for ``lang``.

    ``cfg.max_chars_per_line == 0`` means the per-language default from ``languages.py``.
    For scripts written without spaces (Chinese, Japanese, Thai...) a non-zero value is read as a
    *Latin-width* setting and scaled by the language's ratio to the Latin default of 42
    (42 -> 18 for Chinese), because full-width glyphs are about twice as wide and a literal
    42-character Chinese line would run off the screen.
    """
    L = languages.get(lang)
    v = int(cfg.max_chars_per_line or 0)
    if v <= 0:
        return L.line_chars
    if L.no_spaces:
        return max(6, round(v * L.line_chars / 42.0))
    return v


def effective_cps(cfg: SegmentationConfig, lang: str) -> float:
    """Reading speed (characters/second): config value, or the per-language default when 0."""
    v = float(cfg.reading_speed_cps or 0.0)
    return v if v > 0 else float(languages.get(lang).cps)


@dataclass
class _Plan:
    words: Sequence[Word]
    lex: Lexicon
    no_space: bool
    max_chars: int
    max_dur: float
    min_dur: float
    display_pad: float      # lead-in + linger: what finalize() adds around the speech
    char_prefix: list[int] = field(default_factory=list)
    space_prefix: list[int] = field(default_factory=list)

    def chars(self, i: int, j: int) -> int:
        """Display length of words[i:j] (exact: same spacing rules as join_words)."""
        return (self.char_prefix[j] - self.char_prefix[i]) + (self.space_prefix[j] - self.space_prefix[i + 1])

    def duration(self, i: int, j: int) -> float:
        return max(0.0, self.words[j - 1].end - self.words[i].start)


def visual_length(text: str) -> int:
    """On-screen character count: ignores line breaks, bidi/zero-width format characters and
    non-spacing combining marks (Thai tone marks, Arabic tashkeel), which take no width."""
    return sum(1 for ch in text if unicodedata.category(ch) not in ("Mn", "Me", "Cf", "Cc"))



def _make_plan(sentence: Sentence, cfg: SegmentationConfig, language: str) -> _Plan:
    words = sentence.words
    no_space = lang_no_space(language)
    plan = _Plan(words=words, lex=lexicon_for(language), no_space=no_space,
                 max_chars=max(1, cfg.max_lines) * effective_line_chars(cfg, language),
                 max_dur=cfg.max_cue_duration if cfg.max_cue_duration > 0 else math.inf,
                 min_dur=max(0.0, cfg.min_cue_duration),
                 display_pad=max(0.0, cfg.lead_in) + max(0.0, cfg.linger))
    cp, sp = [0], [0, 0]
    for k, w in enumerate(words):
        cp.append(cp[-1] + visual_length(w.text))
        if k >= 1:
            sp.append(sp[-1] + (1 if needs_space(words[k - 1].text, w.text, no_space) else 0))
    plan.char_prefix, plan.space_prefix = cp, sp
    return plan


def _chunk_cost(p: _Plan, i: int, j: int, n: int) -> float:
    """Cost of one chunk words[i:j]: hard limits + per-chunk cost + shape."""
    chars = p.chars(i, j)
    dur = p.duration(i, j)
    cost = CHUNK_COST
    if chars > p.max_chars:
        cost += HARD + (chars - p.max_chars)
    if dur > p.max_dur:
        cost += HARD + (dur - p.max_dur) * 10
    # Shape: how full the cue is relative to its limits. Squared deviation from the ideal grows
    # smoothly in both directions: nearly-full cues leave no room for longer translations and
    # stay on screen long, near-empty ones flash by.
    fill = max(chars / p.max_chars, dur / p.max_dur if p.max_dur < math.inf else 0.0)
    d = min(fill, 1.5) - IDEAL_FILL
    cost += (SHAPE_OVER if d > 0 else SHAPE_UNDER) * d * d
    if not (i == 0 and j == n):
        # Fragments: a lone "the" or a 0.3 s flash is hard to read, but a whole short sentence
        # ("Okay.") is fine, so only partial chunks are penalised.
        nw = j - i
        if not p.no_space and nw < MIN_WORDS:
            cost += 1.2 * (MIN_WORDS - nw)
        elif p.no_space and chars < 4:
            cost += 0.8 * (4 - chars)
        shown = dur + p.display_pad
        if p.min_dur > 0 and shown < p.min_dur:
            cost += 1.5 * (1.0 - shown / p.min_dur)
    return cost


def plan_chunks(sentence: Sentence, cfg: SegmentationConfig, language: str) -> list[Chunk]:
    """Split one sentence into chunks (one future cue each) by dynamic programming.

    ``best[j]`` is the cheapest way to cover words[0:j]. For every end ``j`` we try every start
    ``i`` (scanning backwards and stopping once the chunk exceeds the hard limits, since a longer
    chunk can only be worse), adding the chunk cost and the cost of the boundary at ``j``.
    Pauses of at least ``cfg.chunk_pause`` are mandatory boundaries: no chunk may span them.

    Complexity is O(n * k) where k is the number of words that fit in one cue, so even a
    100-word sentence is planned in well under a millisecond.
    """
    words = sentence.words
    n = len(words)
    if n == 0:
        return [Chunk(start=sentence.start, end=sentence.end, text=sentence.text,
                      word_start=0, word_end=0)]
    p = _make_plan(sentence, cfg, language)
    chunk_pause = cfg.chunk_pause if cfg.chunk_pause > 0 else math.inf

    # forced_prefix[k] = number of mandatory boundaries at positions 1..k
    forced_prefix = [0] * (n + 1)
    bcost = [0.0] * (n + 1)
    for k in range(1, n):
        forced = _pause(words, k) >= chunk_pause
        forced_prefix[k] = forced_prefix[k - 1] + (1 if forced else 0)
        bcost[k] = boundary_cost(words, k, p.lex)
    forced_prefix[n] = forced_prefix[n - 1]

    best = [math.inf] * (n + 1)
    back = [0] * (n + 1)
    best[0] = 0.0
    for j in range(1, n + 1):
        end_cost = bcost[j] if j < n else 0.0
        for i in range(j - 1, -1, -1):
            # A chunk words[i:j] may not contain a mandatory boundary strictly inside it.
            if forced_prefix[j - 1] - forced_prefix[i] > 0:
                break
            if i < j - 1 and (p.chars(i, j) > p.max_chars or p.duration(i, j) > p.max_dur):
                break                                   # longer chunks only get worse
            if best[i] == math.inf:
                continue
            c = best[i] + _chunk_cost(p, i, j, n) + end_cost
            if c < best[j] - 1e-12:
                best[j], back[j] = c, i
    # Reconstruct.
    bounds: list[tuple[int, int]] = []
    j = n
    while j > 0:
        i = back[j]
        bounds.append((i, j))
        j = i
    bounds.reverse()
    return [Chunk(start=words[i].start, end=words[j - 1].end,
                  text=join_words((w.text for w in words[i:j]), no_space=p.no_space),
                  word_start=i, word_end=j) for i, j in bounds]


def plan_all(sentences: list[Sentence], cfg: SegmentationConfig, language: str) -> None:
    """Fill ``sentence.chunks`` for every sentence (in place)."""
    for s in sentences:
        s.chunks = plan_chunks(s, cfg, language)


# =============================================================================================
# 4. Review-editor support
# =============================================================================================
def retime_edited_sentence(original_words: list[Word], new_text: str, start: float,
                           end: float) -> list[Word]:
    """Build words for a sentence the user edited, keeping the timing of unchanged words.

    The new text is tokenised (by whitespace, or by character for Chinese/Japanese/Thai text) and
    aligned to the original words with difflib on normalised forms. Matched words keep their
    exact timings (with the user's new spelling/punctuation). A replaced span takes the time span
    of the words it replaces; inserted words share the gap between their timed neighbours. All
    times are clamped to ``[start, end]`` and kept monotonic.
    """
    if end < start:
        start, end = end, start
    no_space = looks_no_space(new_text) or (bool(original_words) and
                                            looks_no_space("".join(w.text for w in original_words)))
    tokens = tokenize_display(new_text, no_space=no_space)
    if not tokens:
        return []
    orig = [Word(w.text, min(max(w.start, start), end), min(max(w.end, start), end), w.prob)
            for w in original_words]
    if not orig:
        return _distribute(tokens, start, end)

    a = [norm_token(w.text) for w in orig]
    b = [norm_token(t) for t in tokens]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    out: list[Optional[Word]] = [None] * len(tokens)
    spans: list[tuple[int, int, Optional[float], Optional[float]]] = []   # (j1, j2, t0, t1)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for di in range(i2 - i1):
                ow = orig[i1 + di]
                out[j1 + di] = Word(tokens[j1 + di], ow.start, ow.end, ow.prob)
        elif tag == "replace":
            if i2 - i1 == j2 - j1:                    # one-for-one corrections keep timings
                for di in range(i2 - i1):
                    ow = orig[i1 + di]
                    out[j1 + di] = Word(tokens[j1 + di], ow.start, ow.end, 0.5)
            else:
                spans.append((j1, j2, orig[i1].start, orig[i2 - 1].end))
        elif tag == "insert":
            spans.append((j1, j2, None, None))
    for j1, j2, t0, t1 in spans:
        if t0 is None:
            prev_end = next((out[k].end for k in range(j1 - 1, -1, -1) if out[k] is not None), start)
            next_start = next((out[k].start for k in range(j2, len(out)) if out[k] is not None), end)
            t0, t1 = prev_end, max(prev_end, next_start)
        for k, w in zip(range(j1, j2), _distribute(tokens[j1:j2], t0, t1)):
            out[k] = Word(w.text, w.start, w.end, 0.5)
    result = [w for w in out if w is not None]
    for k in range(1, len(result)):                   # monotonic
        if result[k].start < result[k - 1].end:
            result[k].start = result[k - 1].end
        if result[k].end < result[k].start:
            result[k].end = result[k].start
    return result


def _distribute(tokens: Sequence[str], t0: float, t1: float) -> list[Word]:
    """Spread tokens over [t0, t1] proportionally to their length (+1 for the gap)."""
    weights = [len(norm_token(t)) + 1 for t in tokens]
    total = float(sum(weights)) or 1.0
    out, t = [], t0
    for tok, wgt in zip(tokens, weights):
        d = (t1 - t0) * wgt / total
        out.append(Word(tok, t, t + d, 0.5))
        t += d
    if out:
        out[-1].end = t1
    return out
