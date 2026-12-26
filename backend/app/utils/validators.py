"""Checks for uploaded files and for the column mapping."""
from pathlib import Path

from werkzeug.utils import secure_filename

from app.utils.errors import DataError

IMAGE_MAGIC = {
    "png": (b"\x89PNG\r\n\x1a\n",),
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
    "webp": (b"RIFF",),
    "bmp": (b"BM",),
    "tiff": (b"II*\x00", b"MM\x00*"),
}


def get_extension(filename):
    """Return the file extension in lower case, without the dot."""
    return Path(filename).suffix.lower().lstrip(".")


def is_allowed_extension(filename, allowed_extensions):
    return get_extension(filename) in allowed_extensions


def safe_display_name(filename):
    """A clean name to show in the app. We never use it as a path on disk."""
    return (secure_filename(filename) or "dataset")[:100]


def validate_saved_file(path, extension):
    """Check the real content (magic bytes) of a saved file, not only its filename."""
    ext = str(extension).lower().lstrip(".")
    with open(path, "rb") as handle:
        head = handle.read(4096)
    if not head:
        raise DataError("The file is empty.")

    if ext == "xlsx":
        if not head.startswith(b"PK\x03\x04"):
            raise DataError("This file is not a real Excel (.xlsx) file.")
    elif ext == "xls":
        # Legacy Excel OLE2 compound document signature
        if not head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
            raise DataError("This file is not a real legacy Excel (.xls) file.")
    elif ext == "pdf":
        if b"%PDF-" not in head[:1024]:
            raise DataError("This file is not a real PDF document.")
    elif ext in IMAGE_MAGIC:
        if not any(head.startswith(sig) for sig in IMAGE_MAGIC[ext]):
            raise DataError(f"This file does not look like a valid .{ext} image.")
    elif ext == "json":
        stripped = head.lstrip()
        if not stripped.startswith((b"{", b"[")):
            raise DataError("This file does not look like a valid JSON file.")
    else:
        # CSV / TXT are text files. Binary files contain null bytes or many control chars.
        control = sum(1 for byte in head if byte < 32 and byte not in (9, 10, 13))
        if b"\x00" in head or control / len(head) > 0.01:
            raise DataError("This file does not look like a readable text CSV/TXT file.")


def validate_mapping(mapping, columns):
    """Check the column mapping chosen by the user. Return a list of error messages."""
    errors = []
    chosen = [column for column in mapping.values() if column]

    for field, column in mapping.items():
        if column and column not in columns:
            errors.append(f"The column '{column}' is not in the file.")
    if len(chosen) != len(set(chosen)):
        errors.append("Each file column can be used only one time.")
    if not mapping.get("date"):
        errors.append("Please choose the Transaction Date column.")
    has_total = bool(mapping.get("total_amount"))
    has_quantity_and_price = bool(mapping.get("quantity")) and bool(mapping.get("unit_price"))
    if not (has_total or has_quantity_and_price):
        errors.append("Please choose the Total Amount column, or choose both Quantity and Unit Price.")
    return errors
