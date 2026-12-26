"""Reports & Downloads service — unified PDF, Excel (.xlsx), and CSV report builder.

Ethiopian Production Readiness upgrades:
- Normalizes cleaned columns (`total_amount` -> `revenue`, `transaction_id` -> `invoice_id`).
- Includes Business Name, Dataset Name, Reporting Period (G.C. & E.C.), Currency (ETB default),
  Executive Summary, Findings, Problems Identified, Practical Recommendations,
  Analytical Limitations, and Generation Timestamp (Africa/Addis_Ababa).
"""
from collections import Counter
import csv
import io
from itertools import combinations

import pandas as pd

from app.services.anomaly_detection import detect_anomalies
from app.services.data_quality import analyze_data_quality
from app.services.profitability_analyzer import analyze_profitability
from app.services.report_exporter import build_excel_report, build_pdf_report
from app.services.sales_analyzer import compute_kpis
from app.utils.currency import (
    DEFAULT_CURRENCY,
    format_addis_timestamp,
    format_currency,
    normalize_currency_code,
)
from app.utils.ethiopian_calendar import format_display_date, format_ec_date
from app.utils.helpers import format_number

EXPORT_TYPES = {
    "summary": "Sales Summary",
    "daily": "Daily Sales Report",
    "monthly": "Monthly Sales Report",
    "products": "Product Sales Report",
    "categories": "Category Sales Report",
    "customers": "Customer Grouping Report",
    "customer_purchases": "Customer Purchase Summary",
    "profitability": "Profitability Report",
    "inventory": "Inventory Report",
    "forecast": "Sales Forecast Report",
    "basket": "Items Bought Together Report",
    "dataset_info": "Dataset Information",
    "quality": "Data Quality Report",
    "anomalies": "Unusual Sales Report",
}

EXPORT_GROUPS = [
    ("Sales Reports", [
        ("summary", "Sales Summary", "Download a summary of your total sales, receipts, and average sale."),
        ("daily", "Daily Sales Report", "See total sales and receipt count for each day."),
        ("monthly", "Monthly Sales Report", "Compare sales month by month with percentage changes."),
        ("products", "Product Sales Report", "See your top-selling products ranked by sales and units."),
        ("categories", "Category Sales Report", "See how much each product category contributes to sales."),
    ]),
    ("Customer Reports", [
        ("customers", "Customer Grouping Report", "See groups of customers who shop in similar ways."),
        ("customer_purchases", "Customer Purchase Summary", "List each customer's total spend, visits, and average basket."),
    ]),
    ("Business Reports", [
        ("profitability", "Profitability Report", "Understand how much money remains after your costs."),
        ("inventory", "Inventory Report", "Track how fast products are selling and total units moved."),
        ("forecast", "Sales Forecast Report", "See a simple estimate of how much you might sell next."),
        ("basket", "Items Bought Together Report", "See which products customers often buy in the same basket."),
    ]),
    ("Data Reports", [
        ("dataset_info", "Dataset Information", "Review row counts, columns, date coverage, and missing values."),
        ("quality", "Data Quality Report", "Check whether your uploaded information has problems."),
        ("anomalies", "Unusual Sales Report", "Find unusually high or low sales days worth double-checking."),
    ]),
]


def _norm_cols(df):
    """Ensure canonical alias columns exist without mutating the caller's DataFrame."""
    if df is None or df.empty:
        return df
    out = df
    if "revenue" not in out.columns and "total_amount" in out.columns:
        out = out.copy()
        out["revenue"] = pd.to_numeric(out["total_amount"], errors="coerce")
    if "invoice_id" not in out.columns and "transaction_id" in out.columns:
        if out is df:
            out = out.copy()
        out["invoice_id"] = out["transaction_id"]
    return out


