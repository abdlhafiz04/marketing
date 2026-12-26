"""MarketMind DuoFace 5 routes: Theme, Data Quality, Dataset Comparison,
Anomaly Detection, Notifications, What-If Simulator, Automated Report Scheduler,
and Reports & Downloads.
"""
from pathlib import Path

from flask import Blueprint, current_app, flash, make_response, redirect, render_template, request, send_file, session, url_for

from app.i18n import translate
from app.models import database_models
from app.routes.main_routes import _safe_redirect_target
from app.services.anomaly_detection import detect_anomalies
from app.services.data_quality import analyze_data_quality
from app.services.dataset_comparison import compare_datasets
from app.services.ethiopian_market_ref import compare_uploaded_prices_to_reference, load_market_reference_csv
from app.services.dataset_service import get_dataset_dataframe
from app.services.export_center import EXPORT_GROUPS, EXPORT_TYPES, generate_export_bytes, get_export_availability
from app.services.scheduler_service import compute_next_run, run_schedule_now
from app.services.whatif_simulator import run_simulation
from app.utils.auth import get_current_customer, require_customer
from app.utils.helpers import get_active_data

bp = Blueprint("duof5", __name__)

VALID_THEMES = {"dark"}
THEME_COOKIE_NAME = "mm_theme"


def _need_dataset():
    flash(translate("flash.upload_first"), "info")
    return redirect(url_for("upload.upload_page"))


# ---------- Centralized Global Theme Switch ----------

@bp.post("/theme")
def set_theme():
    theme = "dark"  # Dark mode only
    session["theme"] = theme
    customer = get_current_customer()
    if customer:
        database_models.update_customer_preferences(customer["id"], preferred_theme=theme)
    resp = make_response(redirect(_safe_redirect_target()))
    resp.set_cookie(THEME_COOKIE_NAME, theme, max_age=365 * 24 * 60 * 60, samesite="Lax")
    return resp


# ---------- Data Quality Checker ----------

@bp.get("/data-quality")
@require_customer
def data_quality():
    customer = get_current_customer()
    dataset, df = get_active_data()
    if not dataset or df is None:
        return _need_dataset()
    report = analyze_data_quality(df, mapping=dataset.get("column_mapping"))
    database_models.update_dataset_quality(dataset["id"], customer["id"], report["score"], report)
    return render_template("data_quality.html", dataset=dataset, report=report)


@bp.get("/data-quality/export/<fmt>")
@require_customer
def export_data_quality(fmt):
    if fmt not in ("csv", "excel", "pdf"):
        fmt = "csv"
    dataset, df = get_active_data()
    if not dataset or df is None:
        return _need_dataset()
    buf, mime, dl_name = generate_export_bytes("quality", fmt, df, dataset_name=dataset["original_filename"])
    return send_file(buf, as_attachment=True, download_name=dl_name, mimetype=mime)


# ---------- Dataset Comparison (Independent Persistent IDs) ----------

@bp.get("/compare")
@require_customer
def compare():
    customer = get_current_customer()
    ready = [d for d in database_models.list_datasets(owner_id=customer["id"]) if d.get("status") == "ready"]
    ready_by_id = {d["id"]: d for d in ready}

    # Restore independently persisted references from SQLite / session
    saved_a = customer.get("compare_dataset_a_id") or session.get("comparison_dataset_a_id")
    saved_b = customer.get("compare_dataset_b_id") or session.get("comparison_dataset_b_id")

    # Update ONLY the dataset parameter(s) explicitly submitted — never clear the other!
    q_a_present = "dataset_a" in request.args
    q_b_present = "dataset_b" in request.args
    q_a = request.args.get("dataset_a", type=int)
    q_b = request.args.get("dataset_b", type=int)
    start = (request.args.get("start") or "").strip() or None
    end = (request.args.get("end") or "").strip() or None

    id_a = (q_a if q_a in ready_by_id else None) if q_a_present else (saved_a if saved_a in ready_by_id else None)
    id_b = (q_b if q_b in ready_by_id else None) if q_b_present else (saved_b if saved_b in ready_by_id else None)

    if q_a_present or q_b_present:
        database_models.save_customer_comparison(customer["id"], id_a, id_b)
        session["comparison_dataset_a_id"] = id_a
        session["comparison_dataset_b_id"] = id_b

    error_msg = None
    if (saved_a and saved_a not in ready_by_id and not q_a_present) or (saved_b and saved_b not in ready_by_id and not q_b_present):
        error_msg = "One of your previously selected datasets was deleted or is no longer accessible. Please select it again."
    if id_a and id_b and id_a == id_b:
        error_msg = "You selected the same dataset twice. Please choose two different datasets."

    ds_a_meta = ready_by_id.get(id_a)
    ds_b_meta = ready_by_id.get(id_b)
    result = None
    if id_a and id_b and id_a != id_b:
        ds_a, df_a = get_dataset_dataframe(customer["id"], id_a)
        ds_b, df_b = get_dataset_dataframe(customer["id"], id_b)
        if ds_a is None or df_a is None or df_a.empty:
            error_msg = "Dataset A could not be loaded or has insufficient data."
        elif ds_b is None or df_b is None or df_b.empty:
            error_msg = "Dataset B could not be loaded or has insufficient data."
        else:
            result = compare_datasets(ds_a["original_filename"], df_a, ds_b["original_filename"], df_b, start=start, end=end)

    return render_template(
        "compare.html",
        datasets=ready,
        id_a=id_a,
        id_b=id_b,
        ds_a_meta=ds_a_meta,
        ds_b_meta=ds_b_meta,
        start=start or "",
        end=end or "",
        error_msg=error_msg,
        result=result,
    )


