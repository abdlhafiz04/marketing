"""MarketMind DuoFace 13 QA regression tests."""
from pathlib import Path
import importlib.util
import json
import sys


def _load_runall():
    spec = importlib.util.spec_from_file_location("runall", Path("runall.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_runall_package_import_map_has_pillow():
    runall = _load_runall()
    assert runall.PACKAGE_IMPORT_MAP.get("pillow") == "PIL"
    assert runall.PACKAGE_IMPORT_MAP.get("scikit-learn") == "sklearn"
    assert runall.PACKAGE_IMPORT_MAP.get("arabic-reshaper") == "arabic_reshaper"
    assert runall.PACKAGE_IMPORT_MAP.get("python-bidi") == "bidi"
    assert runall.PACKAGE_IMPORT_MAP.get("python-dotenv") == "dotenv"


def test_runall_covers_all_requirements():
    runall = _load_runall()
    reqs = runall.parse_requirements(Path("requirements.txt"))
    assert len(reqs) >= 15
    for pkg_name, _ in reqs:
        assert pkg_name in runall.PACKAGE_IMPORT_MAP, f"Missing import mapping for {pkg_name}"


def test_dark_only_theme_and_sidebar_persistence():
    css = Path("static/css/style.css").read_text(encoding="utf-8")
    base = Path("templates/base.html").read_text(encoding="utf-8")
    js = Path("static/js/dashboard.js").read_text(encoding="utf-8")
    assert 'data-theme="dark"' in base
    assert 'html[data-theme="light"]' not in css
    assert "theme-toggle-btn" not in base
    assert "mm_sidebar_collapsed" in base and "mm_sidebar_collapsed" in js


def test_compare_persists_independently():
    src = Path("app/routes/duof5_routes.py").read_text(encoding="utf-8")
    assert "save_customer_comparison" in src
    assert "q_a_present" in src and "q_b_present" in src
    assert "You selected the same dataset twice" in src
    assert "previously selected datasets was deleted" in src


def test_export_formats_and_labels():
    en = json.loads(Path("app/i18n/locales/en.json").read_text(encoding="utf-8"))
    nav_label = en.get("nav.export_center") or en.get("nav", {}).get("export_center")
    assert nav_label, "nav.export_center missing"
    assert "export center" not in nav_label.lower()
