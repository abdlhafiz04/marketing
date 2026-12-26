"""Automated tests for MarketMind Pro upgraded features (no Flask server required)."""
import io
import json
from pathlib import Path

import pandas as pd
import pytest

from app.services.inventory_analyzer import analyze_inventory
from app.services.market_basket import analyze_market_basket
from app.services.profitability_analyzer import analyze_profitability
from app.services.report_exporter import build_excel_report, build_pdf_report
from app.utils.brand import BRAND_LOGOS, DEFAULT_LOGO, get_logo


def _sample_df():
    return pd.DataFrame({
        "transaction_id": ["T1", "T1", "T2", "T2", "T3", "T3", "T4", "T5", "T5"],
        "customer_id": ["C1", "C1", "C2", "C2", "C1", "C1", "C3", "C2", "C2"],
        "product": ["Bread", "Milk", "Bread", "Milk", "Bread", "Milk", "Oil", "Bread", "Butter"],
        "category": ["Bakery", "Dairy", "Bakery", "Dairy", "Bakery", "Dairy", "Grocery", "Bakery", "Dairy"],
        "quantity": [2, 1, 1, 2, 1, 1, 3, 2, 1],
        "unit_price": [20, 40, 20, 40, 20, 40, 100, 20, 80],
        "total_amount": [40, 40, 20, 80, 20, 40, 300, 40, 80],
        "date": pd.to_datetime([
            "2025-01-01", "2025-01-01", "2025-01-02", "2025-01-02",
            "2025-01-03", "2025-01-03", "2025-01-04", "2025-01-05", "2025-01-05",
        ]),
    })


def test_brand_logos_complete():
    assert len(BRAND_LOGOS) >= 4
    assert get_logo(None)["id"] == DEFAULT_LOGO
    root = Path(__file__).resolve().parent.parent / "static"
    for logo in BRAND_LOGOS.values():
        for key in ("symbol_svg", "full_light_svg", "full_dark_svg", "symbol_png", "full_light_png", "full_dark_png", "favicon_png"):
            assert (root / logo[key]).exists(), f"Missing asset: {logo[key]}"


def test_i18n_key_parity():
    loc_dir = Path(__file__).resolve().parent.parent / "app" / "i18n" / "locales"
    en_keys = set(json.loads((loc_dir / "en.json").read_text(encoding="utf-8")).keys())
    for lang in ("am", "ar", "om"):
        other_keys = set(json.loads((loc_dir / f"{lang}.json").read_text(encoding="utf-8")).keys())
        assert en_keys == other_keys, f"Key mismatch in {lang}.json"


def test_inventory_velocity_without_stock_column():
    res = analyze_inventory(_sample_df())
    assert res["status"] == "ok"
    assert res["has_stock_data"] is False
    assert res["low_stock_count"] == 0
    assert res["total_products"] == 4


def test_inventory_with_stock_column():
    df = _sample_df()
    df["stock_qty"] = [5, 8, 5, 8, 5, 8, 50, 5, 10]
    res = analyze_inventory(df, low_stock_threshold=15)
    assert res["status"] == "ok"
    assert res["has_stock_data"] is True
    assert res["low_stock_count"] >= 2


def test_profitability_missing_cost_refuses_to_fake():
    res = analyze_profitability(_sample_df())
    assert res["status"] == "unavailable"


def test_profitability_with_real_cost():
    df = _sample_df()
    df["unit_cost"] = [12, 25, 12, 25, 12, 25, 70, 12, 50]
    res = analyze_profitability(df)
    assert res["status"] == "ok"
    assert res["total_profit"] == round(res["total_revenue"] - res["total_cost"], 2)
    assert res["margin_pct"] > 0


def test_market_basket_apriori():
    res = analyze_market_basket(_sample_df(), min_support=0.2, min_confidence=0.3)
    assert res["status"] == "ok"
    assert len(res["rules"]) >= 1
    assert any(r["antecedent"] == "Bread" and r["consequent"] == "Milk" for r in res["rules"])


def test_market_basket_missing_columns():
    df = _sample_df().drop(columns=["transaction_id"])
    assert analyze_market_basket(df)["status"] == "unavailable"


def test_excel_and_pdf_exporters():
    kpis = {"Total Revenue": "660.00", "Transactions": "5"}
    xlsx = build_excel_report("demo.csv", kpis, top_products=pd.Series({"Bread": 120.0, "Milk": 160.0}))
    assert xlsx.getvalue()[:2] == b"PK"  # valid ZIP/XLSX magic bytes
    pdf = build_pdf_report("Summary", "demo.csv", kpis, sections=[("Top", ["Product", "Sales"], [("Bread", "120")])])
    assert pdf.getvalue()[:4] == b"%PDF"
