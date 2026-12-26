"""Customer dataset upload, multi-format conversion, column mapping, EC/GC calendar selection,
cleaned dataset download, and persistent dataset management."""
from urllib.parse import urlparse
import uuid
from pathlib import Path

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_file, session, url_for

from app.i18n import translate
from app.models.database_models import (
    create_dataset,
    create_notification,
    delete_dataset,
    get_dataset,
    mark_processed,
    rename_dataset,
    update_dataset_quality,
)
from app.services.data_cleaner import clean_dataset
from app.services.data_loader import (
    STANDARD_FIELDS,
    guess_column_mapping,
    load_processed,
    profile_dataframe,
    read_dataset_file,
    save_processed,
)
from app.services.data_quality import analyze_data_quality
from app.services.dataset_service import invalidate_dataset_cache, switch_active_dataset
from app.services.file_converter import dataframe_to_csv_bytes, dataframe_to_excel_bytes
from app.utils.auth import get_current_customer, require_customer
from app.utils.errors import DataError
from app.utils.helpers import new_stored_name
from app.utils.validators import get_extension, is_allowed_extension, safe_display_name, validate_mapping, validate_saved_file

bp = Blueprint("upload", __name__)


def _folder(name):
    return Path(current_app.config[name])


def _safe_back(default_endpoint):
    target = request.form.get("next") or request.referrer
    if target:
        parsed = urlparse(target)
        if not parsed.scheme and not parsed.netloc and parsed.path.startswith("/") and not parsed.path.startswith("//"):
            return f"{parsed.path}?{parsed.query}" if parsed.query else parsed.path
    return url_for(default_endpoint)


def _parse_day_first(mode):
    if mode == "day_first":
        return True
    if mode == "month_first":
        return False
    return None


def _process_and_activate(
    dataset_id,
    raw,
    mapping,
    old_processed_name=None,
    day_first=None,
    owner_id=None,
    calendar_mode="gc",
    default_currency="ETB",
):
    """Clean the data, save the processed copy, run Data Quality check, and persist active state."""
    clean, report = clean_dataset(
        raw,
        mapping,
        current_app.config["MAX_REMOVED_PERCENT"],
        day_first,
        calendar_mode=calendar_mode,
        default_currency=default_currency,
    )
    processed_name = f"{uuid.uuid4().hex}.csv"
    processed_path = _folder("PROCESSED_FOLDER") / processed_name
    try:
        save_processed(clean, processed_path)
        mark_processed(dataset_id, processed_name, mapping, report, owner_id=owner_id)
    except Exception:
        processed_path.unlink(missing_ok=True)
        raise
    if owner_id is not None:
        session["active_dataset_id"] = int(dataset_id)
        session["last_cleaning_report"] = report.get("ready_summary")
        session["last_cleaning_dataset_id"] = int(dataset_id)
        invalidate_dataset_cache(owner_id=owner_id)
        try:
            qrep = analyze_data_quality(clean, mapping=mapping)
            update_dataset_quality(dataset_id, owner_id, qrep["score"], qrep)
            sev = "success" if qrep["score"] >= 80 else "warning"
            create_notification(
                owner_id,
                category="dataset",
                title="YOUR FILE IS READY",
                message=f"Kept {len(clean):,} clean records ({report.get('calendar_used', 'GC')}). Data Quality: {qrep['score']}/100 ({qrep['grade']}).",
                severity=sev,
                link="/data-quality",
            )
        except Exception:
            pass
    if old_processed_name:
        (_folder("PROCESSED_FOLDER") / old_processed_name).unlink(missing_ok=True)
    return report


def _remove_files(dataset):
    (_folder("UPLOAD_FOLDER") / dataset["stored_filename"]).unlink(missing_ok=True)
    if dataset["processed_filename"]:
        (_folder("PROCESSED_FOLDER") / dataset["processed_filename"]).unlink(missing_ok=True)



