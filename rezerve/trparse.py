"""Turkish / English natural-language reservation parsing.

Extracts date, time and party size from free-form chat text like
"yarın akşam 8'e 4 kişilik masa", "cuma 20:00 iki kişi", "table for 2 tomorrow 8pm".

This module is pure standard library and has no external dependencies. It powers
the LLM-free `mock` engine, but it is also useful on its own as a lightweight
slot-filling layer in front of any reservation flow.
"""
import datetime as dt
import re

WEEKDAYS = ["pazartesi", "salı", "çarşamba", "perşembe", "cuma", "cumartesi", "pazar"]
MONTHS = ["ocak", "şubat", "mart", "nisan", "mayıs", "haziran",
          "temmuz", "ağustos", "eylül", "ekim", "kasım", "aralık"]
NUM_WORDS = {"bir": 1, "iki": 2, "üç": 3, "dört": 4, "beş": 5,
             "altı": 6, "yedi": 7, "sekiz": 8, "dokuz": 9, "on": 10}

# --- English support (tourism segment, key-free mock) ---
EN_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
EN_MONTHS = ["january", "february", "march", "april", "may", "june",
             "july", "august", "september", "october", "november", "december"]
EN_NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}

YES_WORDS = ("evet", "onayla", "tamam", "olur", "uygun", "tamamdır", "okey", "ok", "kabul",
             "yes", "yeah", "yep", "sure", "confirm", "correct", "perfect")
NO_WORDS = ("hayır", "hayir", "olmaz", "istemiyorum", "vazgeç", "yok",
            "no", "nope", "nah")

# Language detection hints — if no Turkish-specific letters, score English words.
_EN_HINTS = ("tomorrow", "today", "tonight", "table", "people", "person", "guest",
             "reservation", "reserve", "book", "hello", "thanks", "thank",
             "pm", "am", " for ", " at ", "next ", "party of", "evening", "night",
             "cancel", "change", "reschedule",
             *EN_WEEKDAYS, *EN_MONTHS)
_TR_HINTS = ("merhaba", "kişi", "yarın", "bugün", "akşam", "masa", "rezervasyon",
             "saat", "gün", "randevu", "iyi", "lütfen", "teşekkür", *WEEKDAYS, *MONTHS)


def detect_lang(text: str) -> str:
    """Rough language detection: 'en' | 'tr'. Ambiguous defaults to Turkish."""
    t = " " + text.lower() + " "
    if re.search(r"[ğşıçöü]", t):
        return "tr"
    en = sum(1 for w in _EN_HINTS if w in t)
    tr = sum(1 for w in _TR_HINTS if w in t)
    return "en" if en > tr else "tr"


def _lower(s: str) -> str:
    return s.replace("İ", "i").replace("I", "ı").lower()


def _valid_party(n: int) -> int | None:
    """Party size must be in 1..99 (negative/zero/absurd rejected)."""
    return n if 1 <= n <= 99 else None


def parse_party(text: str) -> int | None:
    t = _lower(text)
    # avoid mis-reading "1.5 kişi" / "1,5 kişi" (decimal) and "-3 kişi" (negative)
    m = re.search(r"(?<![\d.,\-])(\d+)\s*kişi", t)
    if m:
        return _valid_party(int(m.group(1)))
    for word, n in NUM_WORDS.items():
        if re.search(rf"\b{word}\s*kişi", t):
            return n
    # English: "for 2", "table for 2", "party of 4", "2 people/persons/guests/pax"
    m = re.search(r"(\d+)\s*(?:people|persons?|pax|guests?|adults?)", t)
    if m:
        return _valid_party(int(m.group(1)))
    m = re.search(r"(?:for|party of|table for)\s+(\d+)", t)
    if m:
        return _valid_party(int(m.group(1)))
    for word, n in EN_NUM_WORDS.items():
        if re.search(rf"\b{word}\s+(?:people|persons?|guests?)", t):
            return n
    m = re.fullmatch(r"\s*(\d{1,2})\s*", t)  # answer to "how many?": bare "4"
    if m:
        return _valid_party(int(m.group(1)))
    return None


