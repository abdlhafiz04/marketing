"""MarketMind DuoFace 15 final navigation refinement tests."""
from pathlib import Path
import json


def test_three_independent_subgroups_present():
    base = Path("templates/base.html").read_text(encoding="utf-8")
    for gid in ("bi", "data", "ops"):
        assert f"'{gid}'" in base
        assert "nav-subpanel-{{ gid }}" in base
    assert "data-nav-subgroup" in base
    assert "nav.group_bi" in base and "nav.group_data" in base and "nav.group_ops" in base


def test_all_required_subgroup_links_present():
    base = Path("templates/base.html").read_text(encoding="utf-8")
    required = [
        # Business Intelligence
        "forecast.sales_forecast",
        "bi.profitability",
        "bi.basket",
        "analytics.insights",
        "duof5.simulator",
        # Data Management
        "duof5.data_quality",
        "duof5.anomalies",
        "duof5.compare",
        "duof5.market_reference",
        "auth.workspace",
        # Operations
        "duof5.notifications",
        "duof5.scheduler",
        "duof5.export_center",
        # Preserved via topbar status pill
        "main.overview",
    ]
    for ep in required:
        assert f"'{ep}'" in base, f"Missing route link: {ep}"


def test_subgroup_js_independent_persistence():
    js = Path("static/js/dashboard.js").read_text(encoding="utf-8")
    assert "data-nav-subgroup" in js
    assert "mm_nav_subgroup_" in js
    assert "hasActive" in js


def test_subgroup_translations_all_4_languages():
    counts = {}
    for lang in ("en", "am", "om", "ar"):
        d = json.loads(Path(f"app/i18n/locales/{lang}.json").read_text(encoding="utf-8"))
        for k in ("nav.group_bi", "nav.group_data", "nav.group_ops", "nav.more_tools", "nav.inventory_products"):
            assert d.get(k), f"Missing {k} in {lang}"
        counts[lang] = len(d)
    assert len(set(counts.values())) == 1, f"Locale count mismatch: {counts}"