@bp.post("/compare/select")
@require_customer
def compare_select():
    """Independently save Dataset A or Dataset B without overwriting the other selection."""
    customer = get_current_customer()
    ready_ids = {d["id"] for d in database_models.list_datasets(owner_id=customer["id"]) if d.get("status") == "ready"}

    id_a = customer.get("compare_dataset_a_id") or session.get("comparison_dataset_a_id")
    id_b = customer.get("compare_dataset_b_id") or session.get("comparison_dataset_b_id")

    if "dataset_a" in request.form:
        val_a = request.form.get("dataset_a", type=int)
        id_a = val_a if val_a in ready_ids else None
    if "dataset_b" in request.form:
        val_b = request.form.get("dataset_b", type=int)
        id_b = val_b if val_b in ready_ids else None

    database_models.save_customer_comparison(customer["id"], id_a, id_b)
    session["comparison_dataset_a_id"] = id_a
    session["comparison_dataset_b_id"] = id_b
    return redirect(url_for("duof5.compare"))


@bp.post("/compare/reset")
@require_customer
def compare_reset():
    customer = get_current_customer()
    database_models.clear_customer_comparison(customer["id"])
    session.pop("comparison_dataset_a_id", None)
    session.pop("comparison_dataset_b_id", None)
    flash("Dataset comparison selections cleared.", "info")
    return redirect(url_for("duof5.compare"))


# ---------- Anomaly Detection ----------

@bp.get("/anomalies")
@require_customer
def anomalies():
    dataset, df = get_active_data()
    if not dataset or df is None:
        return _need_dataset()
    sev = (request.args.get("severity") or "all").strip().lower()
    result = detect_anomalies(df, severity_filter=sev, limit=60)
    return render_template("anomalies.html", dataset=dataset, result=result, severity=sev)


@bp.get("/anomalies/export/<fmt>")
@require_customer
def export_anomalies(fmt):
    if fmt not in ("csv", "excel", "pdf"):
        fmt = "csv"
    dataset, df = get_active_data()
    if not dataset or df is None:
        return _need_dataset()
    buf, mime, dl_name = generate_export_bytes("anomalies", fmt, df, dataset_name=dataset["original_filename"])
    return send_file(buf, as_attachment=True, download_name=dl_name, mimetype=mime)


# ---------- Notifications Center ----------

@bp.get("/notifications")
@require_customer
def notifications():
    customer = get_current_customer()
    items = database_models.list_notifications(customer["id"], limit=60)
    return render_template("notifications.html", items=items)


@bp.post("/notifications/<int:notification_id>/read")
@require_customer
def notification_read(notification_id):
    customer = get_current_customer()
    database_models.mark_notification_read(customer["id"], notification_id)
    return redirect(url_for("duof5.notifications"))


@bp.post("/notifications/read-all")
@require_customer
def notifications_read_all():
    customer = get_current_customer()
    database_models.mark_all_notifications_read(customer["id"])
    flash("All notifications marked as read.", "success")
    return redirect(url_for("duof5.notifications"))


@bp.post("/notifications/<int:notification_id>/delete")
@require_customer
def notification_delete(notification_id):
    customer = get_current_customer()
    database_models.delete_notification(customer["id"], notification_id)
    flash("Notification deleted.", "info")
    return redirect(url_for("duof5.notifications"))


# ---------- What-If Business Simulator ----------

@bp.get("/simulator")
@require_customer
def simulator():
    dataset, df = get_active_data()
    if not dataset or df is None:
        return _need_dataset()

    def _f(name):
        try:
            return float(request.args.get(name, "0"))
        except ValueError:
            return 0.0

    result = run_simulation(
        df,
        price_pct=_f("price_pct"),
        volume_pct=_f("volume_pct"),
        cost_pct=_f("cost_pct"),
        demand_pct=_f("demand_pct"),
        customer_pct=_f("customer_pct"),
    )
    return render_template("simulator.html", dataset=dataset, result=result)


# ---------- Automated Report Scheduler ----------

@bp.get("/scheduler")
@require_customer
def scheduler():
    customer = get_current_customer()
    schedules = database_models.list_report_schedules(customer["id"])
    datasets = [d for d in database_models.list_datasets(owner_id=customer["id"]) if d.get("status") == "ready"]
    reports = database_models.list_reports(customer["id"], limit=20)
    return render_template("scheduler.html", schedules=schedules, datasets=datasets, reports=reports, export_types=EXPORT_TYPES)


