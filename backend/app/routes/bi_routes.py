"""Business Intelligence Pro & Brand Identity routes.

Provides:
- /inventory         : Product-level stock tracking, low-stock warnings, velocity & reorder suggestions
- /inventory/upload  : Attach a product-level inventory CSV/Excel file to the active sales dataset
- /profitability     : Profit, margins, revenue vs cost (only when Unit Cost exists)
- /basket            : Market Basket Analysis (Apriori: Support, Confidence, Lift)
- /reports           : Report hub with Excel (.xlsx) and PDF (.pdf) downloads
"""
from pathlib import Path

from flask import Blueprint, current_app, flash, redirect, render_template, request, send_file, url_for

from app.i18n import translate
from app.models import database_models
from app.services.inventory_analyzer import analyze_inventory, load_inventory_file
from app.services.market_basket import analyze_market_basket
from app.services.profitability_analyzer import analyze_profitability
from app.services.report_exporter import build_excel_report, build_pdf_report
from app.services.sales_analyzer import compute_kpis, top_items
from app.utils.auth import get_current_customer, require_customer
from app.utils.errors import DataError
from app.utils.helpers import format_money, format_number, get_active_data, new_stored_name
from app.utils.validators import get_extension, is_allowed_extension, validate_saved_file

bp = Blueprint("bi", __name__)

VALID_REPORT_TYPES = {"summary", "sales", "inventory", "customers", "forecast", "profitability"}


def _need_dataset():
    flash(translate("flash.upload_first"), "info")
    return redirect(url_for("upload.upload_page"))


def _validate_report_type(raw_type):
    """Allowlist report_type so download filenames and section filters stay safe."""
    value = (raw_type or "summary").strip().lower()
    return value if value in VALID_REPORT_TYPES else "summary"


def _inventory_setting_key(dataset_id, owner_id=None):
    if owner_id is not None:
        return f"inventory_file_{owner_id}_{dataset_id}"
    return f"inventory_file_{dataset_id}"


def _resolve_inventory_for_dataset(dataset, df):
    """Return (inventory_df, inventory_source_label, warnings).

    Precedence:
    1. A separate product-level inventory file uploaded via /inventory/upload for this dataset.
    2. An inline 'stock_qty' column mapped inside the sales dataset.
    3. data/sample_inventory.csv ONLY when the active dataset is the built-in sample dataset.
       Never applies sample_inventory.csv to an unrelated user-uploaded sales dataset.
    """
    if dataset:
        saved_name = database_models.get_setting(_inventory_setting_key(dataset["id"], dataset.get("owner_id")))
        if saved_name:
            inv_path = Path(current_app.config["UPLOAD_FOLDER"]) / saved_name
            if inv_path.exists():
                inv_df, inv_warnings = load_inventory_file(inv_path)
                if inv_df is not None:
                    return inv_df, f"Uploaded inventory ({saved_name})", inv_warnings
                return None, None, inv_warnings

    if "stock_qty" in df.columns and df["stock_qty"].notna().any():
        return None, "Stock Quantity column in sales dataset", []

    if dataset and dataset.get("is_sample"):
        inv_path = current_app.config.get("SAMPLE_INVENTORY_PATH")
        if inv_path:
            inv_df, inv_warnings = load_inventory_file(inv_path)
            if inv_df is not None:
                return inv_df, "sample_inventory.csv (product-level snapshot)", inv_warnings
            return None, None, inv_warnings

    return None, None, []


# ---------- Inventory Management ----------

