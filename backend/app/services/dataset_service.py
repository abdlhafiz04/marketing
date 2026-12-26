"""Centralized Persistent Dataset Service (UPLOAD ONCE -> USE EVERYWHERE).

Responsibilities:
- Strict ownership-isolated retrieval of the authenticated customer's active dataset.
- Persistent SQLite state synchronized with session['active_dataset_id'].
- Automatic fallback to the customer's latest ready dataset if session ID or is_active is unset.
- Thread-safe, per-(owner_id, dataset_id, file_mtime) DataFrame cache to keep 10,000+ row
  analytics fast across page navigations without ever leaking data across users.
- Safe switching and deletion with immediate cache invalidation and active dataset promotion.
"""
from collections import OrderedDict
from pathlib import Path
import threading

from flask import current_app, has_request_context, session

from app.models import database_models
from app.services.data_loader import load_processed

_CACHE_LOCK = threading.Lock()
_DF_CACHE = OrderedDict()
_MAX_CACHE_ENTRIES = 16


def invalidate_dataset_cache(owner_id=None, dataset_id=None):
    """Invalidate cached DataFrames for a specific user/dataset or all entries."""
    with _CACHE_LOCK:
        if owner_id is None and dataset_id is None:
            _DF_CACHE.clear()
            return
        keys_to_drop = [
            key for key in _DF_CACHE
            if (owner_id is None or key[0] == owner_id) and (dataset_id is None or key[1] == dataset_id)
        ]
        for key in keys_to_drop:
            _DF_CACHE.pop(key, None)


def _read_cached_processed(owner_id, dataset_id, path: Path):
    """Read processed CSV with strict owner+dataset+mtime cache isolation (returns a copy)."""
    stat = path.stat()
    cache_key = (int(owner_id), int(dataset_id), stat.st_mtime_ns, stat.st_size)
    with _CACHE_LOCK:
        cached = _DF_CACHE.get(cache_key)
        if cached is not None:
            _DF_CACHE.move_to_end(cache_key)
            return cached.copy()

    df = load_processed(path)
    with _CACHE_LOCK:
        # Remove older versions for the same (owner_id, dataset_id)
        stale = [k for k in _DF_CACHE if k[0] == int(owner_id) and k[1] == int(dataset_id)]
        for k in stale:
            _DF_CACHE.pop(k, None)
        _DF_CACHE[cache_key] = df
        _DF_CACHE.move_to_end(cache_key)
        while len(_DF_CACHE) > _MAX_CACHE_ENTRIES:
            _DF_CACHE.popitem(last=False)
    return df.copy()


def _sync_session_active_id(dataset_id):
    if has_request_context() and dataset_id is not None:
        session["active_dataset_id"] = int(dataset_id)


def get_active_dataset_for_customer(owner_id):
    """Resolve the active ready dataset for owner_id using session -> SQLite active -> latest ready."""
    if owner_id is None:
        return None

    # 1. Check explicit active dataset ID stored in the authenticated server-verified session
    if has_request_context():
        sess_ds_id = session.get("active_dataset_id")
        if sess_ds_id is not None:
            ds = database_models.get_dataset(int(sess_ds_id), owner_id=owner_id, require_owner=True)
            if ds and ds.get("status") == "ready" and not ds.get("is_sample"):
                if not ds.get("is_active"):
                    database_models.set_active(ds["id"], owner_id=owner_id)
                    ds["is_active"] = 1
                return ds
            session.pop("active_dataset_id", None)

    # 2. Check SQLite active dataset (with automatic latest-ready fallback in database_models)
    ds = database_models.get_active_dataset(owner_id=owner_id)
    if ds:
        _sync_session_active_id(ds["id"])
        return ds
    return None


def get_dataset_dataframe(owner_id, dataset_id):
    """Load a specific customer-owned ready dataset DataFrame (never accesses another user's files)."""
    ds = database_models.get_dataset(int(dataset_id), owner_id=owner_id, require_owner=True)
    if not ds or ds.get("status") != "ready" or not ds.get("processed_filename"):
        return None, None
    processed_folder = Path(current_app.config["PROCESSED_FOLDER"])
    path = processed_folder / ds["processed_filename"]
    if not path.exists():
        return ds, None
    return ds, _read_cached_processed(owner_id, ds["id"], path)


def get_active_dataframe_for_customer(owner_id):
    """Return (dataset_record, DataFrame) for owner_id, recovering gracefully if a file is missing."""
    if owner_id is None:
        return None, None

    processed_folder = Path(current_app.config["PROCESSED_FOLDER"])
    ds = get_active_dataset_for_customer(owner_id)
    if ds and ds.get("processed_filename"):
        path = processed_folder / ds["processed_filename"]
        if path.exists():
            return ds, _read_cached_processed(owner_id, ds["id"], path)

    # Fallback scan across the customer's ready datasets
    for candidate in database_models.list_datasets(owner_id=owner_id):
        if candidate.get("status") == "ready" and candidate.get("processed_filename"):
            cand_path = processed_folder / candidate["processed_filename"]
            if cand_path.exists():
                database_models.set_active(candidate["id"], owner_id=owner_id)
                candidate["is_active"] = 1
                _sync_session_active_id(candidate["id"])
                return candidate, _read_cached_processed(owner_id, candidate["id"], cand_path)

    return None, None


def switch_active_dataset(owner_id, dataset_id):
    """Switch the authenticated customer's active dataset persistently across SQLite and session."""
    if database_models.set_active(int(dataset_id), owner_id=owner_id):
        _sync_session_active_id(int(dataset_id))
        return True
    return False


def clear_session_active_dataset():
    if has_request_context():
        session.pop("active_dataset_id", None)
