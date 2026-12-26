"""Currency formatting and detection utilities (ETB-first).

Rules:
- ETB (Ethiopian Birr) is the default currency for Ethiopian accounts.
- Never silently mix currencies without explicit user-provided conversion.
- Never invent exchange rates.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

DEFAULT_CURRENCY = "ETB"
DEFAULT_TIMEZONE = "Africa/Addis_Ababa"
DEFAULT_LOCATION = "Addis Ababa, Ethiopia"

SUPPORTED_CURRENCIES = {
    "ETB": {"code": "ETB", "symbol": "ETB", "name": "Ethiopian Birr (ETB)", "decimals": 2},
    "USD": {"code": "USD", "symbol": "$", "name": "US Dollar (USD)", "decimals": 2},
    "EUR": {"code": "EUR", "symbol": "€", "name": "Euro (EUR)", "decimals": 2},
    "GBP": {"code": "GBP", "symbol": "£", "name": "British Pound (GBP)", "decimals": 2},
    "KES": {"code": "KES", "symbol": "KES", "name": "Kenyan Shilling (KES)", "decimals": 2},
    "SAR": {"code": "SAR", "symbol": "SAR", "name": "Saudi Riyal (SAR)", "decimals": 2},
    "AED": {"code": "AED", "symbol": "AED", "name": "UAE Dirham (AED)", "decimals": 2},
}

_CURRENCY_PATTERNS = [
    ("ETB", re.compile(r"\b(?:etb|birr|br\.?|ብር)\b", re.IGNORECASE)),
    ("USD", re.compile(r"(?:\$|\busd\b)", re.IGNORECASE)),
    ("EUR", re.compile(r"(?:€|\beur\b)", re.IGNORECASE)),
    ("GBP", re.compile(r"(?:£|\bgbp\b)", re.IGNORECASE)),
    ("KES", re.compile(r"\bkes\b", re.IGNORECASE)),
    ("SAR", re.compile(r"\bsar\b", re.IGNORECASE)),
    ("AED", re.compile(r"\baed\b", re.IGNORECASE)),
]


def normalize_currency_code(code: str | None) -> str:
    """Return a valid supported currency code, defaulting to ETB."""
    if not code:
        return DEFAULT_CURRENCY
    upper = str(code).strip().upper()
    return upper if upper in SUPPORTED_CURRENCIES else DEFAULT_CURRENCY


def format_currency(value, currency_code: str = DEFAULT_CURRENCY, include_code: bool = True) -> str:
    """Format a monetary amount consistently with thousands separators and 2 decimals."""
    if value is None:
        return "-"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "-"
    if num != num:  # NaN
        return "-"
    code = normalize_currency_code(currency_code)
    info = SUPPORTED_CURRENCIES[code]
    formatted = f"{abs(num):,.{info['decimals']}f}"
    sign = "-" if num < 0 else ""
    if not include_code:
        return f"{sign}{formatted}"
    if code in ("USD", "EUR", "GBP"):
        return f"{sign}{info['symbol']}{formatted}"
    return f"{sign}{info['symbol']} {formatted}"


def detect_currencies_in_dataframe(df) -> dict:
    """Scan column names and a sample of text values for currency markers.

    Returns {'detected': str|None, 'found': list[str], 'mixed': bool, 'warning': str|None}.
    """
    if df is None or df.empty:
        return {"detected": None, "found": [], "mixed": False, "warning": None}

    found = set()
    # Check explicit currency column first
    for col in df.columns:
        low = str(col).lower()
        for code, pat in _CURRENCY_PATTERNS:
            if pat.search(low):
                found.add(code)
        if "currency" in low:
            vals = df[col].dropna().astype(str).head(200)
            for v in vals:
                for code, pat in _CURRENCY_PATTERNS:
                    if pat.search(v):
                        found.add(code)

    # Check sample values in likely money columns
    money_cols = [c for c in df.columns if any(k in str(c).lower() for k in ("price", "amount", "total", "cost", "revenue", "sales"))]
    for col in money_cols[:5]:
        vals = df[col].dropna().astype(str).head(100)
        for v in vals:
            for code, pat in _CURRENCY_PATTERNS:
                if pat.search(v):
                    found.add(code)

    found_list = sorted(found)
    if len(found_list) > 1:
        return {
            "detected": None,
            "found": found_list,
            "mixed": True,
            "warning": (
                f"Multiple currency markers were found ({', '.join(found_list)}). "
                "MarketMind does not invent exchange rates or combine different currencies automatically. "
                "Please convert all amounts to one currency (for example ETB) before analysis."
            ),
        }
    if len(found_list) == 1:
        return {"detected": found_list[0], "found": found_list, "mixed": False, "warning": None}
    return {"detected": None, "found": [], "mixed": False, "warning": None}


def now_addis_ababa() -> datetime:
    """Return the current datetime in Africa/Addis_Ababa timezone (UTC+3)."""
    try:
        return datetime.now(ZoneInfo(DEFAULT_TIMEZONE))
    except Exception:
        return datetime.now(timezone.utc)


def format_addis_timestamp(dt: datetime | None = None) -> str:
    """Format a timestamp in Africa/Addis_Ababa time."""
    target = dt or now_addis_ababa()
    return target.strftime("%Y-%m-%d %H:%M EAT")
