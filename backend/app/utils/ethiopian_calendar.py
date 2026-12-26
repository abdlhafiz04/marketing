"""Exact Ethiopian Calendar (EC) <-> Gregorian Calendar (GC) conversion utilities.

Uses exact Julian Day Number (JDN) arithmetic (standard Beyene-Kudlek / Dershowitz-Reingold
epoch: Ethiopian Year 1, Meskerem 1 = JDN 1,724,221).
Zero approximations. Correctly handles:
- All 13 Ethiopian months (Meskerem..Nehase = 30 days each; Pagume = 5 days, 6 in EC leap years)
- Ethiopian leap years (ec_year % 4 == 3)
- Gregorian leap years (proleptic Gregorian rule)
- Ethiopian New Year (Meskerem 1 = Sep 11 normally, Sep 12 when next GC year is a leap year)
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Optional, Tuple

import pandas as pd

# Exact epoch: 1 Meskerem 1 EC = 29 August 8 CE (Julian) = JDN 1,724,220.5 -> integer JDN 1,724,221
EC_EPOCH_JDN = 1723856  # Offset such that _ec_to_jdn(1, 1, 1) == 1724221

EC_MONTH_NAMES = {
    "en": [
        "Meskerem", "Tikimt", "Hidar", "Tahsas", "Tir", "Yekatit",
        "Megabit", "Miazia", "Ginbot", "Sene", "Hamle", "Nehase", "Pagume",
    ],
    "am": [
        "መስከረም", "ጥቅምት", "ኅዳር", "ታኅሣሥ", "ጥር", "የካቲት",
        "መጋቢት", "ሚያዝያ", "ግንቦት", "ሰኔ", "ሐምሌ", "ነሐሴ", "ጳጉሜ",
    ],
    "om": [
        "Fulbaana", "Onkololeessa", "Sadaasa", "Muddee", "Amajjii", "Guraandhala",
        "Bitootessa", "Elba", "Caamsaa", "Waxabajjii", "Adooleessa", "Hagayya", "Qaammee",
    ],
    "ar": [
        "مسكرم", "طقميت", "هدار", "تحساس", "طر", "يكاتيت",
        "مقابيت", "ميازيا", "جنبوت", "سني", "حملي", "نحاسي", "باغومي",
    ],
}

_DATE_RE = re.compile(r"^(\d{1,4})[/\-.](\d{1,2})[/\-.](\d{1,4})(?:\s.*)?$")


def is_gregorian_leap_year(year: int) -> bool:
    """Return True if a Gregorian year is a leap year."""
    return (year % 4 == 0 and year % 100 != 0) or (year % 400 == 0)


def is_ethiopian_leap_year(year: int) -> bool:
    """Return True if an Ethiopian year is a leap year (Pagume has 6 days)."""
    return year % 4 == 3


def ethiopian_days_in_month(year: int, month: int) -> int:
    """Return the exact number of days in an Ethiopian month (1..13)."""
    if not 1 <= month <= 13:
        raise ValueError(f"Ethiopian month must be between 1 and 13, got {month}.")
    if month <= 12:
        return 30
    return 6 if is_ethiopian_leap_year(year) else 5


def is_valid_ethiopian_date(year: int, month: int, day: int) -> bool:
    """Return True if (year, month, day) is a valid Ethiopian Calendar date."""
    if year < 1 or not (1 <= month <= 13):
        return False
    return 1 <= day <= ethiopian_days_in_month(year, month)


def gregorian_to_jdn(year: int, month: int, day: int) -> int:
    """Convert Gregorian date to exact integer Julian Day Number (Fliegel-Van Flandern)."""
    a = (14 - month) // 12
    y = year + 4800 - a
    m = month + 12 * a - 3
    return day + (153 * m + 2) // 5 + 365 * y + y // 4 - y // 100 + y // 400 - 32045


def jdn_to_gregorian(jdn: int) -> Tuple[int, int, int]:
    """Convert exact integer Julian Day Number to Gregorian (year, month, day)."""
    a = jdn + 32044
    b = (4 * a + 3) // 146097
    c = a - (146097 * b) // 4
    d = (4 * c + 3) // 1461
    e = c - (1461 * d) // 4
    m = (5 * e + 2) // 153
    day = e - (153 * m + 2) // 5 + 1
    month = m + 3 - 12 * (m // 10)
    year = 100 * b + d - 4800 + (m // 10)
    return year, month, day


def ethiopian_to_jdn(year: int, month: int, day: int) -> int:
    """Convert Ethiopian Calendar date to exact integer Julian Day Number."""
    if not is_valid_ethiopian_date(year, month, day):
        raise ValueError(f"Invalid Ethiopian date: {year:04d}-{month:02d}-{day:02d}")
    return EC_EPOCH_JDN + 365 + 365 * (year - 1) + (year // 4) + 30 * month + day - 31


def jdn_to_ethiopian(jdn: int) -> Tuple[int, int, int]:
    """Convert exact integer Julian Day Number to Ethiopian (year, month, day)."""
    r = (jdn - EC_EPOCH_JDN) % 1461
    n = (r % 365) + 365 * (r // 1460)
    year = 4 * ((jdn - EC_EPOCH_JDN) // 1461) + (r // 365) - (r // 1460)
    month = (n // 30) + 1
    day = (n % 30) + 1
    return year, month, day


def gregorian_to_ethiopian(year: int, month: int, day: int) -> Tuple[int, int, int]:
    """Convert a Gregorian date (y, m, d) to Ethiopian (y, m, d)."""
    # Validate Gregorian date via datetime.date
    date(year, month, day)
    return jdn_to_ethiopian(gregorian_to_jdn(year, month, day))


def ethiopian_to_gregorian(year: int, month: int, day: int) -> date:
    """Convert an Ethiopian Calendar date (y, m, d) to a Python datetime.date (GC)."""
    jdn = ethiopian_to_jdn(year, month, day)
    gy, gm, gd = jdn_to_gregorian(jdn)
    return date(gy, gm, gd)


def ec_month_name(month: int, lang: str = "en") -> str:
    """Return localized Ethiopian month name (1..13)."""
    names = EC_MONTH_NAMES.get(lang) or EC_MONTH_NAMES["en"]
    if 1 <= month <= 13:
        return names[month - 1]
    return str(month)


def format_ec_date(value, lang: str = "en", include_name: bool = True) -> str:
    """Format a Gregorian date/Timestamp/ISO string as an Ethiopian Calendar string."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "-"
    try:
        if isinstance(value, str):
            ts = pd.to_datetime(value, errors="coerce")
            if pd.isna(ts):
                return value
            d = ts.date()
        elif isinstance(value, pd.Timestamp):
            if pd.isna(value):
                return "-"
            d = value.date()
        elif isinstance(value, datetime):
            d = value.date()
        elif isinstance(value, date):
            d = value
        else:
            return str(value)
        ey, em, ed = gregorian_to_ethiopian(d.year, d.month, d.day)
        if include_name:
            return f"{ed} {ec_month_name(em, lang)} {ey} E.C."
        return f"{ey:04d}-{em:02d}-{ed:02d} E.C."
    except Exception:
        return str(value)


