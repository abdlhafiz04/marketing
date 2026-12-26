"""MarketMind DuoFace 14 UI simplification & dark-only theme regression tests."""
from pathlib import Path
import json


def test_dark_mode_only_no_toggle_anywhere():
    base = Path("templates/base.html").read_text(encoding="utf-8")
    css = Path("static/css/style.css").read_text(encoding="utf-8")
    js = Path("static/js/dashboard.js").read_text(encoding="utf-8")
    settings = Path("templates/settings.html").read_text(encoding="utf-8")
    assert 'data-theme="dark"' in base
    for txt in (base, css, js, settings):
        assert "theme-toggle-btn" not in txt
        assert 'data-theme="light"' not in txt
        assert "mm_theme" not in txt


def test_simplified_primary_and_more_tools_navigation():
    base = Path("templates/base.html").read_text(encoding="utf-8")
    required_primary = [
        "analytics.dashboard",
        "upload.upload_page",
        "analytics.sales_analytics",
        "customers.customer_segments",
        "bi.inventory",
        "bi.reports",
    ]
    for ep in required_primary:
        assert f"'{ep}'" in base, f"Missing primary nav item: {ep}"

    required_more = [
        "forecast.sales_forecast",
        "duof5.data_quality",
        "duof5.anomalies",
        "duof5.compare",
        "duof5.simulator",
        "duof5.market_reference",
        "duof5.scheduler",
        "duof5.notifications",
        "duof5.export_center",
        "auth.workspace",
        "main.overview",
        "bi.profitability",
        "bi.basket",
        "analytics.insights",
    ]
    for ep in required_more:
        assert f"'{ep}'" in base, f"Missing More Tools nav item: {ep}"

    assert "more-tools-toggle" in base and "more-tools-panel" in base
    assert "sidebar-settings-wrap" in base and "main.settings" in base


def test_more_tools_js_persistence_and_auto_expand():
    js = Path("static/js/dashboard.js").read_text(encoding="utf-8")
    assert "more-tools-toggle" in js
    assert "mm_more_tools_open" in js
    assert "hasActiveChild" in js


def test_navigation_translations_all_4_languages():
    for lang in ("en", "am", "om", "ar"):
        data = json.loads(Path(f"app/i18n/locales/{lang}.json").read_text(encoding="utf-8"))
        assert data.get("nav.more_tools"), f"Missing nav.more_tools in {lang}"
        assert data.get("nav.inventory_products"), f"Missing nav.inventory_products in {lang}"
    # Verify equal key count across all 4 locales
    counts = {lang: len(json.loads(Path(f"app/i18n/locales/{lang}.json").read_text(encoding="utf-8"))) for lang in ("en", "am", "om", "ar")}
    assert len(set(counts.values())) == 1, f"Locale key count mismatch: {counts}"


def test_rtl_attribute_preserved():
    base = Path("templates/base.html").read_text(encoding="utf-8")
    assert 'dir="{{ text_dir }}"' in base
    assert 'padding-inline-start' in Path("static/css/style.css").read_text(encoding="utf-8")
