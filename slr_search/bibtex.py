"""Minimal BibTeX parser + LaTeX cleanup for the machine-generated
ACL Anthology export (anthology+abstracts.bib). Not a general BibTeX parser.
"""

import re

# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def parse_entries(text: str) -> list:
    """Parse BibTeX source into (entry_type, cite_key, fields) tuples."""
    entries = []
    i, n = 0, len(text)
    while True:
        at = text.find("@", i)
        if at == -1:
            break
        j = at + 1
        while j < n and text[j].isalpha():
            j += 1
        entry_type = text[at + 1:j].lower()
        while j < n and text[j] in " \t\r\n":
            j += 1
        if j >= n or text[j] != "{":
            i = at + 1
            continue
        j += 1
        comma = text.find(",", j)
        close = text.find("}", j)
        if comma == -1:
            break
        if 0 <= close < comma:  # entry without fields
            i = close + 1
            continue
        cite_key = text[j:comma].strip()
        i = comma + 1

        fields = {}
        while i < n:
            while i < n and text[i] in " \t\r\n,":
                i += 1
            if i >= n or text[i] == "}":
                i += 1
                break
            m = i
            while i < n and (text[i].isalnum() or text[i] in "_-"):
                i += 1
            name = text[m:i].lower()
            while i < n and text[i] in " \t\r\n":
                i += 1
            if i >= n or text[i] != "=" or not name:
                i = _skip_to_next_entry(text, i)
                break
            i += 1
            value, i = _read_value(text, i)
            fields[name] = value
        entries.append((entry_type, cite_key, fields))
    return entries


def _read_value(text: str, i: int):
    """Read one field value: "..." (brace-aware), {...}, or a bare token.
    Handles `#` concatenation."""
    n = len(text)
    parts = []
    while True:
        while i < n and text[i] in " \t\r\n":
            i += 1
        if i >= n:
            break
        c = text[i]
        if c == '"':
            i += 1
            depth = 0
            start = i
            while i < n:
                ch = text[i]
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                elif ch == '"' and depth == 0:
                    break
                i += 1
            parts.append(text[start:i])
            i += 1  # closing quote
        elif c == "{":
            depth = 1
            i += 1
            start = i
            while i < n and depth:
                ch = text[i]
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                i += 1
            parts.append(text[start:i - 1])
        else:
            start = i
            while i < n and text[i] not in ",}#\n\t\r ":
                i += 1
            parts.append(text[start:i])
        j = i
        while j < n and text[j] in " \t\r\n":
            j += 1
        if j < n and text[j] == "#":  # concatenation
            i = j + 1
            continue
        break
    return "".join(parts), i


def _skip_to_next_entry(text: str, i: int) -> int:
    nxt = text.find("\n@", i)
    return len(text) if nxt == -1 else nxt + 1


# ---------------------------------------------------------------------------
# LaTeX -> plain text
# ---------------------------------------------------------------------------

_ACCENTS = {
    "'": {"a": "á", "e": "é", "i": "í", "o": "ó", "u": "ú", "y": "ý", "c": "ć",
          "n": "ń", "s": "ś", "z": "ź", "A": "Á", "E": "É", "I": "Í", "O": "Ó",
          "U": "Ú", "C": "Ć", "S": "Ś", "Z": "Ź"},
    '"': {"a": "ä", "e": "ë", "i": "ï", "o": "ö", "u": "ü", "y": "ÿ",
          "A": "Ä", "E": "Ë", "O": "Ö", "U": "Ü"},
    "`": {"a": "à", "e": "è", "i": "ì", "o": "ò", "u": "ù",
          "A": "À", "E": "È", "O": "Ò", "U": "Ù"},
    "^": {"a": "â", "e": "ê", "i": "î", "o": "ô", "u": "û",
          "A": "Â", "E": "Ê", "O": "Ô", "U": "Û"},
    "~": {"a": "ã", "n": "ñ", "o": "õ", "A": "Ã", "N": "Ñ", "O": "Õ"},
    "c": {"c": "ç", "C": "Ç", "s": "ş", "S": "Ş", "t": "ţ", "e": "ȩ"},
    "v": {"c": "č", "s": "š", "z": "ž", "r": "ř", "e": "ě", "n": "ň", "d": "ď",
          "C": "Č", "S": "Š", "Z": "Ž", "R": "Ř", "E": "Ě"},
    "u": {"a": "ă", "g": "ğ", "A": "Ă", "G": "Ğ"},
    "k": {"a": "ą", "e": "ę", "A": "Ą", "E": "Ę"},
    "H": {"o": "ő", "u": "ű", "O": "Ő", "U": "Ű"},
    "r": {"a": "å", "u": "ů", "A": "Å", "U": "Ů"},
    "=": {}, ".": {}, "b": {}, "d": {},
}

_SPECIAL_LETTERS = {
    r"\ss": "ß", r"\o": "ø", r"\O": "Ø", r"\aa": "å", r"\AA": "Å",
    r"\ae": "æ", r"\AE": "Æ", r"\oe": "œ", r"\OE": "Œ", r"\l": "ł",
    r"\L": "Ł", r"\i": "ı", r"\dj": "đ", r"\DJ": "Đ", r"\th": "þ",
    r"\TH": "Þ", r"\dh": "ð", r"\DH": "Ð",
}


def _accent_sub(match: re.Match) -> str:
    macro, letter = match.group(1), match.group(2)
    return _ACCENTS.get(macro, {}).get(letter, letter)


def latex_to_text(value: str) -> str:
    """Best-effort conversion of ACL-Anthology BibTeX values to plain text."""
    if not value:
        return ""
    s = value
    for escaped, plain in ((r"\&", "&"), (r"\%", "%"), (r"\_", "_"),
                           (r"\$", "$"), (r"\#", "#"), (r"\{", "("),
                           (r"\}", ")")):
        s = s.replace(escaped, plain)
    s = s.replace("``", "“").replace("''", "”")
    s = s.replace("---", "—").replace("--", "–")
    # accented dotless i (\'\i etc.) before the plain \i replacement below
    for accent, letter in (("'", "í"), ("`", "ì"), ("^", "î"), ('"', "ï")):
        s = s.replace("\\" + accent + r"\i", letter)
    for macro, letter in _SPECIAL_LETTERS.items():
        s = re.sub(re.escape(macro) + r"(?![a-zA-Z])\s*", letter, s)
    s = re.sub(r"\\(['\"`^~=.uvHckbdr])\s*\{(\w)\}", _accent_sub, s)
    s = re.sub(r"\\(['\"`^~])(\w)", _accent_sub, s)
    s = re.sub(r"\\([uvHckbdr])\s+(\w)", _accent_sub, s)
    s = re.sub(r"\\[a-zA-Z]+\s*", "", s)   # drop remaining commands, keep args
    s = s.replace("{", "").replace("}", "")
    s = s.replace("~", " ").replace("$", "")
    return re.sub(r"\s+", " ", s).strip()


def format_authors(field: str) -> str:
    """BibTeX author list ("Last, First and Last, First") -> "First Last; ..."."""
    if not field:
        return ""
    names = []
    for raw in re.split(r"\s+and\s+", field.replace("\n", " ")):
        raw = latex_to_text(raw).strip()
        if not raw:
            continue
        if "," in raw:
            last, _, first = raw.partition(",")
            raw = f"{first.strip()} {last.strip()}".strip()
        names.append(raw)
    return "; ".join(names)