def _can_auto_process(extension, meta, guessed, profile):
    """Return (can_auto: bool, calendar_mode: str, reasons: list[str]).

    Never auto-processes PDF/OCR extractions, ambiguous dates, mixed currencies,
    or files missing required date / financial columns.
    """
    reasons = []
    ext = str(extension).lower().lstrip(".")
    if ext in ("pdf", "png", "jpg", "jpeg", "webp", "bmp", "tiff"):
        reasons.append("PDF and image uploads always need a quick check before saving.")
        return False, "gc", reasons
    if meta.get("requires_verification"):
        reasons.append("Some rows or columns need your review before saving.")

    val_errors = validate_mapping(guessed, list(profile.get("column_names", [])))
    if val_errors:
        reasons.extend(val_errors)

    cal_hint = profile.get("calendar_hint") or {}
    detected_cal = cal_hint.get("detected", "unknown")
    cal_conf = cal_hint.get("confidence", "none")
    if detected_cal not in ("gc", "ec") or cal_conf not in ("high", "medium"):
        reasons.append(cal_hint.get("reason") or "Please confirm whether dates are Ethiopian (E.C.) or Gregorian (G.C.).")

    cur_hint = profile.get("currency_hint") or {}
    if cur_hint.get("mixed"):
        reasons.append(cur_hint.get("warning") or "Multiple currency labels were found.")

    if reasons:
        return False, (detected_cal if detected_cal in ("gc", "ec") else "gc"), reasons
    return True, detected_cal, []


@bp.get("/upload")
@require_customer
def upload_page():
    return render_template(
        "upload.html",
        fields=STANDARD_FIELDS,
        allowed_extensions=sorted(current_app.config["ALLOWED_EXTENSIONS"]),
    )


@bp.post("/upload")
@require_customer
def upload_file():
    file = request.files.get("dataset")
    if file is None or not file.filename:
        flash(translate("flash.choose_file_first"), "error")
        return redirect(url_for("upload.upload_page"))
    if not is_allowed_extension(file.filename, current_app.config["ALLOWED_EXTENSIONS"]):
        flash("Supported file types: CSV, XLSX, XLS, TXT, JSON, PDF tables, and clear PNG/JPG images.", "error")
        return redirect(url_for("upload.upload_page"))

    extension = get_extension(file.filename)
    stored_name = new_stored_name(extension)
    path = _folder("UPLOAD_FOLDER") / stored_name
    file.save(path)
    try:
        validate_saved_file(path, extension)
        raw, meta = read_dataset_file(path, extension, return_meta=True)
    except DataError as error:
        path.unlink(missing_ok=True)
        flash(str(error), "error")
        return redirect(url_for("upload.upload_page"))

    for warn in meta.get("warnings", []):
        flash(warn, "warning")

    customer = get_current_customer()
    display_name = safe_display_name(file.filename)
    pref_cal = (customer.get("preferred_calendar") or "GC").lower()

    # Profile & check auto-processing BEFORE creating DB record to reduce orphan rows
    # and prevent duplicate dataset entries on retry.
    guessed = guess_column_mapping(raw.columns)
    profile = profile_dataframe(raw, guessed_mapping=guessed)
    can_auto, cal_mode, reasons = _can_auto_process(extension, meta, guessed, profile)

    # Guard against accidental duplicate submission of the same unprocessed upload
    pending = session.get("pending_upload") or {}
    if (
        pending.get("owner_id") == customer["id"]
        and pending.get("filename") == display_name
        and pending.get("rows") == len(raw)
        and pending.get("cols") == raw.shape[1]
    ):
        existing = get_dataset(pending["dataset_id"], owner_id=customer["id"], require_owner=True)
        if existing and not existing.get("processed_filename"):
            path.unlink(missing_ok=True)
            flash("This file is already uploaded and waiting for review. Please continue mapping below.", "info")
            return redirect(url_for("upload.mapping", dataset_id=existing["id"]))

    try:
        dataset_id = create_dataset(display_name, stored_name, len(raw), raw.shape[1], owner_id=customer["id"])
    except Exception:
        path.unlink(missing_ok=True)
        flash("We could not save your upload right now. Please try again in a moment.", "error")
        return redirect(url_for("upload.upload_page"))

    # Never silently override a clearly detected calendar with an incompatible preference
    cal_hint = profile.get("calendar_hint") or {}
    if cal_hint.get("detected") in ("gc", "ec") and cal_hint.get("confidence") in ("high", "medium") and cal_mode != pref_cal:
        flash(
            f"Your file uses {cal_mode.upper()} dates, which differs from your account setting ({pref_cal.upper()}). "
            f"We kept {cal_mode.upper()} so your dates stay accurate.",
            "info",
        )

    if can_auto:
        try:
            date_pref = customer.get("preferred_date_format") or "auto"
            _process_and_activate(
                dataset_id,
                raw,
                guessed,
                day_first=_parse_day_first(date_pref),
                owner_id=customer["id"],
                calendar_mode=cal_mode,
                default_currency=customer.get("preferred_currency") or "ETB",
            )
            session.pop("pending_upload", None)
            flash(translate("ready.flash_auto"), "success")
            return redirect(url_for("analytics.dashboard"))
        except DataError as error:
            # Preserve the original file so the user can fix mapping/settings and retry without re-uploading
            session["pending_upload"] = {
                "dataset_id": int(dataset_id),
                "owner_id": customer["id"],
                "filename": display_name,
                "rows": len(raw),
                "cols": raw.shape[1],
            }
            flash(f"Please review your columns before cleaning: {error}", "warning")
        except Exception:
            # Unexpected failure during save/activation: clean up broken record & incomplete files
            ds_row = delete_dataset(dataset_id, owner_id=customer["id"])
            if ds_row:
                _remove_files(ds_row)
            else:
                path.unlink(missing_ok=True)
            session.pop("pending_upload", None)
            flash("Automatic cleaning failed safely. No broken dataset was saved — please try uploading again.", "error")
            return redirect(url_for("upload.upload_page"))
    else:
        session["pending_upload"] = {
            "dataset_id": int(dataset_id),
            "owner_id": customer["id"],
            "filename": display_name,
            "rows": len(raw),
            "cols": raw.shape[1],
        }
        for reason in reasons[:3]:
            flash(reason, "info")

    return redirect(url_for("upload.mapping", dataset_id=dataset_id))


