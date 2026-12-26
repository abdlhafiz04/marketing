"""DuoFace 11 reliability and data-accuracy regression tests.

These tests cover pure-Python core logic that runs with or without Flask/pytest:
- Amharic, spelling-variant, missing-unit, and incompatible-unit market-price matching
- Honest currency ambiguity detection (detected vs selected_default vs mixed)
- Independent Ethiopian (E.C.) <-> Gregorian (G.C.) calendar validation
- Upload failure recovery, duplicate-upload guard, EC/GC consistency, and path-traversal guard
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
import tempfile

import pandas as pd

from app.services import data_cleaner as dc
from app.services import ethiopian_market_ref as ref
from app.utils import ethiopian_calendar as ec


def test_amharic_and_spelling_market_matching():
    assert ref.extract_size_and_unit("Eggs 1 dozen") == (12.0, "pcs", "count")
    assert ref.extract_size_and_unit("Biscuits 2 pkt") == (2.0, "pcs", "count")
    assert ref.extract_size_and_unit("Sugar 500g") == (0.5, "kg", "mass")
    assert ref.extract_size_and_unit("Cooking Oil 1 litre") == (1.0, "L", "volume")
    assert ref.extract_size_and_unit("KG") == (1.0, "kg", "mass")
    assert ref.extract_size_and_unit("L") == (1.0, "L", "volume")

    assert "teff" in ref.normalize_product_name("ጤፍ 5kg")
    assert "sugar" in ref.normalize_product_name("ስኳር 1kg")
    assert "oil" in ref.normalize_product_name("ዘይት 1L")
    assert "teff" in ref.normalize_product_name("Tef Flour 2kg")
    assert "berbere" in ref.normalize_product_name("Berberi Spice 500g")


def test_market_matching_units_missing_and_incompatible():
    with tempfile.TemporaryDirectory() as td:
        csv_path = Path(td) / "wfp_ref.csv"
        pd.DataFrame([
            {"commodity": "Teff (white)", "unit": "KG", "price": 150.0, "date": "2026-11-15", "admin1": "Addis Ababa"},
            {"commodity": "Sugar", "unit": "KG", "price": 110.0, "date": "2026-11-15", "admin1": "Addis Ababa"},
            {"commodity": "Oil (vegetable)", "unit": "L", "price": 240.0, "date": "2026-11-15", "admin1": "Addis Ababa"},
        ]).to_csv(csv_path, index=False)

        ref_info = ref.load_market_reference_csv(csv_path)
        assert ref_info["status"] == "ok"

        store_df = pd.DataFrame([
            {"product": "ጤፍ 5kg", "unit_price": 780.0, "quantity": 4, "date": "2026-11-15"},
            {"product": "Tef", "unit_price": 155.0, "quantity": 2, "date": "2026-11-15"},  # missing unit!
            {"product": "Oil vegetable 2kg", "unit_price": 500.0, "quantity": 2, "date": "2026-11-15"},  # kg vs L!
            {"product": "ስኳር 500g", "unit_price": 60.0, "quantity": 6, "date": "2026-11-15"},
            {"product": "USB Charger Cable", "unit_price": 300.0, "quantity": 1, "date": "2026-11-15"},
        ])
        res = ref.compare_uploaded_prices_to_reference(store_df, ref_info, region="Addis Ababa")
        by_prod = {m["store_product"]: m for m in res["matches"]}

        assert "ጤፍ 5kg" in by_prod
        assert abs(by_prod["ጤፍ 5kg"]["store_avg_etb"] - 156.0) < 0.01
        assert by_prod["ጤፍ 5kg"]["match_quality"] == "high"
        assert by_prod["ጤፍ 5kg"]["recommendation_allowed"] is True

        assert "ስኳር 500g" in by_prod
        assert abs(by_prod["ስኳር 500g"]["store_avg_etb"] - 120.0) < 0.01

        assert "Tef" in by_prod
        assert by_prod["Tef"]["needs_unit_check"] is True
        assert by_prod["Tef"]["match_quality"] == "uncertain"
        assert by_prod["Tef"]["recommendation_allowed"] is False

        assert "Oil vegetable 2kg" not in by_prod
        assert "USB Charger Cable" not in by_prod
        assert res["skipped_incompatible"] >= 1


def test_old_reference_blocks_recommendations():
    with tempfile.TemporaryDirectory() as td:
        csv_path = Path(td) / "old_ref.csv"
        pd.DataFrame([
            {"commodity": "Teff (white)", "unit": "KG", "price": 90.0, "date": "2022-01-15", "admin1": "Addis Ababa"},
        ]).to_csv(csv_path, index=False)
        ref_info = ref.load_market_reference_csv(csv_path)
        store_df = pd.DataFrame([{"product": "White Teff 1kg", "unit_price": 155.0, "quantity": 3, "date": "2026-11-15"}])
        res = ref.compare_uploaded_prices_to_reference(store_df, ref_info, region="Addis Ababa")
        assert res["warning"] and "do not overlap" in res["warning"]
        assert res["matches"] and res["matches"][0]["recommendation_allowed"] is False


def test_upload_routes_hardening_contracts():
    src = Path("app/routes/upload_routes.py").read_text(encoding="utf-8")
    assert "processed_path.unlink(missing_ok=True)" in src
    assert 'delete_dataset(dataset_id, owner_id=customer["id"])' in src
    assert "pending_upload" in src
    assert "path.parent != base_dir" in src
    assert "detected_cal in (\"ec\", \"gc\") and detected_conf in (\"high\", \"medium\")" in src


def test_independent_ec_gc_calendar_dates():
    pairs = [
        ((2015, 1, 1), dt.date(2022, 9, 11)),
        ((2016, 1, 1), dt.date(2023, 9, 12)),
        ((2017, 1, 1), dt.date(2024, 9, 11)),
        ((2019, 13, 6), dt.date(2027, 9, 11)),
        ((2020, 1, 1), dt.date(2027, 9, 12)),
        ((2016, 6, 21), dt.date(2024, 2, 29)),
        ((1992, 1, 1), dt.date(1999, 9, 12)),
        ((2092, 1, 1), dt.date(2099, 9, 12)),
    ]
    for (ey, em, ed), g_exp in pairs:
        assert ec.ethiopian_to_gregorian(ey, em, ed) == g_exp
        assert ec.gregorian_to_ethiopian(g_exp.year, g_exp.month, g_exp.day) == (ey, em, ed)
    assert not ec.is_valid_ethiopian_date(2016, 13, 6)


def test_currency_ambiguity_honesty():
    mapping = {"date": "date", "product": "product", "quantity": "quantity", "unit_price": "unit_price"}
    no_curr = pd.DataFrame({"date": ["2026-01-01"], "product": ["Sugar 1kg"], "quantity": [2], "unit_price": [110]})
    _, rep = dc.clean_dataset(no_curr, mapping, default_currency="ETB")
    assert rep["currency_detected"] is None
    assert rep["currency_source"] == "selected_default"
    assert rep["currency_used"] == "ETB"

    mixed = pd.DataFrame({
        "date": ["2026-01-01", "2026-01-02"],
        "product": ["Sugar 1kg", "Teff 1kg"],
        "quantity": [2, 3],
        "unit_price": [110, 5],
        "currency": ["ETB", "USD"],
    })
    _, rep_mix = dc.clean_dataset(mixed, mapping, default_currency="ETB")
    assert rep_mix["currency_source"] == "mixed"
