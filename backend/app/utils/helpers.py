"""Small helper functions used by routes and templates."""
import uuid

from app.services.dataset_service import get_active_dataframe_for_customer
from app.utils.auth import get_current_customer


def new_stored_name(extension):
    """A random file name. User file names are never used as paths (prevents path traversal)."""
    return f"{uuid.uuid4().hex}.{extension}"


def get_active_data():
    """Return (dataset_record, processed_dataframe) strictly for the authenticated customer.

    Delegates to the centralized persistent dataset_service so EVERY route shares the
    exact same session + SQLite + owner-isolated cached active dataset.
    """
    customer = get_current_customer()
    if customer is None:
        return None, None
    return get_active_dataframe_for_customer(customer["id"])


def parse_filters(args):
    """Read the filter values from the URL query string."""
    def clean(name):
        return (args.get(name) or "").strip() or None

    return {"start": clean("start"), "end": clean("end"), "category": clean("category"), "product": clean("product")}


def clamp_int(value, default, low, high):
    """Convert a text value to an integer inside [low, high]."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def format_money(value):
    return "-" if value is None else f"{value:,.2f}"


def format_number(value):
    return "-" if value is None else f"{value:,.0f}"