def get_export_availability(df):
    """Return {report_type: (is_available: bool, reason: str)} based on real columns."""
    df = _norm_cols(df)
    cols = set(df.columns) if df is not None else set()
    has_df = df is not None and not df.empty
    has_rev = has_df and "revenue" in cols
    has_date = bool(has_rev and "date" in cols and df["date"].notna().any())
    has_prod = bool(has_rev and "product" in cols and df["product"].notna().any())
    has_cat = bool(has_rev and "category" in cols and df["category"].notna().any())
    has_cust = bool(has_rev and "customer_id" in cols and df["customer_id"].notna().any())
    has_cost = bool(has_rev and "unit_cost" in cols and df["unit_cost"].notna().any())
    has_inv = bool(has_prod and "invoice_id" in cols and df["invoice_id"].notna().any())

    return {
        "summary": (has_rev, "" if has_rev else "Upload a dataset with a total amount column."),
        "daily": (has_date, "" if has_date else "Requires a date column."),
        "monthly": (has_date, "" if has_date else "Requires a date column."),
        "products": (has_prod, "" if has_prod else "Requires a product column."),
        "categories": (has_cat, "" if has_cat else "Requires a category column."),
        "customers": (has_cust, "" if has_cust else "Requires a Customer ID column."),
        "customer_purchases": (has_cust, "" if has_cust else "Requires a Customer ID column."),
        "profitability": (has_cost, "" if has_cost else "Requires a Unit Cost column."),
        "inventory": (has_prod, "" if has_prod else "Requires a product column."),
        "forecast": (has_date, "" if has_date else "Requires a date column."),
        "basket": (has_inv, "" if has_inv else "Requires both Transaction ID and Product columns."),
        "dataset_info": (has_df, "" if has_df else "Upload a dataset first."),
        "quality": (has_df, "" if has_df else "Upload a dataset first."),
        "anomalies": (has_rev, "" if has_rev else "Upload a dataset with a total amount column."),
    }


def _safe_kpis(df):
    try:
        return compute_kpis(df)
    except Exception:
        rev_val = float(df["revenue"].sum()) if df is not None and "revenue" in df.columns else 0.0
        tx_val = int(len(df)) if df is not None else 0
        return {"revenue": rev_val, "transactions": tx_val, "average_transaction": rev_val / tx_val if tx_val else 0.0}


def _reporting_period(df, calendar="GC"):
    if df is None or df.empty or "date" not in df.columns:
        return "Not available"
    dates = pd.to_datetime(df["date"], errors="coerce").dropna()
    if dates.empty:
        return "Not available"
    d_min, d_max = dates.min(), dates.max()
    gc_range = f"{d_min.strftime('%Y-%m-%d')} to {d_max.strftime('%Y-%m-%d')} G.C."
    ec_range = f"{format_ec_date(d_min)} to {format_ec_date(d_max)}"
    return f"{ec_range} ({gc_range})" if str(calendar).upper() == "EC" else f"{gc_range} ({ec_range})"


def _build_narrative(df, kpis_raw, currency_code, quality_score):
    """Return plain-language executive summary, findings, problems, recommendations, and limitations."""
    rev = float(kpis_raw.get("revenue", 0.0))
    tx = int(kpis_raw.get("transactions", 0))
    avg_tx = float(kpis_raw.get("average_transaction", 0.0))

    exec_summary = (
        f"This report covers {tx:,} transactions totaling {format_currency(rev, currency_code)}, "
        f"with an average basket size of {format_currency(avg_tx, currency_code)}."
    )
    findings = [exec_summary]
    problems = []
    recommendations = []

    if df is not None and not df.empty and "product" in df.columns and "revenue" in df.columns:
        prod_sales = df.groupby("product")["revenue"].sum().sort_values(ascending=False)
        if not prod_sales.empty:
            top_name = str(prod_sales.index[0])
            top_val = float(prod_sales.iloc[0])
            findings.append(f"Top-selling product: {top_name} ({format_currency(top_val, currency_code)}).")
            recommendations.append(f"Keep {top_name} consistently in stock to avoid lost daily sales.")

    if quality_score is not None:
        if quality_score < 75:
            problems.append(f"Data quality score is {quality_score:.0f}/100 — review missing values or inconsistent entries.")
            recommendations.append("Check the Data Quality page and fix repeated missing values before making big buying decisions.")
        else:
            findings.append(f"Data quality score is {quality_score:.0f}/100 (reliable for everyday business tracking).")

    if df is not None and "is_refund" in df.columns:
        refunds = int(df["is_refund"].sum())
        if refunds > 0:
            problems.append(f"{refunds:,} refund/return rows were included and clearly flagged.")

    if not problems:
        problems.append("No critical data problems detected in the uploaded columns.")
    if not recommendations:
        recommendations.append("Continue recording date, product, quantity, price, and cost for every sale.")

    limitations = (
        "Results reflect only the uploaded dataset and selected currency. "
        "Simple averages and historical patterns do not guarantee future sales. "
        "No exchange rates are assumed or applied automatically."
    )
    return {
        "executive_summary": exec_summary,
        "findings": findings,
        "problems": problems,
        "recommendations": recommendations,
        "limitations": limitations,
    }