@bp.route("/upload/<int:dataset_id>/mapping", methods=["GET", "POST"])
@require_customer
def mapping(dataset_id):
    customer = get_current_customer()
    dataset = get_dataset(dataset_id, owner_id=customer["id"], require_owner=True)
    if dataset is None:
        abort(404)
    path = _folder("UPLOAD_FOLDER") / dataset["stored_filename"]
    if not path.exists():
        flash(translate("flash.file_not_found"), "error")
        return redirect(url_for("upload.upload_page"))
    raw, meta = read_dataset_file(path, get_extension(dataset["stored_filename"]), return_meta=True)

    date_mode = customer.get("preferred_date_format") or "auto"
    calendar_mode = (customer.get("preferred_calendar") or "GC").lower()
    if request.method == "POST":
        chosen = {field: request.form.get(f"map_{field}", "") for field in STANDARD_FIELDS}
        date_mode = request.form.get("date_format", date_mode)
        calendar_mode = (request.form.get("calendar_mode") or calendar_mode or "gc").lower()
        if calendar_mode not in ("gc", "ec", "auto"):
            calendar_mode = "gc"
        errors = validate_mapping(chosen, list(raw.columns))
        for message in errors:
            flash(message, "error")
        if not errors:
            # Apply optional inline cell corrections submitted from editable extraction preview
            edited_raw = raw.copy()
            for r_idx in range(min(10, len(edited_raw))):
                for c_idx, col_name in enumerate(edited_raw.columns):
                    key = f"cell_{r_idx}_{c_idx}"
                    if key in request.form:
                        edited_raw.iloc[r_idx, c_idx] = request.form.get(key, "")
            try:
                raw = edited_raw
                _process_and_activate(
                    dataset_id,
                    raw,
                    chosen,
                    dataset["processed_filename"],
                    day_first=_parse_day_first(date_mode),
                    owner_id=customer["id"],
                    calendar_mode=calendar_mode,
                    default_currency=customer.get("preferred_currency") or "ETB",
                )
            except DataError as error:
                flash(str(error), "error")
            else:
                session.pop("pending_upload", None)
                flash(translate("ready.flash_auto"), "success")
                return redirect(url_for("analytics.dashboard"))
        selected = chosen
    else:
        selected = dataset["column_mapping"] or guess_column_mapping(raw.columns)

    profile = profile_dataframe(raw, guessed_mapping=selected)
    detected_cal = (profile.get("calendar_hint") or {}).get("detected")
    detected_conf = (profile.get("calendar_hint") or {}).get("confidence")
    if request.method == "GET" and detected_cal in ("ec", "gc") and detected_conf in ("high", "medium"):
        calendar_mode = detected_cal

    preview = raw.head(10)
    return render_template(
        "mapping.html",
        dataset=dataset,
        fields=STANDARD_FIELDS,
        columns=list(raw.columns),
        selected=selected,
        date_mode=date_mode,
        calendar_mode=calendar_mode,
        profile=profile,
        extraction_warnings=meta.get("warnings", []),
        extraction_meta=meta,
        validation=meta.get("validation") or {},
        preview_rows=preview.astype(object).where(preview.notna(), "").values.tolist(),
    )


