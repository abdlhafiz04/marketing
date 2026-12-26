"""Tests for multilingual support (English, Amharic, Arabic RTL, Afaan Oromoo)."""
from app.i18n import SUPPORTED_LANGUAGES, TRANSLATIONS


def test_all_four_languages_have_complete_translation_keys():
    assert set(SUPPORTED_LANGUAGES) == {"en", "am", "ar", "om"}
    english_keys = set(TRANSLATIONS["en"].keys())
    assert len(english_keys) > 100
    for code in ("am", "ar", "om"):
        assert set(TRANSLATIONS[code].keys()) == english_keys


def test_arabic_uses_rtl_and_other_languages_use_ltr(client):
    expected = {
        "en": ("ltr", "My Sales"),
        "am": ("ltr", "ሽያጮቼ"),
        "ar": ("rtl", "مبيعاتي"),
        "om": ("ltr", "Gurgurtaa Koo"),
    }
    for code, (direction, nav_text) in expected.items():
        res = client.post("/language", data={"lang": code, "next": "/"}, follow_redirects=True)
        assert res.status_code == 200
        html = res.data.decode("utf-8")
        assert f'lang="{code}"' in html
        assert f'dir="{direction}"' in html
        assert nav_text in html


def test_selected_language_persists_across_pages(client):
    client.post("/upload/sample")
    client.post("/language", data={"lang": "ar", "next": "/dashboard"})

    for url in ("/dashboard", "/customers", "/forecasting", "/insights", "/settings"):
        page = client.get(url)
        assert page.status_code == 200
        html = page.data.decode("utf-8")
        assert 'lang="ar"' in html and 'dir="rtl"' in html
        assert "مبيعاتي" in html
