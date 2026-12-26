"""Modular multi-format file reader and converter for MarketMind.

Supported input formats:
- CSV (.csv) — auto delimiter & encoding detection
- Excel (.xlsx via openpyxl, .xls via xlrd)
- Structured text (.txt) — tab, comma, semicolon, or pipe separated
- JSON (.json) — list of records or object containing records/data/items/rows
- PDF tables (.pdf) — table extraction via pdfplumber (with honest fallback)
- Images / Receipts (.png, .jpg, .jpeg, .webp, .bmp, .tiff) — OCR via Tesseract/pytesseract

Rules:
- Always preserve original files untouched.
- Never fabricate unreadable values.
- Return clear, plain-language errors and extraction confidence/notes.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Tuple

import pandas as pd

from app.utils.errors import DataError

CANDIDATE_DELIMITERS = [",", ";", "\t", "|"]
CANDIDATE_ENCODINGS = ("utf-8-sig", "utf-8", "cp1252", "latin-1")

SUPPORTED_EXTENSIONS = {
    "csv", "xlsx", "xls", "txt", "json", "pdf",
    "png", "jpg", "jpeg", "webp", "bmp", "tiff",
}

IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "bmp", "tiff"}

# Receipt line pattern: e.g. "Teff Magna 5kg   2   480.00   960.00" or "Milk 1L 95.00"
_RECEIPT_LINE_RE = re.compile(
    r"^(?P<item>[A-Za-z0-9\u1200-\u137F\u0600-\u06FF][A-Za-z0-9\u1200-\u137F\u0600-\u06FF\s/\-().%]+?)"
    r"\s+(?:(?P<qty>\d+(?:\.\d+)?)\s*[xX*]?\s+)?"
    r"(?P<price>\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?|\d+\.\d{1,2})"
    r"(?:\s+(?P<total>\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?|\d+\.\d{1,2}))?$"
)
_RECEIPT_DATE_RE = re.compile(r"\b(\d{4}[/\-]\d{1,2}[/\-]\d{1,2}|\d{1,2}[/\-]\d{1,2}[/\-]\d{4})\b")
_IGNORE_RECEIPT_WORDS = (
    "total", "subtotal", "sub-total", "vat", "tax", "change", "cash", "card",
    "receipt", "invoice", "tin", "tel", "phone", "date", "thank", "welcome", "balance",
)


def _detect_delimiter(sample_text: str) -> str:
    try:
        dialect = csv.Sniffer().sniff(sample_text, delimiters="".join(CANDIDATE_DELIMITERS))
        if dialect.delimiter in CANDIDATE_DELIMITERS:
            return dialect.delimiter
    except csv.Error:
        pass
    first_line = sample_text.splitlines()[0] if sample_text else ""
    best, best_count = ",", -1
    for delim in CANDIDATE_DELIMITERS:
        cnt = first_line.count(delim)
        if cnt > best_count:
            best, best_count = delim, cnt
    return best


def read_delimited_text(path: Path) -> Tuple[pd.DataFrame, dict]:
    """Read CSV or structured TXT file across common encodings and delimiters."""
    last_error = None
    for encoding in CANDIDATE_ENCODINGS:
        try:
            with open(path, "r", encoding=encoding) as handle:
                sample = handle.read(8192)
            delimiter = _detect_delimiter(sample)
            df = pd.read_csv(path, dtype=str, encoding=encoding, sep=delimiter)
            if df.shape[1] == 1 and delimiter != ",":
                df = pd.read_csv(path, dtype=str, encoding=encoding, sep=",")
            if df.empty:
                raise DataError("This file contains column headers but no sales rows to analyze.")
            return df, {
                "source_format": path.suffix.lower().lstrip("."),
                "encoding": encoding,
                "delimiter": delimiter,
                "extraction_method": "delimited_text",
                "warnings": [],
            }
        except UnicodeDecodeError as exc:
            last_error = exc
            continue
        except pd.errors.EmptyDataError as exc:
            raise DataError("This file is empty or has no column header row.") from exc
    raise DataError("We could not read the text encoding of this file. Save it as UTF-8 CSV or Excel (.xlsx).") from last_error


def read_excel_file(path: Path, extension: str) -> Tuple[pd.DataFrame, dict]:
    """Read .xlsx (openpyxl) or legacy .xls (xlrd) file as strings."""
    if extension == "xls":
        try:
            df = pd.read_excel(path, engine="xlrd", dtype=str)
        except ImportError as exc:
            raise DataError("Legacy .xls reading requires the 'xlrd' package. Please save the file as .xlsx or .csv.") from exc
        except Exception as exc:
            raise DataError("This Excel (.xls) file appears corrupted or invalid. Please re-save it as .xlsx or .csv and try again.") from exc
        method = "excel_xls"
    else:
        try:
            df = pd.read_excel(path, engine="openpyxl", dtype=str)
        except Exception as exc:
            raise DataError("This Excel (.xlsx) file appears corrupted or invalid. Please re-save it as .xlsx or .csv and try again.") from exc
        method = "excel_xlsx"
    if df.empty:
        raise DataError("This Excel file contains no sales rows to analyze.")
    return df, {
        "source_format": extension,
        "extraction_method": method,
        "warnings": [],
    }


def read_json_file(path: Path) -> Tuple[pd.DataFrame, dict]:
    """Read structured JSON records into a flat DataFrame."""
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            payload = json.load(handle)
    except json.JSONDecodeError as exc:
        raise DataError("This JSON file could not be read. Check that it is valid JSON.") from exc

    records = None
    if isinstance(payload, list):
        records = payload
    elif isinstance(payload, dict):
        for key in ("records", "data", "items", "rows", "sales", "transactions"):
            if isinstance(payload.get(key), list):
                records = payload[key]
                break
        if records is None and payload:
            # Single record dictionary
            records = [payload]

    if not records or not all(isinstance(r, dict) for r in records):
        raise DataError("This JSON file does not contain a table of records (a list of objects).")

    df = pd.json_normalize(records).astype(object)
    df = df.where(df.notna(), None)
    for col in df.columns:
        df[col] = df[col].apply(lambda v: None if v is None else str(v))
    return df, {
        "source_format": "json",
        "extraction_method": "json_records",
        "warnings": [],
    }


def read_pdf_tables(path: Path) -> Tuple[pd.DataFrame, dict]:
    """Extract tables from a PDF document using pdfplumber (never fabricates rows)."""
    try:
        import pdfplumber
    except ImportError as exc:
        raise DataError("PDF table extraction requires the 'pdfplumber' package. Please upload CSV or Excel (.xlsx).") from exc

    all_rows = []
    header = None
    pages_scanned = 0
    with pdfplumber.open(str(path)) as pdf:
        for page in pdf.pages:
            pages_scanned += 1
            tables = page.extract_tables() or []
            if not tables:
                tables = page.extract_tables(table_settings={"vertical_strategy": "text", "horizontal_strategy": "text"}) or []
            for tbl in tables:
                cleaned_tbl = [
                    [("" if cell is None else str(cell).strip().replace("\n", " ")) for cell in row]
                    for row in tbl
                    if row and any(cell is not None and str(cell).strip() for cell in row)
                ]
                if len(cleaned_tbl) < 2:
                    continue
                if header is None:
                    header = [h or f"column_{i + 1}" for i, h in enumerate(cleaned_tbl[0])]
                    all_rows.extend(cleaned_tbl[1:])
                else:
                    # Skip duplicate repeated headers across pages
                    if cleaned_tbl[0] == header:
                        all_rows.extend(cleaned_tbl[1:])
                    elif len(cleaned_tbl[0]) == len(header):
                        all_rows.extend(cleaned_tbl)

    if not header or not all_rows:
        raise DataError(
            "No readable table was found inside this PDF. If this PDF is a scanned image, "
            "please save the pages as clear PNG/JPG images or upload a CSV/Excel file."
        )

    normalized_rows = []
    ncols = len(header)
    for r in all_rows:
        if len(r) < ncols:
            r = r + [""] * (ncols - len(r))
        elif len(r) > ncols:
            r = r[:ncols]
        normalized_rows.append(r)

    df = pd.DataFrame(normalized_rows, columns=header, dtype=str)
    return df, {
        "source_format": "pdf",
        "extraction_method": "pdfplumber_tables",
        "pages_scanned": pages_scanned,
        "warnings": [
            "PDF table extraction may miss merged cells or unusual layouts. Please review the preview carefully before continuing."
        ],
    }


def _parse_ocr_lines_to_dataframe(text: str) -> Tuple[pd.DataFrame, list[str]]:
    """Parse OCR text from a receipt or simple table into a preview DataFrame.

    Never fabricates missing values or unreadable rows.
    """
    warnings = [
        "Text extracted from an image using OCR. Always verify product names, dates, quantities, and ETB prices before saving."
    ]
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise DataError("No readable text was found in this image. Please use a clearer, well-lit photo.")

    # Detect a receipt date if present
    detected_date = ""
    for ln in lines[:12]:
        dm = _RECEIPT_DATE_RE.search(ln)
        if dm:
            detected_date = dm.group(1)
            break

    # First try structured delimiter table (2+ columns separated by | or \t or multi-space)
    split_rows = []
    for ln in lines:
        if "|" in ln:
            parts = [p.strip() for p in ln.split("|") if p.strip()]
        elif "\t" in ln:
            parts = [p.strip() for p in ln.split("\t") if p.strip()]
        else:
            parts = [p.strip() for p in re.split(r"\s{2,}", ln) if p.strip()]
        if len(parts) >= 3:
            split_rows.append(parts)

    if len(split_rows) >= 2:
        col_counts = {}
        for r in split_rows:
            col_counts[len(r)] = col_counts.get(len(r), 0) + 1
        target_cols = max(col_counts, key=col_counts.get)
        aligned = [r for r in split_rows if len(r) == target_cols]
        if len(aligned) >= 2:
            header = aligned[0]
            body = aligned[1:]
            # Avoid numeric header
            if any(re.match(r"^\d", h) for h in header):
                header = [f"column_{i + 1}" for i in range(target_cols)]
                body = aligned
            return pd.DataFrame(body, columns=header, dtype=str), warnings

    # Otherwise try receipt line-item parsing
    items = []
    for ln in lines:
        low = ln.lower()
        if any(low.startswith(w) or f" {w} " in f" {low} " for w in _IGNORE_RECEIPT_WORDS):
            continue
        m = _RECEIPT_LINE_RE.match(ln)
        if not m:
            continue
        item_name = m.group("item").strip(" .:-")
        if len(item_name) < 2:
            continue
        qty = m.group("qty") or "1"
        price_raw = m.group("price").replace(",", "")
        total_raw = m.group("total").replace(",", "") if m.group("total") else ""
        if not total_raw:
            try:
                total_raw = f"{float(qty) * float(price_raw):.2f}"
            except ValueError:
                total_raw = price_raw
        items.append({
            "date": detected_date,
            "product": item_name,
            "quantity": qty,
            "unit_price": price_raw,
            "total_amount": total_raw,
        })

    if items:
        if not detected_date:
            warnings.append("No date was clearly detected on the receipt. Please add or verify the date before analysis.")
        return pd.DataFrame(items, dtype=str), warnings

    # Fallback: return honest raw OCR lines so the user can see what was read without fabrication
    raise DataError(
        "The image text was read, but no structured sales rows or receipt items could be recognized reliably. "
        "Try a sharper photo or upload a CSV/Excel file."
    )


TESSERACT_INSTALL_URL = "https://github.com/UB-Mannheim/tesseract/wiki"
PRIORITY_OCR_LANGUAGES = ("eng", "amh", "ara")


def _candidate_tesseract_paths() -> list[Path]:
    """Return ordered candidate locations for the Tesseract OCR executable."""
    candidates: list[Path] = []
    env_cmd = (os.environ.get("TESSERACT_CMD") or "").strip().strip('"')
    if env_cmd:
        candidates.append(Path(env_cmd))
    which_hit = shutil.which("tesseract")
    if which_hit:
        candidates.append(Path(which_hit))
    if os.name == "nt":
        candidates.extend([
            Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
            Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
        ])
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            candidates.extend([
                Path(local_app) / "Programs" / "Tesseract-OCR" / "tesseract.exe",
                Path(local_app) / "Tesseract-OCR" / "tesseract.exe",
            ])
    else:
        candidates.extend([
            Path("/usr/bin/tesseract"),
            Path("/usr/local/bin/tesseract"),
            Path("/opt/homebrew/bin/tesseract"),
        ])
    # Deduplicate while preserving order
    seen, unique = set(), []
    for c in candidates:
        key = str(c).lower() if os.name == "nt" else str(c)
        if key not in seen:
            seen.add(key)
            unique.append(c)
    return unique


def find_tesseract_executable() -> tuple[str | None, str | None]:
    """Locate a runnable Tesseract OCR executable and return (path, version_string)."""
    for candidate in _candidate_tesseract_paths():
        if not candidate.exists():
            continue
        try:
            proc = subprocess.run(
                [str(candidate), "--version"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if proc.returncode == 0:
                first_line = (proc.stdout or proc.stderr or "").splitlines()[0].strip() if (proc.stdout or proc.stderr) else "tesseract"
                return str(candidate), first_line
        except Exception:
            continue
    return None, None


def get_available_ocr_languages(executable: str | None = None) -> list[str]:
    """Return installed Tesseract language pack codes (excluding 'osd')."""
    exe = executable
    if not exe:
        exe, _ = find_tesseract_executable()
    if not exe:
        return []
    try:
        proc = subprocess.run(
            [exe, "--list-langs"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode != 0:
            return []
        langs = []
        for ln in (proc.stdout or "").splitlines():
            code = ln.strip()
            if code and not code.lower().startswith("list of available languages") and code.lower() != "osd":
                langs.append(code)
        return sorted(set(langs))
    except Exception:
        return []


def get_tesseract_status() -> dict:
    """Inspect real OCR readiness (distinguishing Python pytesseract vs Tesseract executable)."""
    try:
        import pytesseract  # noqa: F401
        has_pytesseract = True
    except ImportError:
        has_pytesseract = False
    exe, version = find_tesseract_executable()
    langs = get_available_ocr_languages(exe) if exe else []
    missing_priority = [lg for lg in PRIORITY_OCR_LANGUAGES if lg not in langs]
    return {
        "pytesseract_installed": has_pytesseract,
        "executable": exe,
        "version": version,
        "available": bool(has_pytesseract and exe),
        "languages": langs,
        "missing_priority_languages": missing_priority,
        "install_url": TESSERACT_INSTALL_URL,
    }


def preprocess_image_for_ocr(img):
    """Normalize orientation, color mode, scale, noise, and contrast for clearer OCR."""
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps

    img = ImageOps.exif_transpose(img)
    # Flatten transparency onto white so transparent PNG/WEBP images do not turn black
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[-1])
        img = bg
    elif img.mode != "RGB":
        img = img.convert("RGB")

    gray = ImageOps.grayscale(img)
    w, h = gray.size
    if w > 0 and h > 0:
        min_dim = min(w, h)
        max_dim = max(w, h)
        if min_dim < 1000 and max_dim < 2200:
            scale = min(2.0, 1200.0 / max(1.0, float(min_dim)))
            new_w, new_h = int(round(w * scale)), int(round(h * scale))
            gray = gray.resize((new_w, new_h), Image.Resampling.LANCZOS)
        elif max_dim > 3000:
            scale = 3000.0 / float(max_dim)
            gray = gray.resize((int(round(w * scale)), int(round(h * scale))), Image.Resampling.LANCZOS)

    denoised = gray.filter(ImageFilter.MedianFilter(size=3))
    contrasted = ImageOps.autocontrast(denoised, cutoff=1)
    return ImageEnhance.Sharpness(contrasted).enhance(1.3)


def read_image_ocr(path: Path, lang: str | None = None) -> Tuple[pd.DataFrame, dict]:
    """Extract text from a table image or receipt using Pillow + verified Tesseract OCR."""
    ext = path.suffix.lower().lstrip(".")
    if ext not in IMAGE_EXTENSIONS:
        raise DataError(
            f"Unsupported image format '.{ext}'. Supported formats: {', '.join(sorted(e.upper() for e in IMAGE_EXTENSIONS))}."
        )

    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError as exc:
        raise DataError("Image processing requires the Python 'Pillow' package. Run: pip install -r requirements.txt") from exc

    try:
        import pytesseract
    except ImportError as exc:
        raise DataError(
            "The Python 'pytesseract' package is missing (this is separate from the Tesseract program). "
            "Run: pip install -r requirements.txt"
        ) from exc

    exe, version = find_tesseract_executable()
    if not exe:
        raise DataError(
            "Tesseract OCR engine is not installed or could not be found on this computer "
            "(installing the Python 'pytesseract' package alone is not enough). "
            f"On Windows 10/11, install Tesseract from {TESSERACT_INSTALL_URL} "
            "or set TESSERACT_CMD in your .env file to the full path of tesseract.exe."
        )
    pytesseract.pytesseract.tesseract_cmd = exe

    available_langs = get_available_ocr_languages(exe)
    requested_lang = (lang or "").strip().lower()
    if requested_lang:
        req_parts = [p.strip() for p in requested_lang.split("+") if p.strip()]
        missing_req = [p for p in req_parts if available_langs and p not in available_langs]
        if missing_req:
            raise DataError(
                f"Required OCR language pack(s) not installed: {', '.join(missing_req)}. "
                f"Available packs: {', '.join(available_langs) or 'none'}. "
                "Install the missing .traineddata file(s) into Tesseract's tessdata folder."
            )
        selected_lang = "+".join(req_parts)
    else:
        present_priority = [lg for lg in PRIORITY_OCR_LANGUAGES if lg in available_langs]
        selected_lang = "+".join(present_priority) if present_priority else "eng"

    try:
        with Image.open(str(path)) as img:
            img.load()
            processed = preprocess_image_for_ocr(img)
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise DataError("This image file appears corrupted or unreadable. Please try a fresh JPG, PNG, BMP, TIFF, or WEBP image.") from exc

    try:
        text = pytesseract.image_to_string(processed, lang=selected_lang, config="--oem 3 --psm 6")
    except pytesseract.TesseractNotFoundError as exc:
        raise DataError(
            f"Tesseract OCR executable could not be started ({exe}). "
            f"Verify installation from {TESSERACT_INSTALL_URL} or update TESSERACT_CMD in .env."
        ) from exc
    except pytesseract.TesseractError as exc:
        raise DataError(f"OCR processing failed: {exc}") from exc
    except Exception as exc:
        raise DataError(f"Unexpected OCR error while reading this image: {exc}") from exc

    if not text or not text.strip():
        raise DataError(
            "No readable text was detected in this image. Try a sharper, brighter, straight-on photo or upload a CSV/Excel file."
        )

    df, warnings = _parse_ocr_lines_to_dataframe(text)
    missing_priority = [lg for lg in PRIORITY_OCR_LANGUAGES if lg not in available_langs]
    if missing_priority:
        warnings.append(
            f"Some priority OCR language packs are not installed ({', '.join(missing_priority)}). "
            f"Currently using: {selected_lang}."
        )
    return df, {
        "source_format": ext,
        "extraction_method": "tesseract_ocr",
        "tesseract_executable": exe,
        "tesseract_version": version,
        "ocr_language": selected_lang,
        "ocr_available_languages": available_langs,
        "missing_priority_languages": missing_priority,
        "raw_text_preview": text[:4000],
        "warnings": warnings,
    }

def read_any_dataset_file(path: Path | str, extension: str) -> Tuple[pd.DataFrame, dict]:
    """Unified entry point to read CSV, XLSX, XLS, TXT, JSON, PDF tables, or OCR images."""
    p = Path(path)
    ext = str(extension or p.suffix).lower().lstrip(".")
    if ext in ("csv", "txt"):
        df, meta = read_delimited_text(p)
        is_doc = False
    elif ext in ("xlsx", "xls"):
        df, meta = read_excel_file(p, ext)
        is_doc = False
    elif ext == "json":
        df, meta = read_json_file(p)
        is_doc = False
    elif ext == "pdf":
        df, meta = read_pdf_tables(p)
        is_doc = True
    elif ext in IMAGE_EXTENSIONS:
        df, meta = read_image_ocr(p)
        is_doc = True
    else:
        raise DataError(
            f"Unsupported file type '.{ext}'. Supported types: CSV, XLSX, XLS, TXT, JSON, PDF tables, PNG, JPG."
        )
    validation = validate_extracted_dataframe(df, is_document_extraction=is_doc)
    meta["validation"] = validation
    meta["requires_verification"] = validation["requires_verification"]
    meta["confidence"] = validation["confidence"]
    meta["confidence_band"] = validation["confidence_band"]
    return df, meta


def dataframe_to_excel_bytes(df: pd.DataFrame, sheet_name: str = "Data") -> io.BytesIO:
    """Convert any DataFrame to an in-memory .xlsx workbook."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=(sheet_name or "Data")[:31])
    buf.seek(0)
    return buf


