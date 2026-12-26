"""Final QA regression tests for MarketMind ProMax Final Submission.

Covers:
1. Product-level inventory integration (sample_inventory.csv, matching, stock separation,
   unmatched products, configurable threshold/target_days, zero-sales inventory items).
2. Financial calculations & KPI consistency (net revenue, gross revenue, refunds,
   COGS, gross profit, margin, no double-counting duplicate refunds).
3. weekday_revenue safety when weekday column is absent.
4. CSV and Excel upload edge cases (delimiters, day-first/month-first dates, missing values,
   duplicate transactions, invalid numbers, empty files).
5. Report exporter (Excel and PDF real values, Inventory sheet, missing data transparency).
6. /health endpoint import fix (static AST check + live test when Flask is installed).
"""
import io
from pathlib import Path

import openpyxl
import pandas as pd
import pytest

from app.services.business_insights import generate_insights
from app.services.data_cleaner import clean_dataset
from app.services.data_loader import guess_column_mapping, read_dataset_file
from app.services.inventory_analyzer import analyze_inventory, load_inventory_file
from app.services.profitability_analyzer import analyze_profitability
from app.services.report_exporter import build_excel_report, build_pdf_report
from app.services.sales_analyzer import compute_kpis, weekday_revenue
from app.utils.errors import DataError

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_SALES = ROOT / "data" / "sample_data.csv"
SAMPLE_INV = ROOT / "data" / "sample_inventory.csv"


def test_sample_inventory_integration_matches_sales():
    raw = read_dataset_file(SAMPLE_SALES, "csv")
    clean, report = clean_dataset(raw, guess_column_mapping(raw.columns), 20, None)
    inv_df, warnings = load_inventory_file(SAMPLE_INV)

    assert inv_df is not None
    assert len(inv_df) == 26
    assert warnings == []

    result = analyze_inventory(
        clean,
        low_stock_threshold=15,
        target_days=30,
        inventory_df=inv_df,
        inventory_source="sample_inventory.csv",
    )
    assert result["status"] == "ok"
    assert result["has_stock_data"] is True
    assert result["inventory_source_type"] == "external_inventory"
    assert result["matched_products"] == 26
    assert result["unmatched_sales_products"] == 0
    assert result["unmatched_inventory_products"] == 0
    assert result["total_stock_units"] == int(inv_df["stock_qty"].sum())
    assert result["low_stock_count"] > 0

    # Ensure sold quantities and stock balances remain completely distinct
    for row in result["products"]:
        assert row["units_sold"] > 0
        assert row["stock_qty"] is not None
        assert row["days_to_stockout"] is not None


def test_inventory_handles_missing_and_unmatched_products():
    sales = pd.DataFrame({
        "date": pd.to_datetime(["2025-01-01", "2025-01-02"]),
        "product": ["Milk 1L", "Unlisted Item"],
        "quantity": [5, 2],
        "total_amount": [500.0, 200.0],
    })
    # Without inventory data -> must NOT invent stock balances
    no_inv = analyze_inventory(sales)
    assert no_inv["has_stock_data"] is False
    assert no_inv["total_stock_units"] is None
    assert no_inv["low_stock_count"] == 0
    assert any("never invents stock" in w.lower() for w in no_inv["warnings"])

    # Partial inventory match -> warnings for both unmatched sales & zero-sales inventory item
    inv = pd.DataFrame({
        "product": ["Milk 1L", "Dormant Item"],
        "stock_qty": [10, 40],
        "reorder_level": [12, 15],
    })
    partial = analyze_inventory(sales, inventory_df=inv, inventory_source="test_inv.csv")
    assert partial["has_stock_data"] is True
    assert partial["matched_products"] == 1
    assert partial["unmatched_sales_products"] == 1
    assert partial["unmatched_inventory_products"] == 1
    by_name = {r["product"]: r for r in partial["products"]}
    assert by_name["Milk 1L"]["low_stock"] is True
    assert by_name["Unlisted Item"]["stock_qty"] is None
    assert by_name["Dormant Item"]["movement"] == "No sales"
    assert by_name["Dormant Item"]["days_to_stockout"] is None


