"""Callsign-shaped tokens in free text, Morse text, packet text and speech transcripts. No lookups.

Format (ITU Radio Regulations, amateur service): a prefix of one or two characters, then one
digit, then a suffix of up to four characters whose last one is a letter. Rules used here to keep
false positives low:

* a one-character prefix must be a letter of a full ITU block (B F G I K M N R W);
* a two-character prefix is two letters, letter + digit, or digit (2-9) + letter;
* prefixes starting with Q (Q codes) and digits 0/1 are not allocated and are rejected;
* an optional portable part is accepted and dropped: ``DL/SP5XYZ``, ``SP5XYZ/P``, ``/M``, ``/MM``,
  ``/AM``, ``/QRP``, ``/3``; an APRS SSID ``-0`` .. ``-15`` is dropped too (``with_ssid=True``
  keeps it).

Speech transcripts: ``"sierra papa five x-ray yankee zulu"``, ``"S P 5 X Y Z"`` and mixtures
are read through the NATO/ICAO spelling alphabet, spoken digits (English, plus ``niner``, and
Polish) and single letters/digits. A spelled run counts only when all of it (after trimming words at
either end) splits into valid callsigns.

``extract(text) -> [str]`` returns unique upper-case callsigns in order of first appearance.
CLI: ``python -m comms.callsigns "TEXT"`` prints ``{"callsigns":[...]}``.
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from functools import lru_cache

__all__ = ["extract", "extract_detailed", "is_callsign", "spelled_to_text"]

_PREFIX = r"(?:[BFGIKMNRW]|[A-PR-Z][A-Z]|[A-PR-Z][0-9]|[2-9][A-Z])"
_CORE = _PREFIX + r"[0-9][A-Z0-9]{0,3}[A-Z]"
_CORE_RE = re.compile(rf"^{_CORE}$")

# Written callsigns: optional "XX/" country prefix, core, optional "/P" etc., optional APRS SSID.
_WRITTEN_RE = re.compile(
    rf"(?<![A-Za-z0-9/\-])"
    rf"(?:(?P<pre>[A-Z0-9]{{1,4}})/)?"
    rf"(?P<core>{_CORE}|{_PREFIX}[0-9]-[A-Z]{{1,4}})"  # speech models also write SP5-XYZ
    rf"(?:/(?P<post>P|M|MM|AM|QRP|A|[0-9]))?"
    rf"(?:-(?P<ssid>1[0-5]|[0-9]))?"
    rf"(?![A-Za-z0-9=])",  # "f1cd=0" is a telemetry key, not a callsign
    re.IGNORECASE,
)

# Tokens that fit the pattern but are common non-callsign words.
_STOP = {"B2B", "B2C", "B2G", "P2P", "G2G", "F2F", "M2M", "W3C"}
# Audio/video format names (MP3S, MP4-CD) also fit the pattern.
_STOP_START = ("MP3", "MP4")
# Maidenhead locators (JO92KF) have the same shape as some callsigns; they are not callsigns.
_LOCATOR_RE = re.compile(r"^[A-R]{2}[0-9]{2}[A-X]{2}$")

_NATO = {
    "alfa": "A", "alpha": "A", "bravo": "B", "charlie": "C", "delta": "D", "echo": "E",
    "foxtrot": "F", "fox": "F", "golf": "G", "hotel": "H", "india": "I", "juliet": "J", "juliett": "J",
    "kilo": "K", "lima": "L", "mike": "M", "november": "N", "oscar": "O", "papa": "P",
    "quebec": "Q", "romeo": "R", "sierra": "S", "tango": "T", "uniform": "U", "victor": "V",
    "whiskey": "W", "whisky": "W", "xray": "X", "yankee": "Y", "zulu": "Z",
}
_DIGITS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
    "seven": "7", "eight": "8", "nine": "9", "niner": "9", "fife": "5", "tree": "3",
    # Polish
    "jeden": "1", "dwa": "2", "trzy": "3", "cztery": "4", "piec": "5", "szesc": "6",
    "siedem": "7", "osiem": "8", "dziewiec": "9",
}


# Prefix written, suffix spelled: "KE4 alpha lima bravo".
_FRAGMENT_RE = re.compile(r"^(?:[a-z]{1,2}[0-9]|[0-9][a-z][0-9])$")


def is_callsign(token: str) -> bool:
    """True for a bare callsign core such as SP5XYZ (no /P, no SSID)."""
    t = token.upper()
    return bool(_CORE_RE.match(t)) and t not in _STOP and not t.startswith(_STOP_START) \
        and not _LOCATOR_RE.match(t)


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFD", s)
    return "".join(ch for ch in s if not unicodedata.combining(ch)).lower()


def _written(text: str) -> list[dict]:
    out = []
    for m in _WRITTEN_RE.finditer(text):
        core = m.group("core")
        raw = m.group(0)
        # In lower-case running text require the whole token to be one case, so that words like
        # "Mp3x" or "iPh0ne" style mixtures are not read as callsigns.
        if not (raw.isupper() or raw.islower()):
            continue
        if "-" in core and not raw.isupper():
            continue
        cu = core.upper().replace("-", "")
        if not is_callsign(cu):
            continue
        pre = m.group("pre")
        if pre and not re.fullmatch(r"[A-Z0-9]{1,4}", pre.upper()):
            continue
        out.append({"call": cu, "ssid": m.group("ssid"), "raw": raw, "start": m.start(),
                    "end": m.end(), "spelled": False})
    return out


def _tokens(text: str) -> list[tuple[str, int, int]]:
    folded = _fold(text)
    folded = re.sub(r"\bx[\s\-]+ray\b", lambda m: "xray" + " " * (len(m.group(0)) - 4), folded)
    return [(m.group(0), m.start(), m.end()) for m in re.finditer(r"[a-z0-9]+", folded)]


def _char_of(tok: str) -> str | None:
    if tok in _NATO:
        return _NATO[tok]
    if tok in _DIGITS:
        return _DIGITS[tok]
    if len(tok) == 1 or _FRAGMENT_RE.match(tok):
        return tok.upper()
    return None


def _cost(calls: tuple[str, ...]) -> int:
    return sum(1 + 2 * bool(re.search(r"[0-9][A-Z]+[0-9]+[A-Z]+$", c[1:])) for c in calls)


@lru_cache(maxsize=4096)
def _segment(s: str) -> tuple[str, ...] | None:
    """Split s completely into callsign cores, None if impossible.

    Fewest pieces win, but a digit inside a suffix costs two: "W9TK5B" is W9T + K5B, not one call.
    """
    if not s:
        return ()
    best = None
    for n in range(min(len(s), 9), 2, -1):
        head = s[:n]
        if is_callsign(head):
            rest = _segment(s[n:])
            if rest is not None and (best is None or _cost((head, *rest)) < _cost(best)):
                best = (head, *rest)
    return best


_MAX_RUN = 24    # spelled characters read as one run; keeps the search fast on a looping speech model


def _spelled(text: str) -> list[dict]:
    toks = _tokens(text)
    out = []
    i = 0
    while i < len(toks):
        if _char_of(toks[i][0]) is None:
            i += 1
            continue
        j = i
        while j < len(toks) and _char_of(toks[j][0]) is not None:
            j += 1
        run = toks[i:j]
        chars = [_char_of(t[0]) for t in run]
        k = 0
        while k < len(run):
            found = None
            for end in range(min(len(run), k + _MAX_RUN), k, -1):
                seg = _segment("".join(chars[k:end]))
                if seg:
                    found = (end, seg)
                    break
            if not found:
                k += 1
                continue
            end, seg = found
            # A run must contain at least one spoken (NATO or digit word) token, otherwise ordinary
            # written callsigns are counted twice and short words like "a" add noise.
            spoken = any(t[0] in _NATO or t[0] in _DIGITS for t in run[k:end])
            if spoken or end - k >= 4:
                for call in seg:
                    out.append({"call": call, "ssid": None, "raw": text[run[k][1]:run[end - 1][2]],
                                "start": run[k][1], "end": run[end - 1][2], "spelled": True})
            k = end
        i = j
    return out


# "UT1WWW.SPACE.T.U-TOKYO.AC.JP" is a web address sent by a beacon, not the station UT1WWW.
_WEB_RE = re.compile(r"\S+\.\S+\.\S+")


def extract_detailed(text: str, spelled: bool = True) -> list[dict]:
    """Every callsign occurrence with position and whether it was spelled out."""
    if not text:
        return []
    text = _WEB_RE.sub(lambda m: " " * len(m.group(0)), text)
    found = _written(text)
    if spelled:
        taken = [(f["start"], f["end"]) for f in found]
        for f in _spelled(text):
            if not any(a < f["end"] and f["start"] < b for a, b in taken):
                found.append(f)
    found.sort(key=lambda f: f["start"])
    return found


def extract(text: str, spelled: bool = True, with_ssid: bool = False) -> list[str]:
    """Unique callsigns in order of appearance, upper case."""
    seen, out = set(), []
    for f in extract_detailed(text, spelled):
        c = f["call"] + (f"-{f['ssid']}" if with_ssid and f["ssid"] and f["ssid"] != "0" else "")
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


def spelled_to_text(text: str) -> str:
    """Debug helper: the characters a transcript spells, runs separated by spaces."""
    runs, cur = [], []
    for tok, _, _ in _tokens(text):
        c = _char_of(tok)
        if c is None:
            if cur:
                runs.append("".join(cur))
                cur = []
        else:
            cur.append(c)
    if cur:
        runs.append("".join(cur))
    return " ".join(runs)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    text = " ".join(argv) if argv else sys.stdin.read()
    json.dump({"callsigns": extract(text)}, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