def build_export_rows(
    report_type,
    df,
    dataset_name="Dataset",
    quality_score=None,
    business_name="MarketMind Business",
    currency=DEFAULT_CURRENCY,
    calendar="GC",
):
    """Return (title, headers, rows, kpis_dict) for any supported report."""
    df = _norm_cols(df)
    currency_code = normalize_currency_code(currency)
    cal = "EC" if str(calendar).upper() == "EC" else "GC"
    title = EXPORT_TYPES.get(report_type, "Sales Summary")
    kpis_raw = _safe_kpis(df)
    period = _reporting_period(df, calendar=cal)

    kpis = {
        "Business Name": business_name or "MarketMind Business",
        "Dataset": dataset_name,
        "Reporting Period": period,
        "Calendar Display": "Ethiopian Calendar (E.C.)" if cal == "EC" else "Gregorian Calendar (G.C.)",
        "Currency": currency_code,
        "Generated": format_addis_timestamp(),
        "Total Revenue": format_currency(kpis_raw.get("revenue", 0.0), currency_code),
        "Transactions": format_number(kpis_raw.get("transactions", 0)),
        "Avg Transaction": format_currency(kpis_raw.get("average_transaction", 0.0), currency_code),
    }
    if quality_score is not None:
        kpis["Data Quality Score"] = f"{float(quality_score):.0f}/100"

    if report_type == "daily":
        tmp = df.copy()
        tmp["_d"] = pd.to_datetime(tmp["date"], errors="coerce")
        grp = tmp.dropna(subset=["_d"]).groupby(tmp["_d"].dt.date).agg(revenue=("revenue", "sum"), orders=("revenue", "count")).sort_index()
        headers = [f"Date ({cal})", f"Sales ({currency_code})", "Transactions"]
        rows = [[format_display_date(d, calendar=cal), round(float(r["revenue"]), 2), int(r["orders"])] for d, r in grp.iterrows()]
        return title, headers, rows, kpis

    if report_type == "monthly":
        tmp = df.copy()
        tmp["_m"] = pd.to_datetime(tmp["date"], errors="coerce").dt.to_period("M")
        grp = tmp.dropna(subset=["_m"]).groupby("_m").agg(revenue=("revenue", "sum"), orders=("revenue", "count")).sort_index()
        headers = ["Month", f"Sales ({currency_code})", "Transactions", "Change (%)"]
        rows, prev = [], None
        for m, r in grp.iterrows():
            val = float(r["revenue"])
            chg = f"{((val - prev) / abs(prev) * 100.0):+.1f}%" if prev and prev != 0 else "-"
            rows.append([str(m), round(val, 2), int(r["orders"]), chg])
            prev = val
        return title, headers, rows, kpis

    if report_type == "categories":
        total = max(1e-9, float(df["revenue"].sum()))
        grp = df.groupby("category")["revenue"].sum().sort_values(ascending=False)
        headers = ["Category", f"Sales ({currency_code})", "Share (%)"]
        rows = [[str(k), round(float(v), 2), round(float(v) / total * 100.0, 1)] for k, v in grp.items()]
        return title, headers, rows, kpis

    if report_type == "customers":
        agg = df.dropna(subset=["customer_id"]).groupby("customer_id").agg(
            spend=("revenue", "sum"), orders=("revenue", "count")
        )
        q75 = float(agg["spend"].quantile(0.75)) if len(agg) >= 4 else float(agg["spend"].median())
        q50 = float(agg["spend"].quantile(0.50)) if len(agg) >= 4 else float(agg["spend"].min())
        agg["tier"] = agg["spend"].apply(lambda s: "High Value" if s >= q75 else ("Regular" if s >= q50 else "Occasional"))
        total = max(1e-9, float(agg["spend"].sum()))
        headers = ["Group", "Customers", f"Total Sales ({currency_code})", "Share (%)", f"Avg Spend ({currency_code})"]
        rows = [
            [str(t), int(len(g)), round(float(g["spend"].sum()), 2), round(float(g["spend"].sum()) / total * 100.0, 1), round(float(g["spend"].mean()), 2)]
            for t, g in agg.groupby("tier")
        ]
        return title, headers, rows, kpis

    if report_type == "customer_purchases":
        agg = df.dropna(subset=["customer_id"]).groupby("customer_id").agg(
            spend=("revenue", "sum"), orders=("revenue", "count"), avg_order=("revenue", "mean")
        ).sort_values("spend", ascending=False).head(100)
        headers = ["Customer ID", f"Total Spend ({currency_code})", "Visits", f"Avg Basket ({currency_code})"]
        rows = [[str(k), round(float(r["spend"]), 2), int(r["orders"]), round(float(r["avg_order"]), 2)] for k, r in agg.iterrows()]
        return title, headers, rows, kpis

    if report_type == "profitability":
        prof = analyze_profitability(df)
        if prof.get("status") != "ok":
            return title, ["Notice"], [[prof.get("message", "Unit cost column required.")]], kpis
        kpis["Total Cost"] = format_currency(prof["total_cost"], currency_code)
        kpis["Gross Profit"] = format_currency(prof["total_profit"], currency_code)
        kpis["Profit Margin"] = f"{prof['margin_pct']}%"
        headers = ["Product", f"Sales ({currency_code})", f"Cost ({currency_code})", f"Profit ({currency_code})", "Margin (%)"]
        rows = [[p["product"], p["revenue"], p["cost"], p["profit"], p["margin_pct"]] for p in prof.get("top_products", [])]
        return title, headers, rows, kpis

    if report_type == "inventory":
        qty_col = "quantity" if "quantity" in df.columns else None
        grp = df.groupby("product").agg(
            revenue=("revenue", "sum"),
            orders=("revenue", "count"),
            units=(qty_col, "sum") if qty_col else ("revenue", "count"),
        ).sort_values("units", ascending=False).head(50)
        headers = ["Product", "Units Sold", "Orders", f"Sales ({currency_code})"]
        rows = [[str(k), round(float(r["units"]), 1), int(r["orders"]), round(float(r["revenue"]), 2)] for k, r in grp.iterrows()]
        return title, headers, rows, kpis

    if report_type == "forecast":
        tmp = df.copy()
        tmp["_d"] = pd.to_datetime(tmp["date"], errors="coerce")
        daily = tmp.dropna(subset=["_d"]).groupby(tmp["_d"].dt.date)["revenue"].sum().sort_index()
        avg_daily = float(daily.mean()) if len(daily) else 0.0
        kpis["Avg Daily Sales"] = format_currency(avg_daily, currency_code)
        headers = ["Future Period", f"Estimated Sales ({currency_code})", "How Calculated"]
        rows = [
            ["Next 7 Days", round(avg_daily * 7.0, 2), f"Daily average ({len(daily)} recorded days)"],
            ["Next 30 Days", round(avg_daily * 30.0, 2), f"Daily average ({len(daily)} recorded days)"],
            ["Next 90 Days", round(avg_daily * 90.0, 2), f"Daily average ({len(daily)} recorded days)"],
        ]
        return title, headers, rows, kpis

    if report_type == "basket":
        pair_counts = Counter()
        for _, grp in df.groupby("invoice_id")["product"]:
            items = sorted({str(x) for x in grp.dropna().unique()})[:12]
            for a, b in combinations(items, 2):
                pair_counts[(a, b)] += 1
        headers = ["Product A", "Product B", "Times Bought Together"]
        rows = [[a, b, c] for (a, b), c in pair_counts.most_common(40)] or [["No pairs found", "-", 0]]
        return title, headers, rows, kpis

    if report_type == "dataset_info":
        kpis["Total Rows"] = format_number(len(df))
        kpis["Total Columns"] = format_number(len(df.columns))
        headers = ["Column", "Data Type", "Filled Rows", "Missing Rows"]
        rows = [[str(c), str(df[c].dtype), int(df[c].notna().sum()), int(df[c].isna().sum())] for c in df.columns]
        return title, headers, rows, kpis

    if report_type == "quality":
        rep = analyze_data_quality(df)
        kpis["Data Quality Score"] = f"{rep['score']}/100 ({rep['grade']})"
        headers = ["Issue Type", "Severity", "Affected Count", "Percent (%)", "Detail"]
        rows = [[i["type"], i["severity"], i["count"], i["pct"], i["detail"]] for i in rep["issues"]] or [["none", "info", 0, 0.0, "No data quality issues detected."]]
        return title, headers, rows, kpis

    if report_type == "anomalies":
        a = detect_anomalies(df, limit=100)
        kpis["Method"] = a["method"]
        kpis["Total Unusual Events"] = format_number(a["summary"]["total"])
        headers = ["Type", "Date", "Target", f"Observed ({currency_code})", f"Expected ({currency_code})", "Deviation (%)", "Severity", "Explanation"]
        rows = [[x["type"], x["date"], x["target"], x["observed"], x["expected"], x["deviation_pct"], x["severity"], x["explanation"]] for x in a["anomalies"]] or [["none", "-", "-", 0, 0, 0, "low", "No unusual sales detected."]]
        return title, headers, rows, kpis

    # summary / products
    headers = ["Product", f"Sales ({currency_code})", "Units Sold"] if "quantity" in df.columns else ["Product", f"Sales ({currency_code})"]
    if "product" in df.columns:
        if "quantity" in df.columns:
            grp = df.groupby("product").agg(revenue=("revenue", "sum"), units=("quantity", "sum")).sort_values("revenue", ascending=False).head(50)
            rows = [[str(k), round(float(r["revenue"]), 2), round(float(r["units"]), 1)] for k, r in grp.iterrows()]
        else:
            grp = df.groupby("product")["revenue"].sum().sort_values(ascending=False).head(50)
            rows = [[str(k), round(float(v), 2)] for k, v in grp.items()]
    else:
        rows = [["No product column", 0.0]]
    return title, headers, rows, kpis


