"""Possible call for help in interpreted text (voice transcript, Morse text or packet text).

``scan(text, kind) -> {"flag": bool, "terms": [...], "matches": [...], "suppressed": [...]}``

* ``flag``  - true when at least one distress expression was found and not cancelled.
* ``terms`` - canonical matched terms, e.g. ``["mayday"]``, ``["pomocy"]``, ``["aprs-emergency"]``.
* ``matches`` - each hit with its language, the text as written and its position.
* ``suppressed`` - hits that were cancelled by a negation ("this is not an emergency",
  "nie potrzebuję pomocy") or a known harmless use ("first aid" style phrases, "Socorro, New
  Mexico"), so a reviewer can see what was ignored.
* ``qualifiers`` - ``["exercise"]`` when drill/exercise/test wording is present. The flag is kept:
  a person should still look.

Languages: English, Polish, Spanish, German, French, Russian, plus Italian and Portuguese basics.
International words (MAYDAY, PAN-PAN, SOS) are matched in every kind. ``kind`` changes two rules:

* ``morse``: the text is upper case by nature. ``SOS``, ``MAYDAY`` and ``HELP`` count only as
  whole tokens (``SOS`` inside ``SOSNOWIEC`` or in a callsign such as ``DL1SOS`` does not count).
* ``voice``/``packet``: ``SOS`` must be written in capitals (or ``S.O.S.``, ``S O S``) or repeated,
  because lower-case ``sos`` is an everyday Spanish word ("vos sos").

APRS emergency: for packets, pass the parsed frame to ``scan_frame(frame)``; it adds
``aprs-emergency`` when the Mic-E message code is "Emergency" or the comment/status carries the
word EMERGENCY.

This is machine detection and can be wrong. It is a pointer for a person to listen, nothing more.
CLI: ``python -m comms.distress [--kind voice|morse|packet] "TEXT"``.
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata

__all__ = ["scan", "scan_frame"]


def _fold(s: str) -> str:
    """Lower case, no diacritics, same length as the input for the usual characters."""
    s = s.replace("\u2019", "'").replace("\u02bc", "'")
    out = []
    for ch in s:
        d = unicodedata.normalize("NFD", ch)
        base = "".join(c for c in d if not unicodedata.combining(c)) or ch
        out.append(base[0].lower() if len(base) >= 1 else ch)
    return "".join(out)


# (canonical term, language, folded regex). Patterns are matched against folded text
# (lower case, accents removed: "potrzebuję" -> "potrzebuje", "à l'aide" -> "a l'aide",
# Russian "й" -> "и"). \b is Unicode-aware, so Cyrillic works.
_W = r"(?<![\w'])"      # start of word
_E = r"(?![\w])"        # end of word
# "need help with the antenna" is not a call for help; "need help with an injured man" is.
_DANGER = (r"(?:injur|wound|hurt|bleed|medic|casualt|sink|fire|unconscious|rann|krwaw|pozar|verletz|feuer|"
           r"herid|fuego|incendio|bless|incendie|ранен|пожар)")
_BENIGN_AFTER_ASK = (r"(?!\s+(?:with|on (?:my|how|this|setting)|setting|tuning|to|bei|beim|mit|con|para|z|ze|avec|pour|с|по)\b"
                     r"(?!.{0,40}" + _DANGER + r"))")

STRONG: list[tuple[str, str, str]] = [
    # international
    ("mayday", "intl", _W + r"(?:mayday|may-day|m'aidez|мэидэи|меидеи|маидаи|меиде)" + _E),
    ("mayday", "intl", _W + r"may day[\s,.!]+may day" + _E),
    ("pan-pan", "intl", _W + r"(?:pan[\s\-]?pan|pan[\s,.\-]+pan[\s,.\-]+pan)" + _E),
    ("distress", "en", _W + r"(?:distress(?:ed)?|in distress)" + _E),
    # English
    ("emergency", "en", _W + r"emergency" + _E),
    ("help", "en", r"(?:(?:^|[.!?]\s*)help\s*[,!]|" + _W + r"(?:send\s+(?:some\s+)?help|(?:need|needs|needed|get|call(?:ing)? for|cry(?:ing)? for|please|somebody|someone|anybody|anyone)\s+(?:(?:some|medical|urgent|immediate)\s+)?help" + _BENIGN_AFTER_ASK +
                    r"|help\s+(?:me|us)(?!\s+(?:with|to|out|find|understand|get|figure|set|tune|decode|check|learn|know|on)\b)"
                    r"|help[\s,]+help|help\s*!))"),
    ("sinking", "en", _W + r"(?:we are|we're|i am|i'm) sinking" + _E),
    # Polish
    ("pomocy", "pl", _W + r"pomocy" + _E),
    ("ratunku", "pl", _W + r"ratunku" + _E),
    ("na pomoc", "pl", _W + r"na pomoc" + _E),
    ("potrzebuje pomocy", "pl", _W + r"(?:potrzebuj\w*|potrzebn\w*|wzywam\w*|prosz\w* o|prosimy o|wolam\w* o)\s+(?:pilnie\s+)?pomoc\w*" + _E + _BENIGN_AFTER_ASK),
    ("niebezpieczenstwo", "pl", _W + r"jeste(?:smy|m) w niebezpieczenstwie" + _E),
    ("sytuacja awaryjna", "pl", _W + r"sytuacj\w* awaryjn\w*" + _E),
    # Spanish
    ("socorro", "es", _W + r"socorro" + _E),
    ("auxilio", "es", _W + r"auxilio" + _E),
    ("emergencia", "es", _W + r"emergencia" + _E),
    ("ayuda", "es", _W + r"(?:(?:necesito|necesitamos|pido|pedimos|solicito|solicitamos|pidiendo|envien|manden)\s+ayuda"
                    + _BENIGN_AFTER_ASK + r"|ayudame|ayudenme|ayudennos|ayuda[\s,]+ayuda|ayuda\s*!|¡\s*ayuda)"),
    # German
    ("notfall", "de", _W + r"notfall" + _E),
    ("notruf", "de", _W + r"notruf" + _E),
    ("seenot", "de", _W + r"(?:seenot|bergnot|in not)" + _E),
    ("hilfe", "de", r"(?:(?:^|[.!?]\s*)hilfe\s*[,!]|" + _W + r"(?:brauche|brauchen|benotige|benotigen|um|rufe um|ruft um)\s+hilfe" + _BENIGN_AFTER_ASK +
                    r"|hilfe[\s,]+hilfe|hilfe\s*!|helft (?:mir|uns)|helfen sie (?:mir|uns))"),
    # French
    ("au secours", "fr", _W + r"au secours" + _E),
    ("a l'aide", "fr", _W + r"a l'aide" + _E),
    ("aidez-moi", "fr", _W + r"aidez[\s\-]?(?:moi|nous)" + _E + r"(?!\s+(?:a|pour|avec)\b)"),
    ("urgence", "fr", _W + r"urgence" + _E),
    ("detresse", "fr", _W + r"detresse" + _E),
    # Russian
    ("pomogite", "ru", _W + r"помогите" + _E),
    ("spasite", "ru", _W + r"спасите" + _E),
    ("na pomoshch", "ru", _W + r"на помощь" + _E),
    ("nuzhna pomoshch", "ru", _W + r"(?:нужна|нужно|требуется)\s+помощь" + _E),
    ("bedstvie", "ru", _W + r"(?:бедстви\w*|терпим бедствие|терплю бедствие)" + _E),
    ("chrezvychainaya situatsiya", "ru", _W + r"чрезвычаин\w*\s+ситуаци\w*" + _E),
    # Italian, Portuguese (basics)
    ("aiuto", "it", _W + r"aiuto" + _E),
    ("emergenza", "it", _W + r"emergenza" + _E),
    ("emergencia", "pt", _W + r"emergencia" + _E),
    ("ajuda", "pt", _W + r"(?:preciso de ajuda|precisamos de ajuda|ajudem|socorram)" + _E),
]
_STRONG = [(t, l, re.compile(p)) for t, l, p in STRONG]

# SOS handled separately: case matters for voice/packet.
_SOS_ANY = re.compile(r"(?<![A-Za-z0-9])(?:SOS|S\.\s?O\.\s?S\.?|S O S)(?![A-Za-z0-9])")
_SOS_REPEAT = re.compile(r"(?<![a-z0-9])sos[\s,.!]+sos(?![a-z0-9])", re.I)
_SOS_CYR = re.compile(r"(?<![\w])СОС(?![\w])")
_MORSE_SOS = re.compile(r"(?<![A-Z0-9/])(?:(?:SOS){1,}(?:SO|S)?|S O S|\.\.\.---\.\.\.|\.\.\. --- \.\.\.)(?![A-Z0-9/])")
_MORSE_WORDS = re.compile(r"(?<![A-Z0-9/])(MAYDAY|HELP|CQD|SOS)(?![A-Z0-9/])")

# A negation cancels a hit only when nothing but filler words stands between them. Speech models often
# drop punctuation, so "we have no engine mayday mayday" must stay a call for help.
_NEG = re.compile(
    r"(?<![\w'])(?:not|no|never|nobody|isn't|isnt|aren't|wasn't|don't|dont|doesn't|without|nie|bez|zadnej|zadnego|nikt|"
    r"nicht|kein|keine|keinen|niemand|ohne|pas|sans|aucune|aucun|personne|sin|nunca|nadie|non|nao|senza|не|нет|без|никто)"
    r"(?:\s+(?:a|an|the|any|one|real|really|actual|actually|in|is|was|have|had|need|needs|to|jest|byla|byl|potrzebuj\w*|"
    r"potrzeb\w*|wzywa\w*|prosz\w*|ist|ein|eine|einen|echter|echte|in|une|un|de|d'|est|vraiment|es|una|ninguna|hay|tenemos|"
    r"tengo|necesit\w*|uma|e|это|нужна|нужно|требуется)){0,3}\s*$"
)

# Harmless set phrases, per term: folded text right before / right after the hit.
_HARMLESS_BEFORE = {
    "help": r"(?:thanks|thank you|tnx|tks|thx)\s+(?:for|fer)\s+(?:the\s+|ur\s+|your\s+)?$",
    "pomocy": r"(?:pierwszej|przy|do|od|udzielenia|udzielic|udzielaniu|bez|z|potrzeby)\s+$",
    "emergency": r"(?:non-|non\s|state of\s|in case of\s(?:an\s)?|(?<!are )(?<!'re )(?<!am )(?<!'m )(?<!is )in an\s)$",
    "emergencia": r"(?:caso de|salida de|estado de|numero de|servicios de)\s+$",
    "emergenza": r"(?:caso di|uscita di|numero di|stato di)\s+$",
    "urgence": r"(?:cas|numero|service|services|frequence|salle|kit|sortie|trousse|etat)\s+d'$",
    "notfall": r"(?:im|fur den|fur)\s+$",
    "chrezvychainaya situatsiya": r"(?:министерство|мчс)\s+$",
    "na pomoshch": r"(?:пришел|пришла|пришли|прийти|придти|приходит|придет)\s+$",
}
_HARMLESS_AFTER = {
    "pomocy": r"^\s+(?:z|ze|przy)\s+(?:\w+\s+)?(?:anten|radi|program|ustaw|konfig|dekod|odbior|sprzet)",
    "emergency": r"^\s*(?:net|nets|exercise|drill|kit|exit|room|brake|light|lights|lighting|power|generator|manual|plan|plans|number|frequency|communications?|operations?|preparedness|management)\b",
    "emergencia": r"^\s*(?:de la red|red)\b",
    "notfall": r"^-?\s*(?:funk|netz|ubung|plan|nummer)\b",
    "na pomoshch": r"^\s*(?:пришел|пришла|пришли|приходит|придет)\b",
    "socorro": r"^\s*,?\s*(?:new mexico|nm|county|island|isla|vla)\b",
    "a l'aide": r"^\s*(?:de|d'|du|des)\b",
}
_HB = {k: re.compile(v) for k, v in _HARMLESS_BEFORE.items()}
_HA = {k: re.compile(v) for k, v in _HARMLESS_AFTER.items() if v}
_QUALIFIER = re.compile(r"\b(?:exercise|drill|this is a test|test(?:ing)? only|cwiczeni\w*|ubung|ejercicio|simulacro|exercice|учени\w*)\b")


def _context_ok(folded: str, start: int, end: int, term: str) -> tuple[bool, str]:
    before = folded[max(0, start - 40):start]
    after = folded[end:end + 30]
    if term in _HB and _HB[term].search(before):
        return False, "harmless phrase"
    if term in _HA and _HA[term].match(after):
        return False, "harmless phrase"
    tail = re.split(r"[.!?;:,\n]", before)[-1]
    if _NEG.search(tail):
        return False, "negated"
    return True, ""


def scan(text: str, kind: str = "voice") -> dict:
    """Look for a possible call for help. kind is voice, morse or packet."""
    res = {"flag": False, "terms": [], "matches": [], "suppressed": [], "qualifiers": []}
    if not text or not text.strip():
        return res
    kind = (kind or "voice").lower()
    folded = _fold(text)
    if len(folded) != len(text):  # extremely rare (characters that fold to several); keep positions sane
        folded = text.lower()
    hits: list[tuple[str, str, int, int]] = []

    if kind == "morse":
        up = text.upper()
        for m in _MORSE_SOS.finditer(up):
            hits.append(("sos", "intl", m.start(), m.end()))
        for m in _MORSE_WORDS.finditer(up):
            w = m.group(1).lower()
            if w == "sos":
                continue
            hits.append((w if w != "cqd" else "cqd", "intl", m.start(), m.end()))
        # Morse is mostly English abbreviations; still check the international/other words.
        for term, lang, rx in _STRONG:
            for m in rx.finditer(folded):
                hits.append((term, lang, m.start(), m.end()))
    else:
        for rx in (_SOS_ANY, _SOS_CYR):
            for m in rx.finditer(text):
                hits.append(("sos", "intl", m.start(), m.end()))
        for m in _SOS_REPEAT.finditer(text):
            hits.append(("sos", "intl", m.start(), m.end()))
        for term, lang, rx in _STRONG:
            for m in rx.finditer(folded):
                hits.append((term, lang, m.start(), m.end()))

    # Remove hits contained in another hit of the same term.
    hits.sort(key=lambda h: (h[2], -(h[3] - h[2])))
    kept: list[tuple[str, str, int, int]] = []
    for h in hits:
        if any(k[2] <= h[2] and h[3] <= k[3] and (k[0] == h[0] or k[0] == "sos" == h[0]) for k in kept):
            continue
        kept.append(h)

    for term, lang, s, e in kept:
        ok, why = _context_ok(folded, s, e, term)
        rec = {"term": term, "lang": lang, "text": text[s:e], "start": s, "end": e}
        if ok:
            res["matches"].append(rec)
            if term not in res["terms"]:
                res["terms"].append(term)
        else:
            rec["reason"] = why
            res["suppressed"].append(rec)
    res["flag"] = bool(res["terms"])
    if _QUALIFIER.search(folded):
        res["qualifiers"].append("exercise")
    return res


def scan_frame(frame: dict) -> dict:
    """scan() for a frame from comms.packets, plus the APRS emergency status."""
    res = scan(frame.get("text") or "", "packet")
    aprs = frame.get("aprs") or {}
    if aprs.get("emergency") or frame.get("emergency"):
        if "aprs-emergency" not in res["terms"]:
            res["terms"].insert(0, "aprs-emergency")
            res["matches"].insert(0, {"term": "aprs-emergency", "lang": "aprs",
                                      "text": aprs.get("mic_e_message") or "EMERGENCY",
                                      "start": None, "end": None})
        res["flag"] = True
    return res


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    kind = "voice"
    if len(argv) >= 2 and argv[0] == "--kind":
        kind, argv = argv[1], argv[2:]
    text = " ".join(argv) if argv else sys.stdin.read()
    json.dump(scan(text, kind), sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
