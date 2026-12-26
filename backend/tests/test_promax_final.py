"""Comprehensive automated tests for MarketMind ProMax Final upgrades."""
import json
from pathlib import Path

import pandas as pd

from app.services.data_cleaner import clean_dataset
from app.services.data_loader import guess_column_mapping, read_dataset_file
from app.services.inventory_analyzer import analyze_inventory
from app.services.market_basket import analyze_market_basket
from app.services.profitability_analyzer import analyze_profitability
from app.services.report_exporter import build_excel_report, build_pdf_report
import runall


def test_clean_dataset_accepts_4_positional_args():
    raw = pd.DataFrame({
        "InvoiceNo": ["T1", "T2"],
        "InvoiceDate": ["31/01/2025", "01/02/2025"],
        "CustomerID": ["C1", "C2"],
        "Description": ["Bread", "Milk"],
        "Quantity": ["2", "-1"],
        "UnitPrice": ["50", "40"],
        "TotalAmount": ["100", "-40"],
    })
    mapping = guess_column_mapping(list(raw.columns))
    clean, report = clean_dataset(raw, mapping, 20, True)
    assert len(clean) == 2
    assert report["refund_count"] == 1
    assert report["date_mode"] == "day_first"
    assert str(clean["date"].iloc[0].date()) == "2025-01-31"


def test_csv_delimiter_detection(tmp_path):
    for sep, name in ((";", "semi.csv"), ("\t", "tab.csv"), ("|", "pipe.csv"), (",", "comma.csv")):
        p = tmp_path / name
        p.write_text(f"Transaction ID{sep}Product{sep}Date{sep}Total Amount\nT1{sep}Milk{sep}2025-01-01{sep}100\n", encoding="utf-8")
        df = read_dataset_file(p, "csv")
        assert df.shape == (1, 4)
        assert "Product" in df.columns


def test_sample_dataset_and_inventory_separate():
    root = Path(__file__).resolve().parent.parent
    sample_sales = root / "data" / "sample_data.csv"
    sample_inv = root / "data" / "sample_inventory.csv"
    assert sample_sales.exists()
    assert sample_inv.exists()

    raw = read_dataset_file(sample_sales, "csv")
    mapping = guess_column_mapping(list(raw.columns))
    clean, report = clean_dataset(raw, mapping, 20, None)
    assert report["rows_final"] > 13000
    assert report["refund_count"] > 0
    assert "unit_cost" in clean.columns

    prof = analyze_profitability(clean)
    assert prof["status"] == "ok" and prof["total_profit"] > 0

    mb = analyze_market_basket(clean, min_support=0.01, min_confidence=0.10)
    assert mb["status"] == "ok" and len(mb["rules"]) >= 5

    inv = analyze_inventory(clean)
    assert inv["status"] == "ok"


def test_runall_diagnostics_and_port_helper():
    assert runall.check_python_version() is True
    assert runall.check_required_files() is True
    assert runall.find_available_port("127.0.0.1", 59990, attempts=3) is not None


def test_i18n_all_four_locales_match():
    loc_dir = Path(__file__).resolve().parent.parent / "app" / "i18n" / "locales"
    en = set(json.loads((loc_dir / "en.json").read_text(encoding="utf-8")).keys())
    for lang in ("am", "ar", "om"):
        other = set(json.loads((loc_dir / f"{lang}.json").read_text(encoding="utf-8")).keys())
        assert en == other, f"Locale key mismatch in {lang}.json"


def test_exports_produce_real_xlsx_and_pdf():
    kpis = {"Total Revenue": "1,000.00", "Transactions": "10"}
    xlsx = build_excel_report("sample_data.csv", kpis)
    pdf = build_pdf_report("Executive Report", "sample_data.csv", kpis)
    assert xlsx.getvalue()[:2] == b"PK"
    assert pdf.getvalue()[:4] == b"%PDF"