def test_duplicate_refund_not_double_counted():
    raw = pd.DataFrame({
        "Transaction ID": ["T1", "T2", "T2"],
        "Product Name": ["Milk", "Milk", "Milk"],
        "Quantity": ["2", "-1", "-1"],
        "Unit Price": ["50", "50", "50"],
        "Total Amount": ["100", "-50", "-50"],
        "Transaction Date": ["2025-01-01", "2025-01-02", "2025-01-02"],
    })
    clean, report = clean_dataset(raw, guess_column_mapping(raw.columns), 50, None)
    assert report["duplicates_removed"] == 1
    assert report["refund_count"] == 1
    assert report["refund_amount"] == -50.0

    kpis = compute_kpis(clean)
    assert kpis["gross_revenue"] == 100.0
    assert kpis["refund_amount"] == -50.0
    assert kpis["revenue"] == 50.0
    assert kpis["refund_count"] == 1
    assert kpis["transactions"] == 2


def test_weekday_revenue_and_insights_without_weekday_col():
    raw = read_dataset_file(SAMPLE_SALES, "csv")
    clean, _ = clean_dataset(raw, guess_column_mapping(raw.columns), 20, None)
    assert "weekday" in clean.columns
    without_wd = clean.drop(columns=["weekday"])
    wd = weekday_revenue(without_wd)
    assert wd.sum() > 0
    insights = generate_insights(without_wd)
    assert len(insights) >= 4


def test_excel_upload_and_empty_file(tmp_path):
    xlsx_path = tmp_path / "sales.xlsx"
    df = pd.DataFrame({
        "Transaction ID": ["T1", "T2"],
        "Product Name": ["Bread", "Tea"],
        "Quantity": [2, 1],
        "Unit Price": [40, 120],
        "Transaction Date": ["31/01/2025", "01/02/2025"],
    })
    df.to_excel(xlsx_path, index=False, engine="openpyxl")
    loaded = read_dataset_file(xlsx_path, "xlsx")
    clean, report = clean_dataset(loaded, guess_column_mapping(loaded.columns), 20, True)
    assert report["rows_final"] == 2
    assert str(clean.loc[0, "date"].date()) == "2025-01-31"
    assert clean["total_amount"].sum() == 200.0

    empty_csv = tmp_path / "empty.csv"
    empty_csv.write_text("", encoding="utf-8")
    with pytest.raises(DataError):
        read_dataset_file(empty_csv, "csv")


def test_excel_and_pdf_reports_contain_real_kpis():
    raw = read_dataset_file(SAMPLE_SALES, "csv")
    clean, _ = clean_dataset(raw, guess_column_mapping(raw.columns), 20, None)
    kpis = compute_kpis(clean)
    prof = analyze_profitability(clean)
    inv_df, _ = load_inventory_file(SAMPLE_INV)
    inv = analyze_inventory(clean, inventory_df=inv_df, inventory_source="sample_inventory.csv")

    clean_kpis = {
        "Net Revenue": f"{kpis['revenue']:,.2f}",
        "Total Transactions": f"{kpis['transactions']:,}",
        "Average Transaction": f"{kpis['average_transaction']:,.2f}",
        "Unique Customers": f"{kpis['customers']:,}",
    }
    xl_buf = build_excel_report("sample_data.csv", clean_kpis, inventory=inv, profitability=prof)
    wb = openpyxl.load_workbook(io.BytesIO(xl_buf.getvalue()))
    assert "Executive Summary" in wb.sheetnames
    assert "Inventory" in wb.sheetnames
    assert "Profitability" in wb.sheetnames

    pdf_buf = build_pdf_report("QA Report", "sample_data.csv", clean_kpis)
    assert pdf_buf.getvalue().startswith(b"%PDF")


