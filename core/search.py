"""Keyword search: words in any form (6.0).

The index (store's FTS5 table `search`) holds the text as it was said. The query does the work: each word is cut to its
stem and matched as a prefix, so "заявками" finds "заявка" and "заявки", "meetings" finds "meeting". A light suffix
stripper, not a dictionary: it never touches short words, so "дом" does not turn into "до". Shared by the app and by the
MCP server (core/mcp_server.py), which reads the same database from another process. Stdlib only.
"""
import re

SNIPPET_OPEN, SNIPPET_CLOSE = "\x02", "\x03"     # around the matched words in search snippets
MAX_TERMS = 12
MIN_STEM = 4
_WORD = re.compile(r"\w+")
_CYRILLIC = re.compile(r"^[а-яё]+$")
# Longest first: what Russian nouns, adjectives and verbs end in. English: plural, -ing, -ed.
_RU = sorted(("иями ями ами иях ях ах ием ем ом ов ев ей ию ью ия ья ии ый ий ой ая яя ое ее ые ие ого его ому ему ым им "
              "ыми ими ую юю ых их ешь ишь ет ит ут ют ат ят ете ите ла ло ли ал ил ыл ать ять ить еть уть ться тся а я о е "
              "и ы у ю ь й").split(), key=len, reverse=True)
_EN = ("ings", "ing", "ies", "es", "ed", "s", "y")


def stem(word):
    """The part of the word its forms share. Words that would get shorter than MIN_STEM letters stay whole."""
    w = word.casefold().replace("ё", "е")
    endings = _RU if _CYRILLIC.match(w) else _EN if w.isascii() and w.isalpha() else ()
    for end in endings:
        if w.endswith(end) and len(w) - len(end) >= MIN_STEM:
            return w[:-len(end)]
    return w


_CONS = "бвгджзклмнпрстфхцчшщ"
_NO_VOWEL, _VOWEL = re.compile(rf"^(.+[{_CONS}])к$"), re.compile(rf"^(.+[{_CONS}])[ое]к$")


def forms(word):
    """The stem, and its twin with the vowel that comes and goes before "к": заявка / заявок, ошибка / ошибок."""
    s = stem(word)
    if m := _NO_VOWEL.match(s):
        return (s, m.group(1) + "ок", m.group(1) + "ек")
    if (m := _VOWEL.match(s)) and len(m.group(1)) >= MIN_STEM - 1:
        return (s, m.group(1) + "к")
    return (s,)


def stems(query):
    """One tuple of alternative beginnings per word."""
    return [forms(w) for w in _WORD.findall(query or "")][:MAX_TERMS]


def _with_yo(form):
    """The index keeps ё and е apart; the query asks for both: отчет → отчет, отчёт. A word has one ё at most."""
    return [form] + [form[:i] + "ё" + form[i + 1:] for i, ch in enumerate(form) if ch == "е"]


def fts_query(query, any_term=False):
    """The FTS5 expression for what was typed: every word (or any of them), by stem, as a prefix; None for no words."""
    terms = stems(query)
    return "text : (" + (" OR " if any_term else " AND ").join(
        "(" + " OR ".join(f'"{v}"*' for f in t for v in _with_yo(f)) + ")" for t in terms) + ")" if terms else None


def contains(text, terms):
    """True when each of `terms` (from stems) starts some word of the text."""
    words = [w.casefold().replace("ё", "е") for w in _WORD.findall(text or "")]
    return all(any(w.startswith(t) for w in words) for t in terms)      # startswith takes the tuple