def dataframe_to_csv_bytes(df: pd.DataFrame) -> io.BytesIO:
    """Convert any DataFrame to UTF-8 BOM CSV bytes (Excel-friendly for Amharic/Arabic)."""
    buf = io.BytesIO(df.to_csv(index=False).encode("utf-8-sig"))
    buf.seek(0)
    return buf


def validate_extracted_dataframe(df: pd.DataFrame, is_document_extraction: bool = False) -> dict:
    """Perform row-level validation on extracted PDF/OCR tables or uploaded spreadsheets.

    Returns confidence score (0-100), band, missing columns, and row-level issues.
    Never fabricates missing values.
    """
    issues = []
    if df is None or df.empty:
        return {
            "confidence": 0,
            "confidence_band": "low",
            "requires_verification": True,
            "missing_columns": ["date", "total_amount"],
            "row_issues": [],
            "issues_count": 0,
        }

    cols_low = {str(c).lower().strip(): c for c in df.columns}
    has_date = any(k in cl for cl in cols_low for k in ("date", "ቀን"))
    has_total = any(k in cl for cl in cols_low for k in ("total", "amount", "revenue", "sales", "ጠቅላላ"))
    has_qty = any(k in cl for cl in cols_low for k in ("qty", "quantity", "units", "ብዛት"))
    has_price = any(k in cl for cl in cols_low for k in ("price", "ዋጋ"))

    missing_cols = []
    if not has_date:
        missing_cols.append("date")
    if not (has_total or (has_qty and has_price)):
        missing_cols.append("total_amount (or quantity + unit_price)")

    date_col = next((orig for cl, orig in cols_low.items() if "date" in cl or "ቀን" in cl), None)
    qty_col = next((orig for cl, orig in cols_low.items() if any(k in cl for k in ("qty", "quantity", "units", "ብዛት"))), None)
    price_col = next((orig for cl, orig in cols_low.items() if "price" in cl or "ዋጋ" in cl), None)
    total_col = next((orig for cl, orig in cols_low.items() if any(k in cl for k in ("total", "amount", "revenue", "sales", "ጠቅላላ"))), None)

    for idx, row in df.head(200).iterrows():
        row_num = int(idx) + 1
        if date_col is not None:
            dv = str(row.get(date_col, "") or "").strip()
            if not dv:
                issues.append({"row": row_num, "field": date_col, "issue": "Missing date"})
        if qty_col is not None:
            qv = str(row.get(qty_col, "") or "").replace(",", "").strip()
            try:
                qf = float(qv)
                if qf == 0:
                    issues.append({"row": row_num, "field": qty_col, "issue": "Quantity is zero"})
            except ValueError:
                issues.append({"row": row_num, "field": qty_col, "issue": f"Invalid number: '{qv}'"})
        if price_col is not None:
            pv = str(row.get(price_col, "") or "").replace(",", "").strip()
            try:
                pf = float(pv)
                if pf < 0:
                    issues.append({"row": row_num, "field": price_col, "issue": "Negative unit price"})
            except ValueError:
                issues.append({"row": row_num, "field": price_col, "issue": f"Invalid price: '{pv}'"})
        if qty_col is not None and price_col is not None and total_col is not None:
            try:
                qf = float(str(row.get(qty_col, "") or "").replace(",", "").strip())
                pf = float(str(row.get(price_col, "") or "").replace(",", "").strip())
                tf = float(str(row.get(total_col, "") or "").replace(",", "").strip())
                expected = qf * pf
                if expected != 0 and abs(tf - expected) / max(1.0, abs(expected)) > 0.02:
                    issues.append({
                        "row": row_num,
                        "field": total_col,
                        "issue": f"Total ({tf:,.2f}) differs from Qty x Price ({expected:,.2f})",
                    })
            except ValueError:
                pass

    base_score = 72 if is_document_extraction else 98
    penalty = len(missing_cols) * 18 + min(40, len(issues) * 5)
    score = max(10, min(100, base_score - penalty))
    band = "high" if score >= 85 else ("medium" if score >= 60 else "low")
    return {
        "confidence": score,
        "confidence_band": band,
        "requires_verification": bool(is_document_extraction or missing_cols or issues),
        "missing_columns": missing_cols,
        "row_issues": issues[:50],
        "issues_count": len(issues),
    }