@bp.post("/scheduler/create")
@require_customer
def scheduler_create():
    customer = get_current_customer()
    rtype = request.form.get("report_type", "summary")
    if rtype not in EXPORT_TYPES:
        rtype = "summary"
    fmt = request.form.get("format", "pdf")
    if fmt not in ("csv", "excel", "pdf"):
        fmt = "pdf"
    freq = request.form.get("frequency", "weekly")
    if freq not in ("daily", "weekly", "monthly"):
        freq = "weekly"
    run_time = request.form.get("run_time", "08:00")
    dataset_id = request.form.get("dataset_id", type=int)

    next_run = compute_next_run(freq, run_time)
    database_models.create_report_schedule(customer["id"], dataset_id, rtype, fmt, freq, run_time, next_run)
    flash("Report schedule created successfully.", "success")
    return redirect(url_for("duof5.scheduler"))


@bp.post("/scheduler/<int:schedule_id>/toggle")
@require_customer
def scheduler_toggle(schedule_id):
    customer = get_current_customer()
    new_status = database_models.toggle_report_schedule(customer["id"], schedule_id)
    if new_status:
        flash(f"Schedule is now {new_status}.", "success")
    return redirect(url_for("duof5.scheduler"))


@bp.post("/scheduler/<int:schedule_id>/run")
@require_customer
def scheduler_run(schedule_id):
    customer = get_current_customer()
    ok, msg = run_schedule_now(customer["id"], schedule_id, Path(current_app.config["DATABASE_PATH"]).parent)
    if ok:
        flash(f"Scheduled report generated and saved: {msg}", "success")
    else:
        flash(msg, "error")
    return redirect(url_for("duof5.scheduler"))


@bp.post("/scheduler/<int:schedule_id>/delete")
@require_customer
def scheduler_delete(schedule_id):
    customer = get_current_customer()
    database_models.delete_report_schedule(customer["id"], schedule_id)
    flash("Schedule deleted.", "info")
    return redirect(url_for("duof5.scheduler"))


# ---------- Reports & Downloads ----------

@bp.get("/export-center")
@bp.get("/reports-downloads")
@require_customer
def export_center():
    customer = get_current_customer()
    dataset, df = get_active_data()
    if not dataset:
        return _need_dataset()
    availability = get_export_availability(df)
    reports = database_models.list_reports(customer["id"], limit=20)
    return render_template(
        "export_center.html",
        dataset=dataset,
        export_groups=EXPORT_GROUPS,
        availability=availability,
        reports=reports,
    )


@bp.get("/export-center/download/<report_type>/<fmt>")
@require_customer
def export_download(report_type, fmt):
    if report_type not in EXPORT_TYPES:
        report_type = "summary"
    if fmt not in ("csv", "excel", "pdf"):
        fmt = "csv"
    customer = get_current_customer()
    dataset, df = get_active_data()
    if not dataset or df is None:
        return _need_dataset()

    buf, mime, dl_name = generate_export_bytes(
        report_type, fmt, df,
        dataset_name=dataset["original_filename"],
        quality_score=dataset.get("quality_score"),
        business_name=customer.get("business_name") or "MarketMind Business",
        currency=customer.get("preferred_currency") or "ETB",
        calendar=customer.get("preferred_calendar") or "GC",
    )
    database_models.record_report(customer["id"], dataset["id"], report_type, fmt, dl_name)
    return send_file(buf, as_attachment=True, download_name=dl_name, mimetype=mime)


# ---------- Ethiopian Market-Price Reference (Separate from POS Data) ----------

def _ref_csv_path(customer_id):
    return Path(current_app.config["UPLOAD_FOLDER"]) / f"market_ref_{int(customer_id)}.csv"


@bp.get("/market-reference")
@require_customer
def market_reference():
    customer = get_current_customer()
    _dataset, df = get_active_data()
    ref_info = load_market_reference_csv(_ref_csv_path(customer["id"]))
    comparison = compare_uploaded_prices_to_reference(df, ref_info)
    return render_template("market_reference.html", comparison=comparison, ref_info=ref_info)


@bp.post("/market-reference/upload")
@require_customer
def market_reference_upload():
    customer = get_current_customer()
    file = request.files.get("reference_file")
    if file is None or not file.filename or not file.filename.lower().endswith(".csv"):
        flash("Please upload a valid .csv Ethiopian market-price reference file.", "error")
        return redirect(url_for("duof5.market_reference"))
    dest = _ref_csv_path(customer["id"])
    file.save(dest)
    info = load_market_reference_csv(dest)
    if info.get("status") != "ok":
        dest.unlink(missing_ok=True)
        flash(info.get("warning") or "The reference CSV could not be read.", "error")
    else:
        flash(f"Loaded {info['rows']:,} ETB reference rows (latest: {info.get('latest_date') or 'unknown'}).", "success")
    return redirect(url_for("duof5.market_reference"))