@bp.get("/inventory")
@require_customer
def inventory():
    dataset, df = get_active_data()
    if not dataset:
        return _need_dataset()

    use_custom_threshold = "threshold" in request.args and request.args.get("threshold", "").strip() != ""
    try:
        threshold = max(1, min(1000, int(request.args.get("threshold", "15"))))
    except ValueError:
        threshold = 15
        use_custom_threshold = False

    try:
        target_days = max(7, min(180, int(request.args.get("target_days", "30"))))
    except ValueError:
        target_days = 30

    inv_df, inv_source, inv_warnings = _resolve_inventory_for_dataset(dataset, df)
    result = analyze_inventory(
        df,
        low_stock_threshold=threshold,
        target_days=target_days,
        inventory_df=inv_df,
        inventory_source=inv_source,
        use_custom_threshold=use_custom_threshold,
    )
    if inv_warnings and result.get("status") == "ok":
        result["warnings"] = list(inv_warnings) + list(result.get("warnings", []))
    return render_template("inventory.html", dataset=dataset, result=result)


@bp.post("/inventory/upload")
@require_customer
def upload_inventory():
    """Attach a product-level inventory CSV/Excel file to the active sales dataset."""
    dataset, _df = get_active_data()
    if not dataset:
        return _need_dataset()

    file = request.files.get("inventory_file")
    if file is None or not file.filename:
        flash(translate("flash.inventory_choose_file"), "error")
        return redirect(url_for("bi.inventory"))

    if not is_allowed_extension(file.filename, current_app.config["ALLOWED_EXTENSIONS"]):
        flash(translate("flash.only_csv_xlsx"), "error")
        return redirect(url_for("bi.inventory"))

    extension = get_extension(file.filename)
    stored_name = new_stored_name(extension)
    upload_folder = Path(current_app.config["UPLOAD_FOLDER"])
    upload_folder.mkdir(parents=True, exist_ok=True)
    path = upload_folder / stored_name
    file.save(path)

    try:
        validate_saved_file(path, extension)
    except DataError as error:
        path.unlink(missing_ok=True)
        flash(str(error), "error")
        return redirect(url_for("bi.inventory"))

    inv_df, inv_warnings = load_inventory_file(path)
    if inv_df is None:
        path.unlink(missing_ok=True)
        flash(inv_warnings[0] if inv_warnings else "Invalid inventory file.", "error")
        return redirect(url_for("bi.inventory"))

    # Remove previously attached inventory file for this dataset (if any)
    setting_key = _inventory_setting_key(dataset["id"], dataset.get("owner_id"))
    old_name = database_models.get_setting(setting_key)
    if old_name and old_name != stored_name:
        (upload_folder / old_name).unlink(missing_ok=True)

    database_models.set_setting(setting_key, stored_name)
    if dataset.get("owner_id") is not None:
        database_models.record_inventory_upload(
            customer_id=dataset["owner_id"],
            dataset_id=dataset["id"],
            original_filename=file.filename,
            stored_filename=stored_name,
            row_count=len(inv_df),
            validation_status="valid",
            metadata={"warnings": inv_warnings},
        )
    for w in inv_warnings:
        flash(w, "info")
    flash(translate("flash.inventory_uploaded", count=len(inv_df)), "success")
    return redirect(url_for("bi.inventory"))


# ---------- Profitability Analysis ----------

@bp.get("/profitability")
@require_customer
def profitability():
    dataset, df = get_active_data()
    if not dataset:
        return _need_dataset()
    result = analyze_profitability(df)
    return render_template("profitability.html", dataset=dataset, result=result)


# ---------- Market Basket Analysis (Apriori) ----------

@bp.get("/basket")
@require_customer
def basket():
    dataset, df = get_active_data()
    if not dataset:
        return _need_dataset()
    try:
        min_support = max(0.005, min(0.5, float(request.args.get("min_support", "0.01"))))
    except ValueError:
        min_support = 0.01
    try:
        min_confidence = max(0.05, min(0.95, float(request.args.get("min_confidence", "0.15"))))
    except ValueError:
        min_confidence = 0.15
    result = analyze_market_basket(df, min_support=min_support, min_confidence=min_confidence)
    return render_template("basket.html", dataset=dataset, result=result)


# ---------- Exportable Business Reports ----------

