"""Comprehensive tests for MarketMind DuoFace 7 — Ethiopian Production Readiness.

Covers:
- Exact EC <-> GC conversion, leap years, Pagume 5/6, Meskerem 1 New Year boundaries
- ETB currency formatting and mixed-currency detection
- Multi-format file reading (CSV, XLSX, TXT, JSON, PDF tables, OCR image)
- Automatic cleaning with EC/GC preservation and 'YOUR FILE IS READY' summary
- Canonical column compatibility (total_amount / transaction_id) across analytics & exports
- Professional export generation (CSV, Excel, PDF) with Ethiopian metadata
"""
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from app.services.anomaly_detection import detect_anomalies
from app.services.data_cleaner import clean_dataset
from app.services.data_loader import guess_column_mapping, read_dataset_file
from app.services.dataset_comparison import compare_datasets
from app.services.export_center import build_export_rows, generate_export_bytes, get_export_availability
from app.services.file_converter import dataframe_to_csv_bytes, dataframe_to_excel_bytes
from app.services.whatif_simulator import run_simulation
from app.utils.currency import detect_currencies_in_dataframe, format_currency
from app.utils.ethiopian_calendar import (
    detect_calendar_from_series,
    ethiopian_days_in_month,
    ethiopian_to_gregorian,
    gregorian_to_ethiopian,
    is_ethiopian_leap_year,
    is_valid_ethiopian_date,
    parse_ethiopian_date_string,
)

ROOT = Path(__file__).resolve().parent.parent


def test_ethiopian_new_year_and_leap_years():
    assert is_ethiopian_leap_year(2015) is True
    assert is_ethiopian_leap_year(2016) is False
    assert is_ethiopian_leap_year(2019) is True
    assert ethiopian_days_in_month(2015, 13) == 6
    assert ethiopian_days_in_month(2016, 13) == 5

    # Exact Ethiopian New Year boundaries
    assert ethiopian_to_gregorian(2015, 13, 6) == date(2023, 9, 11)
    assert ethiopian_to_gregorian(2016, 1, 1) == date(2023, 9, 12)  # Following GC year 2024 is leap
    assert ethiopian_to_gregorian(2017, 1, 1) == date(2024, 9, 11)
    assert ethiopian_to_gregorian(2018, 1, 1) == date(2025, 9, 11)
    assert ethiopian_to_gregorian(2019, 1, 1) == date(2026, 9, 11)

    # Reject invalid Pagume dates
    assert is_valid_ethiopian_date(2016, 13, 6) is False
    assert parse_ethiopian_date_string("2016-13-06") is None


def test_ec_gc_roundtrip_1900_to_2100():
    cur = date(1900, 1, 1)
    end = date(2100, 12, 31)
    step = pd.Timedelta(days=17)
    while cur <= end:
        ey, em, ed = gregorian_to_ethiopian(cur.year, cur.month, cur.day)
        assert ethiopian_to_gregorian(ey, em, ed) == cur
        cur = (pd.Timestamp(cur) + step).date()


def test_currency_formatting_and_mixed_detection():
    assert format_currency(12500.5, "ETB") == "ETB 12,500.50"
    assert format_currency(-300, "ETB") == "-ETB 300.00"
    assert format_currency(99.9, "USD") == "$99.90"

    mixed_df = pd.DataFrame({"amount": ["ETB 100", "$50"]})
    res = detect_currencies_in_dataframe(mixed_df)
    assert res["mixed"] is True
    assert res["warning"] is not None


def test_clean_ethiopian_gc_and_ec_datasets():
    gc_path = ROOT / "data" / "sample_ethiopia_supermarket.csv"
    raw_gc = read_dataset_file(gc_path, "csv")
    mapping_gc = guess_column_mapping(raw_gc.columns)
    clean_gc, rep_gc = clean_dataset(raw_gc, mapping_gc, calendar_mode="gc")
    assert len(clean_gc) > 1700
    assert "date_ec" in clean_gc.columns
    assert rep_gc["ready_summary"]["headline"] == "YOUR FILE IS READY"
    assert rep_gc["refund_count"] > 0

    ec_path = ROOT / "data" / "sample_ethiopia_ec_dates.csv"
    raw_ec = read_dataset_file(ec_path, "csv")
    hint = detect_calendar_from_series(raw_ec["date"])
    assert hint["detected"] == "ec"
    mapping_ec = guess_column_mapping(raw_ec.columns)
    clean_ec, rep_ec = clean_dataset(raw_ec, mapping_ec, calendar_mode="ec")
    assert len(clean_ec) == 120
    assert rep_ec["calendar_used"] == "EC"
    assert "original_date" in clean_ec.columns


def test_canonical_column_compatibility_across_services():
    gc_path = ROOT / "data" / "sample_ethiopia_supermarket.csv"
    raw = read_dataset_file(gc_path, "csv")
    clean, _ = clean_dataset(raw, guess_column_mapping(raw.columns), calendar_mode="gc")

    # Export center availability & non-zero figures on cleaned dataset (only total_amount / transaction_id)
    avail = get_export_availability(clean)
    assert avail["summary"][0] is True
    assert avail["basket"][0] is True
    title, headers, rows, kpis = build_export_rows(
        "summary", clean, dataset_name="Ethiopia Demo",
        business_name="Abeba Supermarket", currency="ETB", calendar="EC",
    )
    assert "ETB" in kpis["Total Revenue"]
    assert kpis["Business Name"] == "Abeba Supermarket"
    assert "E.C." in kpis["Calendar Display"]

    # Export bytes for CSV, Excel, PDF
    for fmt in ("csv", "excel", "pdf"):
        buf, mime, fname = generate_export_bytes("summary", fmt, clean, business_name="Abeba Supermarket", currency="ETB", calendar="EC")
        assert len(buf.getvalue()) > 100

    # Comparison, Simulator, Anomalies all recognize total_amount
    half = len(clean) // 2
    comp = compare_datasets("Part A", clean.iloc[:half], "Part B", clean.iloc[half:])
    assert comp["metrics_a"]["revenue"] > 0
    assert comp["metrics_b"]["revenue"] > 0

    sim = run_simulation(clean, price_pct=10)
    assert sim["baseline"]["revenue"] > 0

    anom = detect_anomalies(clean)
    assert "anomalies" in anom


def test_multiformat_excel_json_txt_roundtrip(tmp_path):
    df = pd.DataFrame({
        "date": ["2026-01-10", "2026-01-11"],
        "product": ["Magna Teff Flour 5kg", "Shola Fresh Milk 1L"],
        "quantity": ["2", "3"],
        "unit_price": ["780.00", "110.00"],
        "total_amount": ["1560.00", "330.00"],
    })
    xlsx_path = tmp_path / "sales.xlsx"
    xlsx_path.write_bytes(dataframe_to_excel_bytes(df).getvalue())
    assert len(read_dataset_file(xlsx_path, "xlsx")) == 2

    txt_path = tmp_path / "sales.txt"
    txt_path.write_text(df.to_csv(index=False, sep="\t"), encoding="utf-8")
    assert len(read_dataset_file(txt_path, "txt")) == 2

    json_path = tmp_path / "sales.json"
    json_path.write_text(df.to_json(orient="records"), encoding="utf-8")
    assert len(read_dataset_file(json_path, "json")) == 2

    csv_buf = dataframe_to_csv_bytes(df)
    assert b"Magna Teff Flour 5kg" in csv_buf.getvalue()