@bp.get("/datasets/<int:dataset_id>/download-cleaned/<fmt>")
@require_customer
def download_cleaned(dataset_id, fmt):
    """Download the cleaned dataset (CSV or Excel) strictly verified for the authenticated owner."""
    if fmt not in ("csv", "excel"):
        fmt = "csv"
    customer = get_current_customer()
    dataset = get_dataset(dataset_id, owner_id=customer["id"], require_owner=True)
    if dataset is None or not dataset.get("processed_filename"):
        abort(404)
    base_dir = _folder("PROCESSED_FOLDER").resolve()
    path = (base_dir / dataset["processed_filename"]).resolve()
    if path.parent != base_dir:
        abort(403)
    if not path.exists():
        flash("The cleaned file could not be found. Please process the upload again.", "error")
        return redirect(url_for("upload.upload_page"))

    df = load_processed(path)
    stem = Path(dataset["original_filename"]).stem or "dataset"
    if fmt == "excel":
        buf = dataframe_to_excel_bytes(df, sheet_name="Cleaned Sales")
        return send_file(
            buf,
            as_attachment=True,
            download_name=f"{stem}_cleaned.xlsx",
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    buf = dataframe_to_csv_bytes(df)
    return send_file(
        buf,
        as_attachment=True,
        download_name=f"{stem}_cleaned.csv",
        mimetype="text/csv; charset=utf-8",
    )


@bp.post("/datasets/<int:dataset_id>/activate")
@require_customer
def activate(dataset_id):
    customer = get_current_customer()
    if switch_active_dataset(customer["id"], dataset_id):
        invalidate_dataset_cache(owner_id=customer["id"])
        flash(translate("flash.dataset_activated"), "success")
    else:
        flash(translate("flash.dataset_not_ready"), "error")
    return redirect(_safe_back("main.settings"))


@bp.post("/datasets/<int:dataset_id>/delete")
@require_customer
def delete(dataset_id):
    customer = get_current_customer()
    dataset = delete_dataset(dataset_id, owner_id=customer["id"])
    if dataset is None:
        abort(404)
    invalidate_dataset_cache(owner_id=customer["id"], dataset_id=dataset_id)
    if session.get("active_dataset_id") == dataset_id:
        session.pop("active_dataset_id", None)
    _remove_files(dataset)
    flash(translate("flash.dataset_deleted"), "success")
    return redirect(_safe_back("main.settings"))


@bp.post("/datasets/<int:dataset_id>/rename")
@require_customer
def rename(dataset_id):
    customer = get_current_customer()
    new_name = request.form.get("name", "").strip()
    if not new_name:
        flash(translate("workspace.err_rename_empty"), "error")
        return redirect(url_for("auth.workspace"))
    if rename_dataset(dataset_id, new_name, owner_id=customer["id"]):
        invalidate_dataset_cache(owner_id=customer["id"], dataset_id=dataset_id)
        flash(translate("workspace.renamed"), "success")
    else:
        abort(404)
    return redirect(url_for("auth.workspace"))
