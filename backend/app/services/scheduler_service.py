"""Automated Report Scheduler service (restart-safe, no external email required).

Computes next-run timestamps, executes scheduled reports on demand or when due,
saves output under instance/reports/<owner_id>/, records report_history, and emits
persistent notifications. Never claims an email was sent when email is not configured.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.models import database_models
from app.services.dataset_service import get_active_dataframe_for_customer, get_dataset_dataframe
from app.services.export_center import generate_export_bytes


def compute_next_run(frequency, run_time="08:00", from_dt=None):
    base = from_dt or datetime.now(timezone.utc)
    try:
        hh, mm = (int(x) for x in run_time.split(":")[:2])
        hh = max(0, min(23, hh))
        mm = max(0, min(59, mm))
    except Exception:
        hh, mm = 8, 0

    if frequency == "daily":
        nxt = (base + timedelta(days=1)).replace(hour=hh, minute=mm, second=0, microsecond=0)
    elif frequency == "monthly":
        nxt = (base + timedelta(days=30)).replace(hour=hh, minute=mm, second=0, microsecond=0)
    else:
        nxt = (base + timedelta(days=7)).replace(hour=hh, minute=mm, second=0, microsecond=0)
    return nxt.strftime("%Y-%m-%d %H:%M:%S")


def run_schedule_now(owner_id, schedule_id, instance_dir):
    """Execute a single schedule owned by owner_id and persist the generated file + notification."""
    sched = database_models.get_report_schedule(owner_id, schedule_id)
    if not sched:
        return False, "Schedule not found."

    if sched.get("dataset_id"):
        ds, df = get_dataset_dataframe(owner_id, sched["dataset_id"])
    else:
        ds, df = get_active_dataframe_for_customer(owner_id)

    if ds is None or df is None:
        return False, "Authorized dataset is unavailable for this schedule."

    buf, _mime, dl_name = generate_export_bytes(
        sched["report_type"],
        sched["format"],
        df,
        dataset_name=ds["original_filename"],
        quality_score=ds.get("quality_score"),
    )

    out_dir = Path(instance_dir) / "reports" / f"user_{int(owner_id)}"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    saved_name = f"{stamp}_{dl_name}"
    (out_dir / saved_name).write_bytes(buf.getvalue())

    database_models.record_report(owner_id, ds["id"], sched["report_type"], sched["format"], saved_name)
    database_models.mark_schedule_ran(sched["id"], compute_next_run(sched["frequency"], sched["run_time"]))
    database_models.create_notification(
        owner_id,
        category="report",
        title=f"Scheduled {sched['report_type'].title()} Report Ready",
        message=f"Generated {saved_name} from '{ds['original_filename']}'. (Local storage only — no external email sent.)",
        severity="success",
        link="/export-center",
    )
    return True, saved_name
