"""Rule-based deadline normalisation (SRS UC-05 step 2, REQ-20).

Relative phrases ("next Friday", "end of the month", "in two weeks") become
calendar dates counted from the meeting date. A phrase that sounds like a
deadline but cannot be converted ("soon", "after the release") is returned as
unclear so the decision is flagged "Deadline not clear" instead of guessed.
"""
import calendar
import re
from datetime import date, timedelta

WEEKDAYS = {name: index for index, name in enumerate(
    ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"))}
WEEKDAYS.update({name[:3]: index for name, index in list(WEEKDAYS.items())})
MONTHS = {name.lower(): index for index, name in enumerate(calendar.month_name) if name}
MONTHS.update({name.lower(): index for index, name in enumerate(calendar.month_abbr) if name})
MONTHS["sept"] = 9
NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
           "seven": 7, "eight": 8, "nine": 9, "ten": 10, "couple of": 2, "few": 3}

_UNITS = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth"]
ORDINALS = {word: index + 1 for index, word in enumerate(_UNITS + ["tenth", "eleventh", "twelfth", "thirteenth",
            "fourteenth", "fifteenth", "sixteenth", "seventeenth", "eighteenth", "nineteenth"])}
ORDINALS.update({"twentieth": 20, "thirtieth": 30, "thirty first": 31})
ORDINALS.update({f"twenty {word}": 20 + index + 1 for index, word in enumerate(_UNITS)})
_ORDINAL_WORD = re.compile(r"\b(the\s+)?(" + "|".join(sorted((w.replace(" ", "[ -]") for w in ORDINALS), key=len, reverse=True))
                           + r")(\s+of\b)?")


def _ordinal_digits(text):
    """'the twentieth of March' -> 'the 20th of March'. Only in date-like positions."""
    def swap(match):
        if not (match.group(1) or match.group(3)):
            return match.group(0)
        number = ORDINALS[re.sub(r"[ -]", " ", match.group(2))]
        return f"{match.group(1) or ''}{number}th{match.group(3) or ''}"
    return _ORDINAL_WORD.sub(swap, text)


_DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
_MONTH = r"(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?"
_WEEKDAY = r"(" + "|".join(sorted(WEEKDAYS, key=len, reverse=True)) + r")"
_COUNT = r"(\d+|" + "|".join(sorted(NUMBERS, key=len, reverse=True)) + r")"

# Words that signal a time commitment we could not convert.
VAGUE_DEADLINE = re.compile(
    r"\b(soon|asap|as soon as possible|later|eventually|sometime|some time|shortly|in due course|"
    r"after the [a-z]+|before the [a-z]+|by the time|when (?:we|they|it) |once (?:we|they|it) |next sprint|"
    r"next release|next phase|this quarter|next quarter|end of (?:the )?(?:sprint|quarter|phase))\b",
    re.IGNORECASE)


def _count(value):
    return int(value) if value.isdigit() else NUMBERS[value.lower()]


def _next_weekday(base, weekday, strictly_next_week=False):
    days = (weekday - base.weekday()) % 7
    if strictly_next_week:
        # "next Friday" means the Friday of the following week.
        start_of_next_week = base + timedelta(days=7 - base.weekday())
        return start_of_next_week + timedelta(days=weekday)
    return base + timedelta(days=days or 7)


def _month_end(year, month):
    return date(year, month, calendar.monthrange(year, month)[1])


def _explicit(year, month, day, base):
    try:
        value = date(year, month, day)
    except ValueError:
        return None
    # A date without a year that has already passed refers to next year.
    return value if value >= base - timedelta(days=1) or year != base.year else value.replace(year=year + 1)


def _day_of_month(day, base):
    year, month = base.year, base.month
    for _ in range(2):
        try:
            value = date(year, month, day)
        except ValueError:
            value = None
        if value and value >= base:
            return value
        year, month = (year + (month == 12), month % 12 + 1)
    return None


def resolve_deadline(text, meeting_date):
    """Return (iso_date or None, matched phrase or None, unclear: bool)."""
    base = meeting_date if isinstance(meeting_date, date) else date.fromisoformat(str(meeting_date)[:10])
    value = _ordinal_digits((text or "").lower())
    patterns = (
        (r"\b(\d{4})-(\d{2})-(\d{2})\b", lambda m: _explicit(int(m[1]), int(m[2]), int(m[3]), base)),
        (rf"\b{_DAY}\s+(?:of\s+)?{_MONTH}(?:,?\s+(\d{{4}}))?",
         lambda m: _explicit(int(m[3]) if m[3] else base.year, MONTHS[m[2]], int(m[1]), base)),
        (rf"\b{_MONTH}\s+{_DAY}(?:,?\s+(\d{{4}}))?\b",
         lambda m: _explicit(int(m[3]) if m[3] else base.year, MONTHS[m[1]], int(m[2]), base)),
        (r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\b",
         lambda m: _explicit(int(m[3]) if m[3] else base.year, int(m[2]), int(m[1]), base)),
        (r"\b(today|end of (?:the )?day|eod|tonight)\b", lambda m: base),
        (r"\bday after tomorrow\b", lambda m: base + timedelta(days=2)),
        (r"\btomorrow\b", lambda m: base + timedelta(days=1)),
        (rf"\bnext\s+{_WEEKDAY}\b", lambda m: _next_weekday(base, WEEKDAYS[m[1]], True)),
        (rf"\b(?:this|by|on|until|before|coming)\s+{_WEEKDAY}\b", lambda m: _next_weekday(base, WEEKDAYS[m[1]])),
        (r"\b(?:end of (?:the |this )?week|by the weekend|this weekend)\b",
         lambda m: base + timedelta(days=(4 - base.weekday()) % 7)),
        (r"\b(?:end of next week)\b", lambda m: _next_weekday(base, 4, True)),
        (r"\bnext week\b", lambda m: _next_weekday(base, 4, True)),
        (r"\b(?:end of (?:the |this )?month)\b", lambda m: _month_end(base.year, base.month)),
        (r"\b(?:next month|end of next month)\b",
         lambda m: _month_end(base.year + (base.month == 12), base.month % 12 + 1)),
        (rf"\b(?:in|within)\s+(?:the next\s+)?{_COUNT}\s+days?\b", lambda m: base + timedelta(days=_count(m[1]))),
        (rf"\b(?:in|within)\s+(?:the next\s+)?{_COUNT}\s+weeks?\b", lambda m: base + timedelta(weeks=_count(m[1]))),
        (rf"\bend of {_MONTH}\b", lambda m: _month_end(base.year + (MONTHS[m[1]] < base.month), MONTHS[m[1]])),
        (rf"\bmid[ -]{_MONTH}\b", lambda m: _explicit(base.year, MONTHS[m[1]], 15, base)),
        # "let's target the 20th": the next such day after the meeting.
        (r"\b(?:by|on|until|before|target|for|around)\s+the\s+(\d{1,2})(?:st|nd|rd|th)\b",
         lambda m: _day_of_month(int(m[1]), base)),
    )
    for pattern, build in patterns:
        match = re.search(pattern, value)
        if match:
            resolved = build(match)
            if resolved:
                return resolved.isoformat(), match.group(0), False
            return None, match.group(0), True
    vague = VAGUE_DEADLINE.search(value)
    if vague:
        return None, vague.group(0), True
    return None, None, False


def normalise_model_deadline(value, meeting_date):
    """Accept the model's ISO date only if it parses and is not before the meeting."""
    if not value:
        return None
    try:
        parsed = date.fromisoformat(str(value)[:10])
    except ValueError:
        return None
    base = meeting_date if isinstance(meeting_date, date) else date.fromisoformat(str(meeting_date)[:10])
    return parsed.isoformat() if parsed >= base - timedelta(days=1) else None