def parse_date(text: str, today: dt.date | None = None) -> dt.date | None:
    t = _lower(text)
    today = today or dt.date.today()
    # "bugün" + "bu akşam/gece/öğlen/sabah" → today
    if "bugün" in t or re.search(r"\bbu (akşam|gece|öğle|öğlen|sabah)", t):
        return today
    if "yarından sonra" in t or "öbür gün" in t or "day after tomorrow" in t:
        return today + dt.timedelta(days=2)
    if "yarın" in t or "tomorrow" in t:
        return today + dt.timedelta(days=1)
    if "today" in t or "tonight" in t:
        return today
    # English month: "july 12", "12 july", "12th of july"
    m = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?(" + "|".join(EN_MONTHS) + r")", t)
    if not m:
        me = re.search(r"(" + "|".join(EN_MONTHS) + r")\s+(\d{1,2})", t)
        if me:
            month, day = EN_MONTHS.index(me.group(1)) + 1, int(me.group(2))
            year = today.year if (month, day) >= (today.month, today.day) else today.year + 1
            try:
                return dt.date(year, month, day)
            except ValueError:
                return None
    if m:
        day, month = int(m.group(1)), EN_MONTHS.index(m.group(2)) + 1
        year = today.year if (month, day) >= (today.month, today.day) else today.year + 1
        try:
            return dt.date(year, month, day)
        except ValueError:
            return None
    m = re.search(r"(\d{1,2})\s*(" + "|".join(MONTHS) + r")", t)
    if m:
        day, month = int(m.group(1)), MONTHS.index(m.group(2)) + 1
        year = today.year if (month, day) >= (today.month, today.day) else today.year + 1
        try:
            return dt.date(year, month, day)
        except ValueError:
            return None
    m = re.search(r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\b(?!\d*[:.]\d)", t)
    if m and int(m.group(2)) <= 12:
        day, month = int(m.group(1)), int(m.group(2))
        year = int(m.group(3)) if m.group(3) else today.year
        if year < 100:
            year += 2000
        try:
            d = dt.date(year, month, day)
            return d if d >= today or m.group(3) else d.replace(year=year + 1)
        except ValueError:
            return None
    for i, wd in enumerate(WEEKDAYS):
        if re.search(rf"\b{wd}", t):
            # if today is that weekday, assume they mean today
            delta = (i - today.weekday()) % 7
            return today + dt.timedelta(days=delta)
    for i, wd in enumerate(EN_WEEKDAYS):
        if re.search(rf"\b{wd}\b", t):
            delta = (i - today.weekday()) % 7
            return today + dt.timedelta(days=delta)
    return None


def parse_time(text: str) -> dt.time | None:
    t = _lower(text)
    evening = any(w in t for w in ("akşam", "gece", "evening", "tonight", "night"))
    noonish = "öğle" in t or "noon" in t
    # "yedi buçuk" / "7 buçuk" / "akşam 7 buçukta" → :30
    if "buçuk" in t:
        h = None
        hm = re.search(r"(\d{1,2})\s*buçu", t)
        if hm:
            h = int(hm.group(1))
        else:
            for word, n in NUM_WORDS.items():
                if re.search(rf"\b{word}\s+buçu", t):
                    h = n
                    break
        if h is not None and h <= 23:
            if evening and h < 12:
                h += 12
            elif h < 9:
                h += 12
            return dt.time(h, 30)
    # English am/pm: "8pm", "8 pm", "8:30pm", "11am"
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", t)
    if m:
        h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
        if ap == "pm" and h < 12:
            h += 12
        if ap == "am" and h == 12:
            h = 0
        if h <= 23 and mi <= 59:
            return dt.time(h, mi)
    # English "at 8" / "at 8 o'clock" (bare hour, assume evening from context)
    m = re.search(r"\bat\s+(\d{1,2})\b", t)
    if m:
        h = int(m.group(1))
        if h <= 23:
            if evening and h < 12:
                h += 12
            elif h < 9:
                h += 12
            return dt.time(h, 0)
    # ":" separator = explicit time. "." separator that looks like day.month → leave to parse_date.
    for sep_m in re.finditer(r"\b(\d{1,2})([:.])(\d{2})(?!\.?\d)", t):
        h, sep, mi = int(sep_m.group(1)), sep_m.group(2), int(sep_m.group(3))
        if sep == "." and 1 <= mi <= 12 and 1 <= h <= 31:
            continue  # could be day.month → leave to parse_date
        if h <= 23 and mi <= 59:
            if evening and h < 12:
                h += 12
            return dt.time(h, mi)
    # "saat 20" / "saat 14" — take the number AFTER the "saat" keyword.
    m = re.search(r"saat\s+(\d{1,2})(?![:.]\d)", t)
    if m:
        h = int(m.group(1))
        if h <= 23:
            if evening and h < 12:
                h += 12
            elif noonish and h in (12, 1):
                h = 12 if h == 12 else 13
            elif h < 9:
                h += 12
            return dt.time(h, 0)
    # "20'de", "akşam 8", "8'e", "21 olsun" (change flow)
    m = re.search(r"(\d{1,2})\s*(?:'?[dt][ea]|'?[ey]e?\b|\b)", t)
    if m:
        orig = int(m.group(1))
        if orig > 23:
            return None
        # a bare number can be both party and time — if "kişi" follows, it's not a time
        if re.search(rf"{orig}\s*kişi", t):
            return None
        verb_ctx = bool(re.search(rf"{orig}\s+(?:olsun|yapal|yapsak|olur|olabil)", t)) and orig >= 9
        h = orig
        if evening and h < 12:
            h += 12
        elif noonish and h in (12, 1):
            h = 12 if h == 12 else 13
        elif h < 9:  # bare 1-8 in a reservation context: assume evening
            h += 12
        if evening or noonish or verb_ctx or re.search(r"\d\s*'?[dt][ea]|\d\s*'?[ey]e\b", t):
            return dt.time(h, 0)
    if noonish:  # "öğlen" alone (no number) → 12:00
        return dt.time(12, 0)
    return None


# Turkish negation suffix: "onaylamıyorum", "istemiyorum", "olmaz"... — guard so a
# YES root ("onayla") with a negation suffix is not mistaken for a confirmation.
_NEG = re.compile(r"m[ıiuü]yor|maz\b|mez\b|mad[ıi]|medi\b|istemem|olmaz|vazgeç|don'?t|do not")


def _tokens(text: str) -> set[str]:
    """Word tokens (punctuation stripped) — 'evet,' → 'evet', 'not' ≠ 'no'."""
    return set(re.findall(r"[a-zçğıöşü']+", _lower(text)))


def is_no(text: str) -> bool:
    if _tokens(text) & set(NO_WORDS):
        return True
    return bool(_NEG.search(_lower(text)))


def is_yes(text: str) -> bool:
    if is_no(text):  # any negation → never a confirmation ("onaylamıyorum", "evet ama olmaz")
        return False
    if _tokens(text) & set(YES_WORDS):
        return True
    # "onaylıyorum / onayladım / onaylarım" — YES_WORDS' "onayla" misses the suffix
    return bool(re.search(r"\bonayl[ıia]\w*", _lower(text)))


def wants_cancel(text: str) -> bool:
    t = _lower(text)
    return "iptal" in t or "vazgeç" in t or "cancel" in t


def wants_change(text: str) -> bool:
    t = _lower(text)
    return any(w in t for w in ("değiş", "ertele", "kaydır", "öne al", "geri al", "saatini",
                                "erteleyelim", "aslında", "yapalım", "yapsak", "geç kal",
                                "reschedule", "postpone", "move it", "change"))


def fmt_dt(x: dt.datetime) -> str:
    """'3 Temmuz Cuma 20:00' — user-facing Turkish date."""
    return f"{x.day} {MONTHS[x.month - 1].capitalize()} {WEEKDAYS[x.weekday()].capitalize()} {x:%H:%M}"


def fmt_dt_en(x: dt.datetime) -> str:
    """'Fri 3 July 20:00' — user-facing English date."""
    return f"{EN_WEEKDAYS[x.weekday()].capitalize()} {x.day} {EN_MONTHS[x.month - 1].capitalize()} {x:%H:%M}"