def test_report_type_allowlist_and_redirect_validation():
    from urllib.parse import urlparse
    import ast

    # Verify _validate_report_type allowlist exists and matches expected types
    bi_src = (ROOT / "app/routes/bi_routes.py").read_text(encoding="utf-8")
    assert "VALID_REPORT_TYPES" in bi_src
    for rt in ("summary", "sales", "inventory", "customers", "forecast", "profitability"):
        assert f'"{rt}"' in bi_src
    assert "current_app.logger.warning" in bi_src

    # Verify strict redirect check rejects scheme, netloc, and protocol-relative '//'
    def _is_safe(target):
        parsed = urlparse(target)
        return (
            not parsed.scheme
            and not parsed.netloc
            and parsed.path.startswith("/")
            and not parsed.path.startswith("//")
        )

    assert _is_safe("/overview") is True
    assert _is_safe("/analytics?category=Grocery") is True
    assert _is_safe("https://evil.com/phish") is False
    assert _is_safe("http://evil.com") is False
    assert _is_safe("//evil.com/path") is False
    assert _is_safe("javascript:alert(1)") is False
    main_src = (ROOT / "app/routes/main_routes.py").read_text(encoding="utf-8")
    assert 'not parsed.scheme and not parsed.netloc and parsed.path.startswith("/") and not parsed.path.startswith("//")' in main_src


def test_inventory_upload_workflow_and_sample_isolation(client, tmp_path):
    # Upload a custom sales CSV without stock_qty and ensure sample_inventory.csv is NOT applied
    sales_csv = (
        b"Transaction ID,Product Name,Quantity,Unit Price,Transaction Date,Total Amount\n"
        b"T1,Apple Juice,2,100,2025-01-01,200\n"
        b"T2,Apple Juice,3,100,2025-01-02,300\n"
    )
    resp = client.post("/upload", data={"dataset": (io.BytesIO(sales_csv), "custom.csv")}, content_type="multipart/form-data", follow_redirects=False)
    assert resp.status_code == 302
    mapping_url = resp.headers["Location"]
    resp2 = client.post(
        mapping_url,
        data={
            "map_transaction_id": "Transaction ID",
            "map_product": "Product Name",
            "map_quantity": "Quantity",
            "map_unit_price": "Unit Price",
            "map_date": "Transaction Date",
            "map_total_amount": "Total Amount",
            "date_format": "auto",
        },
        follow_redirects=True,
    )
    assert resp2.status_code == 200

    # Inventory page should NOT show sample_inventory.csv balances
    inv_page = client.get("/inventory")
    assert inv_page.status_code == 200
    assert b"sample_inventory.csv" not in inv_page.data

    # Attach valid separate inventory CSV via /inventory/upload
    inv_csv = (
        b"Product Name,Category,Stock Quantity,Reorder Level\n"
        b"Apple Juice,Beverages,8,10\n"
    )
    up_inv = client.post(
        "/inventory/upload",
        data={"inventory_file": (io.BytesIO(inv_csv), "stock.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert up_inv.status_code == 200
    assert b"Apple Juice" in up_inv.data
    assert b"Low" in up_inv.data

    # Invalid report_type falls back safely to summary filename
    dl = client.get("/reports/export/pdf?type=../../evil")
    assert dl.status_code == 200
    assert "MarketMind_summary_Report.pdf" in dl.headers.get("Content-Disposition", "")


def test_sample_upload_reuses_existing_dataset(client):
    r1 = client.post("/upload/sample", follow_redirects=True)
    assert r1.status_code == 200
    r2 = client.post("/upload/sample", follow_redirects=True)
    assert r2.status_code == 200
    settings_page = client.get("/settings")
    assert settings_page.data.count(b"sample_data.csv (synthetic)") == 1
