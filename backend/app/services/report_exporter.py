"""Professional Excel (.xlsx) and PDF (.pdf) business report exporter.

Uses openpyxl for styled Excel workbooks and reportlab for clean standalone PDFs
(zero external browser dependency on Windows/Linux/macOS).
"""
from datetime import datetime
from io import BytesIO

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

EMERALD_HEX = "065F46"
NAVY_HEX = "0F172A"
SURFACE_HEX = "ECFDF5"


def _write_excel_sheet(wb, title, headers, rows):
    ws = wb.create_sheet(title=title[:31])
    header_fill = PatternFill(start_color=EMERALD_HEX, end_color=EMERALD_HEX, fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=10)

    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="left", vertical="center")

    for r in rows:
        ws.append(list(r))

    # Clean auto-fit column widths
    for col_idx, col_cells in enumerate(ws.columns, start=1):
        max_len = max((len(str(c.value or "")) for c in col_cells), default=10)
        ws.column_dimensions[ws.cell(row=1, column=col_idx).column_letter].width = min(42, max(12, max_len + 3))
    return ws


def build_excel_report(dataset_name, kpis, top_products=None, top_categories=None,
                       segmentation=None, forecast=None, inventory=None, profitability=None):
    """Return an in-memory BytesIO containing a multi-sheet styled Excel workbook."""
    wb = Workbook()
    # Summary sheet
    ws = wb.active
    ws.title = "Executive Summary"
    ws.append(["MarketMind — Business Performance Report"])
    ws["A1"].font = Font(size=14, bold=True, color=EMERALD_HEX)
    ws.append(["Dataset", dataset_name])
    ws.append(["Generated", datetime.now().strftime("%Y-%m-%d %H:%M")])
    ws.append([])
    ws.append(["Metric", "Value"])
    ws["A5"].fill = PatternFill(start_color=EMERALD_HEX, end_color=EMERALD_HEX, fill_type="solid")
    ws["B5"].fill = PatternFill(start_color=EMERALD_HEX, end_color=EMERALD_HEX, fill_type="solid")
    ws["A5"].font = Font(color="FFFFFF", bold=True)
    ws["B5"].font = Font(color="FFFFFF", bold=True)

    for label, val in (kpis or {}).items():
        ws.append([str(label), val])
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 24

    if top_categories is not None and len(top_categories) > 0:
        _write_excel_sheet(
            wb, "Top Categories", ["Category", "Total Revenue"],
            [(str(k), round(float(v), 2)) for k, v in top_categories.items()],
        )

    if top_products is not None and len(top_products) > 0:
        _write_excel_sheet(
            wb, "Top Products", ["Product", "Total Revenue"],
            [(str(k), round(float(v), 2)) for k, v in top_products.items()],
        )

    if segmentation and segmentation.get("summary") is not None:
        summary_df = segmentation["summary"]
        if isinstance(summary_df, pd.DataFrame) and not summary_df.empty:
            cols = [c for c in ["segment", "customers", "share_pct", "avg_recency", "avg_frequency", "avg_monetary", "revenue_share_pct"] if c in summary_df.columns]
            rows = summary_df[cols].values.tolist()
            _write_excel_sheet(wb, "Customer Segments", [c.replace("_", " ").title() for c in cols], rows)

    if forecast and forecast.get("status") == "ok":
        fc_df = forecast.get("forecast")
        if isinstance(fc_df, pd.DataFrame) and not fc_df.empty:
            rows = [
                [str(r["period_start"])[:10], round(float(r["forecast"]), 2), round(float(r["lower"]), 2), round(float(r["upper"]), 2)]
                for _, r in fc_df.iterrows()
            ]
            _write_excel_sheet(wb, "Sales Forecast", ["Period Start", "Forecast", "Lower Bound", "Upper Bound"], rows)

    if inventory and inventory.get("status") == "ok":
        inv_rows = [
            [p["product"], round(float(p["units_sold"]), 1), p["daily_velocity"], p["movement"], p.get("stock_qty"), p.get("days_to_stockout"), p.get("reorder_qty")]
            for p in inventory.get("products", [])[:50]
        ]
        _write_excel_sheet(
            wb, "Inventory", ["Product", "Units Sold", "Daily Velocity", "Movement", "Stock Qty", "Days Left", "Reorder Qty"], inv_rows
        )

    if profitability and profitability.get("status") == "ok":
        prof_rows = [
            [p["product"], round(float(p["revenue"]), 2), round(float(p["cost"]), 2), round(float(p["profit"]), 2), p["margin_pct"]]
            for p in profitability.get("top_products", [])
        ]
        _write_excel_sheet(wb, "Profitability", ["Product", "Revenue", "Cost", "Profit", "Margin %"], prof_rows)

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def build_pdf_report(title, dataset_name, kpis, sections=None):
    """Return an in-memory BytesIO containing a clean ReportLab PDF business report."""
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=18 * mm, bottomMargin=18 * mm,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "MMTitle", parent=styles["Title"],
        textColor=colors.HexColor(f"#{EMERALD_HEX}"),
        fontSize=20, leading=24, spaceAfter=4, alignment=0,
    )
    sub_style = ParagraphStyle(
        "MMSub", parent=styles["Normal"],
        textColor=colors.HexColor("#475569"), fontSize=10, spaceAfter=12,
    )
    h2_style = ParagraphStyle(
        "MMH2", parent=styles["Heading2"],
        textColor=colors.HexColor(f"#{NAVY_HEX}"),
        fontSize=13, spaceBefore=14, spaceAfter=6,
    )

    story = [
        Paragraph(f"MarketMind &mdash; {title}", title_style),
        Paragraph(f"Dataset: <b>{dataset_name}</b> &nbsp;|&nbsp; Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')} &nbsp;|&nbsp; YH Retail Intelligence", sub_style),
    ]

    if kpis:
        kpi_rows = [["Metric", "Value"]] + [[str(k), str(v)] for k, v in kpis.items()]
        t = Table(kpi_rows, colWidths=[85 * mm, 85 * mm])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(f"#{EMERALD_HEX}")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 10),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor(f"#{SURFACE_HEX}")]),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
            ("PADDING", (0, 0), (-1, -1), 6),
        ]))
        story.append(Paragraph("Key Performance Indicators", h2_style))
        story.append(t)
        story.append(Spacer(1, 8))

    for sec_title, headers, rows in (sections or []):
        if not rows:
            continue
        story.append(Paragraph(sec_title, h2_style))
        data = [headers] + [[str(c) for c in r] for r in rows]
        col_w = (170 * mm) / max(1, len(headers))
        t = Table(data, colWidths=[col_w] * len(headers))
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(f"#{NAVY_HEX}")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
            ("PADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(t)
        story.append(Spacer(1, 8))

    doc.build(story)
    buf.seek(0)
    return buf