def format_display_date(value, calendar: str = "GC", lang: str = "en") -> str:
    """Format a normalized Gregorian date in the user's preferred calendar (GC or EC)."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "-"
    cal = str(calendar or "GC").upper()
    if cal == "EC":
        return format_ec_date(value, lang=lang, include_name=True)
    try:
        ts = pd.to_datetime(value, errors="coerce")
        if pd.isna(ts):
            return str(value)
        return ts.strftime("%Y-%m-%d")
    except Exception:
        return str(value)


def _parse_numeric_parts(raw_str: str, day_first: Optional[bool] = None) -> Optional[Tuple[int, int, int]]:
    """Parse YYYY-MM-DD, DD/MM/YYYY, or MM/DD/YYYY into (year, month, day)."""
    s = str(raw_str).strip()
    m = _DATE_RE.match(s)
    if not m:
        return None
    a, b, c = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if a >= 1000:
        # YYYY-MM-DD (unambiguous)
        return a, b, c
    if c >= 1000:
        # DD/MM/YYYY or MM/DD/YYYY
        if a > 12 and b <= 12:
            return c, b, a
        if b > 12 and a <= 12:
            return c, a, b
        if day_first is False:
            return c, a, b
        # Default for Ethiopia is day/month/year when explicitly requested or ambiguous
        return c, b, a
    return None


def parse_ethiopian_date_string(raw_str: str, day_first: Optional[bool] = True) -> Optional[date]:
    """Parse an Ethiopian Calendar date string into a normalized Gregorian date.

    Returns None if invalid or unparseable (never silently substitutes a wrong date).
    """
    if raw_str is None:
        return None
    s = str(raw_str).strip()
    # Remove trailing E.C. / EC markers if present
    s = re.sub(r"\s*(?:e\.?c\.?|ዓ\.?ም\.?)\s*$", "", s, flags=re.IGNORECASE).strip()
    parts = _parse_numeric_parts(s, day_first=day_first)
    if not parts:
        return None
    ey, em, ed = parts
    if not is_valid_ethiopian_date(ey, em, ed):
        return None
    return ethiopian_to_gregorian(ey, em, ed)


def detect_calendar_from_series(series: pd.Series) -> dict:
    """Inspect a raw date series and conservatively detect EC vs GC vs ambiguous.

    Never assumes Gregorian blindly when EC signals exist (month 13 / Pagume, 'E.C.' tag,
    or years in the typical Ethiopian range 2005..2019 alongside future/current GC years).
    """
    samples = series.dropna().astype(str).str.strip()
    samples = samples[samples != ""]
    if samples.empty:
        return {"detected": "unknown", "confidence": "none", "reason": "No date values found."}

    ec_tag_hits = int(samples.str.contains(r"(?:e\.?c\.?|ዓ\.?ም|pagume|meskerem|tikimt|hidar|tahsas|yekatit|megabit|miazia|ginbot|sene|hamle|nehase)", case=False, regex=True).sum())
    month_13_hits = 0
    ec_year_hits = 0
    gc_year_hits = 0
    parsed_count = 0

    for val in samples.head(500):
        cleaned = re.sub(r"\s*(?:e\.?c\.?|ዓ\.?ም\.?)\s*$", "", val, flags=re.IGNORECASE).strip()
        parts = _parse_numeric_parts(cleaned, day_first=True)
        if not parts:
            continue
        y, m, _d = parts
        parsed_count += 1
        if m == 13:
            month_13_hits += 1
        if 1995 <= y <= 2019:
            ec_year_hits += 1
        elif 2020 <= y <= 2035:
            gc_year_hits += 1

    if ec_tag_hits > 0 or month_13_hits > 0:
        return {
            "detected": "ec",
            "confidence": "high",
            "reason": "Found Ethiopian Calendar markers or month 13 (Pagume).",
        }
    if parsed_count > 0 and ec_year_hits / parsed_count >= 0.6 and gc_year_hits == 0:
        return {
            "detected": "ambiguous",
            "confidence": "low",
            "reason": "Years fall between 1995 and 2019 — please confirm whether these are Ethiopian (E.C.) or Gregorian (G.C.) dates.",
        }
    if parsed_count > 0 and gc_year_hits / parsed_count >= 0.6:
        return {
            "detected": "gc",
            "confidence": "medium",
            "reason": "Years fall in the current Gregorian range (2020+).",
        }
    return {
        "detected": "ambiguous",
        "confidence": "low",
        "reason": "Calendar could not be confirmed automatically. Please choose Ethiopian (E.C.) or Gregorian (G.C.).",
    }