def generate_export_bytes(
    report_type,
    fmt,
    df,
    dataset_name="Dataset",
    quality_score=None,
    business_name="MarketMind Business",
    currency=DEFAULT_CURRENCY,
    calendar="GC",
):
    """Return (BytesIO_buffer, mimetype, filename) for csv, excel, or pdf."""
    norm_df = _norm_cols(df)
    currency_code = normalize_currency_code(currency)
    title, headers, rows, kpis = build_export_rows(
        report_type,
        norm_df,
        dataset_name=dataset_name,
        quality_score=quality_score,
        business_name=business_name,
        currency=currency_code,
        calendar=calendar,
    )
    kpis_raw = _safe_kpis(norm_df)
    narrative = _build_narrative(norm_df, kpis_raw, currency_code, quality_score)
    safe_type = report_type if report_type in EXPORT_TYPES else "summary"

    if fmt == "csv":
        sbuf = io.StringIO()
        writer = csv.writer(sbuf)
        writer.writerow([f"MarketMind — {title}"])
        for k, v in kpis.items():
            writer.writerow([k, v])
        writer.writerow([])
        writer.writerow(["Executive Summary", narrative["executive_summary"]])
        writer.writerow(["Limitations", narrative["limitations"]])
        writer.writerow([])
        writer.writerow(headers)
        writer.writerows(rows)
        bbuf = io.BytesIO(sbuf.getvalue().encode("utf-8-sig"))
        return bbuf, "text/csv; charset=utf-8", f"MarketMind_{safe_type}_Report.csv"

    if fmt == "excel":
        try:
            import openpyxl
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = title[:31]
            ws.append([f"MarketMind — {title}"])
            ws.append([])
            for k, v in kpis.items():
                ws.append([k, v])
            ws.append([])
            ws.append(["Executive Summary", narrative["executive_summary"]])
            ws.append(["Recommendations", " | ".join(narrative["recommendations"])])
            ws.append(["Limitations", narrative["limitations"]])
            ws.append([])
            ws.append(headers)
            for r in rows:
                ws.append(r)
            out = io.BytesIO()
            wb.save(out)
            out.seek(0)
            return out, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", f"MarketMind_{safe_type}_Report.xlsx"
        except Exception:
            buf = build_excel_report(dataset_name, kpis)
            return buf, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", f"MarketMind_{safe_type}_Report.xlsx"

    summary_rows = [
        ["Executive Summary", narrative["executive_summary"]],
        ["Key Findings", " ".join(narrative["findings"])],
        ["Problems Found", " ".join(narrative["problems"])],
        ["Recommendations", " ".join(narrative["recommendations"])],
        ["Limitations", narrative["limitations"]],
    ]
    sections = [
        ("Summary & Practical Guidance", ["Section", "Details"], summary_rows),
        (title, headers, [[str(x) for x in r] for r in rows[:35]]),
    ]
    buf = build_pdf_report(f"MarketMind — {title}", dataset_name, kpis, sections=sections)
    return buf, "application/pdf", f"MarketMind_{safe_type}_Report.pdf"
