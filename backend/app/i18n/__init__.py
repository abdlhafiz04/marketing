"""Centralized translation (i18n) support for MarketMind.

Supported languages:
- en: English (left-to-right)
- am: Amharic / አማርኛ (left-to-right)
- ar: Arabic / العربية (right-to-left)
- om: Afaan Oromoo (left-to-right)
"""
import json
from pathlib import Path

from flask import has_request_context, request, session

LOCALES_DIR = Path(__file__).resolve().parent / "locales"
DEFAULT_LANGUAGE = "en"
LANG_COOKIE_NAME = "marketmind_lang"

SUPPORTED_LANGUAGES = {
    "en": {"code": "en", "name": "English", "dir": "ltr"},
    "am": {"code": "am", "name": "አማርኛ", "dir": "ltr"},
    "ar": {"code": "ar", "name": "العربية", "dir": "rtl"},
    "om": {"code": "om", "name": "Afaan Oromoo", "dir": "ltr"},
}


def _load_translations():
    """Load all locale JSON files into memory once when the app starts."""
    translations = {}
    for code in SUPPORTED_LANGUAGES:
        file_path = LOCALES_DIR / f"{code}.json"
        if file_path.exists():
            with open(file_path, "r", encoding="utf-8") as handle:
                translations[code] = json.load(handle)
        else:
            translations[code] = {}
    return translations


TRANSLATIONS = _load_translations()


def is_supported_language(lang_code):
    """Return True if lang_code is one of the four supported languages."""
    return lang_code in SUPPORTED_LANGUAGES


def get_language():
    """Return the active language code from session, cookie, or default."""
    if not has_request_context():
        return DEFAULT_LANGUAGE

    session_lang = session.get("lang")
    if is_supported_language(session_lang):
        return session_lang

    cookie_lang = request.cookies.get(LANG_COOKIE_NAME)
    if is_supported_language(cookie_lang):
        return cookie_lang

    return DEFAULT_LANGUAGE


def get_direction(lang_code=None):
    """Return 'rtl' for Arabic and 'ltr' for all other supported languages."""
    code = lang_code or get_language()
    info = SUPPORTED_LANGUAGES.get(code, SUPPORTED_LANGUAGES[DEFAULT_LANGUAGE])
    return info["dir"]


def translate(key, lang=None, **kwargs):
    """Look up a translation key and format any placeholders.

    Falls back to English if a key is missing in the selected language,
    and falls back to the key itself if it is not found anywhere.
    """
    code = lang if is_supported_language(lang) else get_language()
    text = TRANSLATIONS.get(code, {}).get(key)
    if text is None:
        text = TRANSLATIONS.get(DEFAULT_LANGUAGE, {}).get(key, key)

    if kwargs:
        try:
            return text.format(**kwargs)
        except (KeyError, ValueError):
            return text
    return text