@bp.get("/reports")
@require_customer
def reports():
    dataset, _df = get_active_data()
    if not dataset:
        return _need_dataset()
    return render_template("reports.html", dataset=dataset)


def _gather_report_data(df, dataset=None, report_type="summary"):
    kpis = compute_kpis(df)
    top_cats = top_items(df, "category", n=10) if report_type in ("summary", "sales") and "category" in df.columns else None
    top_prods = top_items(df, "product", n=15) if report_type in ("summary", "sales") and "product" in df.columns else None

    inv = None
    if report_type in ("summary", "inventory"):
        inv_df, inv_source, _inv_warnings = _resolve_inventory_for_dataset(dataset, df)
        inv = analyze_inventory(df, inventory_df=inv_df, inventory_source=inv_source)

    prof = analyze_profitability(df) if report_type in ("summary", "profitability") else {"status": "skipped"}

    segmentation = None
    if report_type in ("summary", "customers") and "customer_id" in df.columns and df["customer_id"].notna().any():
        try:
            from app.services.customer_segmentation import run_segmentation
            from app.services.rfm_analyzer import compute_rfm

            rfm = compute_rfm(df)
            if len(rfm) >= 10:
                segmentation = run_segmentation(rfm)
        except Exception as exc:
            current_app.logger.warning("Report generation skipped customer segmentation: %s", exc)
            segmentation = None

    forecast = None
    if report_type in ("summary", "forecast"):
        try:
            from app.services.sales_forecasting import forecast_sales

            forecast = forecast_sales(df, frequency="weekly")
        except Exception as exc:
            current_app.logger.warning("Report generation skipped sales forecasting: %s", exc)
            forecast = None

    return kpis, top_cats, top_prods, inv, prof, segmentation, forecast


@bp.get("/reports/export/<fmt>")
@require_customer
def export_report(fmt):
    dataset, df = get_active_data()
    if not dataset:
        return _need_dataset()

    report_type = _validate_report_type(request.args.get("type", "summary"))
    kpis, top_cats, top_prods, inv, prof, seg, fc = _gather_report_data(df, dataset=dataset, report_type=report_type)

    clean_kpis = {
        translate("report.kpi.net_revenue"): format_money(kpis.get("revenue", 0.0)),
        translate("report.kpi.transactions"): format_number(kpis.get("transactions", 0)),
        translate("report.kpi.avg_transaction"): format_money(kpis.get("average_transaction", 0.0)),
        translate("report.kpi.unique_customers"): (
            format_number(kpis["customers"])
            if kpis.get("customers") is not None
            else translate("report.kpi.customers_unavailable")
        ),
    }
    if kpis.get("refund_count", 0) > 0:
        clean_kpis[translate("report.kpi.refund_count")] = format_number(kpis["refund_count"])
        clean_kpis[translate("report.kpi.refund_impact")] = format_money(kpis["refund_amount"])
    if prof.get("status") == "ok":
        clean_kpis[translate("report.kpi.cogs")] = format_money(prof["total_cost"])
        clean_kpis[translate("report.kpi.gross_profit")] = format_money(prof["total_profit"])
        clean_kpis[translate("report.kpi.gross_margin")] = f"{prof['margin_pct']}%"
    elif report_type in ("summary", "profitability"):
        clean_kpis[translate("report.kpi.gross_profit")] = translate("report.kpi.profit_unavailable")

    if fmt == "excel":
        buf = build_excel_report(
            dataset["original_filename"],
            clean_kpis,
            top_products=top_prods,
            top_categories=top_cats,
            segmentation=seg,
            forecast=fc,
            inventory=inv,
            profitability=prof if prof.get("status") == "ok" else None,
        )
        customer = get_current_customer()
        dl_name = f"MarketMind_{report_type}_Report.xlsx"
        if customer:
            database_models.record_report(customer["id"], dataset["id"], report_type, "excel", dl_name)
        return send_file(
            buf,
            as_attachment=True,
            download_name=dl_name,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    if fmt == "pdf":
        sections = []
        if top_cats is not None and len(top_cats) > 0:
            sections.append((
                translate("report.sec.top_categories"),
                [translate("report.col.category"), translate("report.col.revenue")],
                [(k, format_money(v)) for k, v in top_cats.items()],
            ))
        if top_prods is not None and len(top_prods) > 0:
            sections.append((
                translate("report.sec.top_products"),
                [translate("report.col.product"), translate("report.col.revenue")],
                [(k, format_money(v)) for k, v in top_prods.head(10).items()],
            ))
        if inv and inv.get("status") == "ok":
            if inv.get("has_stock_data"):
                sections.append((
                    translate("report.sec.inventory_stock", source=inv.get("inventory_source", "Snapshot")),
                    [
                        translate("report.col.product"),
                        translate("report.col.sold"),
                        translate("report.col.stock_qty"),
                        translate("report.col.days_left"),
                        translate("report.col.reorder_qty"),
                    ],
                    [
                        (
                            p["product"],
                            format_number(p["units_sold"]),
                            format_number(p["stock_qty"]) if p.get("stock_qty") is not None else "-",
                            str(p["days_to_stockout"]) if p.get("days_to_stockout") is not None else "-",
                            str(p["reorder_qty"]) if p.get("reorder_qty") is not None else "-",
                        )
                        for p in inv.get("products", [])[:15]
                    ],
                ))
            else:
                sections.append((
                    translate("report.sec.inventory_velocity"),
                    [
                        translate("report.col.product"),
                        translate("report.col.sold"),
                        translate("report.col.daily_velocity"),
                        translate("report.col.movement"),
                    ],
                    [
                        (p["product"], format_number(p["units_sold"]), f"{p['daily_velocity']:.2f}", p["movement"])
                        for p in inv.get("products", [])[:15]
                    ],
                ))
        if seg and seg.get("summary") is not None:
            sdf = seg["summary"]
            sections.append((
                translate("report.sec.segmentation"),
                [
                    translate("report.col.segment"),
                    translate("report.col.customers"),
                    translate("report.col.avg_recency"),
                    translate("report.col.avg_monetary"),
                ],
                [(r["segment"], int(r["customers"]), f"{r['avg_recency']:.1f}d", format_money(r["avg_monetary"])) for _, r in sdf.iterrows()],
            ))
        if fc and fc.get("status") == "ok":
            sections.append((
                translate("report.sec.forecast", model=fc.get("selected_model", "Linear Regression")),
                [
                    translate("report.col.period_start"),
                    translate("report.col.forecast"),
                    translate("report.col.lower"),
                    translate("report.col.upper"),
                ],
                [(str(r["period_start"])[:10], format_money(r["forecast"]), format_money(r["lower"]), format_money(r["upper"])) for _, r in fc["forecast"].iterrows()],
            ))
        if prof.get("status") == "ok":
            sections.append((
                translate("report.sec.profitability"),
                [
                    translate("report.col.product"),
                    translate("report.col.revenue"),
                    translate("report.col.cost"),
                    translate("report.col.profit"),
                    translate("report.col.margin_pct"),
                ],
                [(p["product"], format_money(p["revenue"]), format_money(p["cost"]), format_money(p["profit"]), f"{p['margin_pct']}%") for p in prof["top_products"][:10]],
            ))

        buf = build_pdf_report(
            translate("report.title"),
            dataset["original_filename"],
            clean_kpis,
            sections=sections,
        )
        customer = get_current_customer()
        dl_name = f"MarketMind_{report_type}_Report.pdf"
        if customer:
            database_models.record_report(customer["id"], dataset["id"], report_type, "pdf", dl_name)
        return send_file(
            buf,
            as_attachment=True,
            download_name=dl_name,
            mimetype="application/pdf",
        )

    flash(translate("flash.export_unsupported"), "error")
    return redirect(url_for("bi.reports"))
