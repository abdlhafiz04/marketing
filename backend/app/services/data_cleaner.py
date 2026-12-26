"""Clean and prepare uploaded sales data (Ethiopian-first: EC/GC calendar + ETB aware).

Features:
- Accepts optional `day_first` (True / False / None) and `calendar_mode` ('gc', 'ec', 'auto').
- Preserves original uploaded date text in `original_date`.
- Converts Ethiopian Calendar (EC) dates with exact JDN math (handles leap years & Pagume).
- Adds `date_ec` formatted Ethiopian Calendar date column to every cleaned row.
- Detects currency symbols (ETB, Birr, USD, EUR, etc.) and warns on mixed currencies.
- Refund-aware: legitimate negative quantities/totals are FLAGGED with `is_refund=True`
  and PRESERVED rather than silently deleted.
- Standardizes product/category casing ('milk' and 'Milk' -> one name).
- Generates a plain-language 'YOUR FILE IS READY' cleaning report.
"""
import re

import numpy as np
import pandas as pd

from app.services.data_loader import STANDARD_FIELDS
from app.utils.currency import detect_currencies_in_dataframe
from app.utils.errors import DataError
from app.utils.ethiopian_calendar import (
    detect_calendar_from_series,
    format_ec_date,
    parse_ethiopian_date_string,
)

TEXT_FIELDS = ["transaction_id", "customer_id", "product", "category"]
LABEL_FIELDS = ["product", "category"]
NUMBER_FIELDS = ["quantity", "unit_price", "total_amount", "unit_cost", "stock_qty"]
EMPTY_WORDS = {"", "nan", "none", "null", "n/a", "na", "-"}
_CURRENCY_STRIP_RE = re.compile(r"(?:etb|birr|br\.?|usd|eur|gbp|kes|sar|aed|ብር|[\$€£])", re.IGNORECASE)


def _clean_text(series):
    """Trim spaces and turn empty words (like 'NULL') into real missing values."""
    text = series.astype("object")
    text = text.where(text.notna(), "").astype(str).str.strip().str.replace(r"\s+", " ", regex=True)
    return text.mask(text.str.lower().isin(EMPTY_WORDS))


def _standardize_labels(series):
    """Use one spelling for text differing only by upper/lower case. Return (series, changed_count)."""
    if series.dropna().empty:
        return series, 0
    lowered = series.str.lower()
    best_spelling = series.groupby(lowered).agg(lambda values: values.value_counts().idxmax())
    result = lowered.map(best_spelling)
    changed = int((result.notna() & (result != series)).sum())
    return result, changed


def _to_number(series):
    """Parse numbers safely while stripping commas and known currency labels (ETB, Br, Birr, $, €)."""
    cleaned = _clean_text(series)
    stripped = cleaned.str.replace(_CURRENCY_STRIP_RE, "", regex=True)
    stripped = stripped.str.replace(",", "", regex=False).str.strip()
    return pd.to_numeric(stripped, errors="coerce")


def _parse_dates(series, day_first=None, calendar_mode="gc"):
    """Parse Gregorian or Ethiopian Calendar dates safely.

    Returns (normalized_gc_timestamp_series, calendar_used, calendar_warnings).
    """
    cleaned = _clean_text(series)
    mode = str(calendar_mode or "gc").strip().lower()
    warnings = []

    if mode == "auto":
        hint = detect_calendar_from_series(cleaned)
        if hint["detected"] == "ec":
            mode = "ec"
            warnings.append("Detected Ethiopian Calendar (E.C.) dates and converted them accurately for analysis.")
        elif hint["detected"] == "ambiguous":
            mode = "gc"
            warnings.append(hint["reason"])
        else:
            mode = "gc"

    if mode == "ec":
        df_flag = True if day_first is None else day_first
        converted = cleaned.apply(lambda v: parse_ethiopian_date_string(v, day_first=df_flag) if pd.notna(v) else None)
        parsed = pd.to_datetime(converted, errors="coerce")
        if parsed.dt.tz is not None:
            parsed = parsed.dt.tz_localize(None)
        return parsed.dt.normalize(), "EC", warnings

    if day_first is True:
        parsed = pd.to_datetime(cleaned, errors="coerce", dayfirst=True, format="mixed")
    elif day_first is False:
        parsed = pd.to_datetime(cleaned, errors="coerce", dayfirst=False, format="mixed")
    else:
        parsed = pd.to_datetime(cleaned, errors="coerce", format="mixed")
    if not pd.api.types.is_datetime64_any_dtype(parsed):
        raise DataError("The date column could not be read. Please use dates like 2024-05-31 or 31/05/2024.")
    if parsed.dt.tz is not None:
        parsed = parsed.dt.tz_localize(None)
    return parsed.dt.normalize(), "GC", warnings


def _remove_rows(df, mask, total_rows, reason, max_percent):
    """Remove rows matching mask, stopping with DataError if too many rows would be lost."""
    count = int(mask.sum())
    if count == 0:
        return df, 0
    percent = (count / total_rows * 100) if total_rows > 0 else 0.0
    if percent > max_percent:
        raise DataError(
            f"{count} of {total_rows} rows ({percent:.0f}%) {reason}. This is too many to remove safely, "
            "so nothing was changed. Please check your column choices or calendar format (E.C. vs G.C.)."
        )
    return df[~mask], count


def clean_dataset(raw_df, mapping, max_removed_percent=20, day_first=None, calendar_mode="gc", default_currency="ETB"):
    """Return (clean_df, report). Backward compatible with 3- and 4-argument callers."""
    raw = raw_df.reset_index(drop=True)
    df = pd.DataFrame(index=raw.index)
    for field, column in mapping.items():
        if column and column in raw.columns:
            df[field] = raw[column]

    total_rows = len(df)
    if total_rows == 0:
        raise DataError("The dataset has no rows to clean.")

    actions, warnings = [], []
    currency_info = detect_currencies_in_dataframe(raw)
    if currency_info.get("warning"):
        warnings.append(currency_info["warning"])

    selected_cur = str(default_currency or "ETB").strip().upper()
    detected_cur = currency_info.get("detected")
    is_mixed_cur = bool(currency_info.get("mixed"))
    if is_mixed_cur:
        currency_source = "mixed"
        currency_used = selected_cur
        currency_notice = currency_info.get("warning")
    elif detected_cur:
        currency_source = "detected"
        currency_used = detected_cur
        currency_notice = f"Currency detected from your file: {detected_cur}."
    else:
        currency_source = "selected_default"
        currency_used = selected_cur
        currency_notice = f"Currency not identified. We are using {selected_cur} because it is your selected business currency."
        warnings.append(currency_notice)

    report = {
        "rows_original": total_rows,
        "date_mode": "day_first" if day_first is True else ("month_first" if day_first is False else "auto"),
        "currency_detected": detected_cur,
        "currency_used": currency_used,
        "currency_source": currency_source,
        "currency_notice": currency_notice,
        "currency_mixed": is_mixed_cur,
        "currencies_found": currency_info.get("found", []),
    }

    # 1. Text columns & product standardization
    for field in TEXT_FIELDS:
        if field in df:
            df[field] = _clean_text(df[field])
    changed_products = 0
    changed_categories = 0
    if "product" in df:
        df["product"], changed_products = _standardize_labels(df["product"])
    if "category" in df:
        df["category"], changed_categories = _standardize_labels(df["category"])
    changed_labels = changed_products + changed_categories
    if changed_labels:
        actions.append(f"Made {changed_labels} product/category names consistent (for example 'milk' and 'Milk' became one name).")

    # 2. Dates (preserve original_date, convert EC->GC accurately if needed)
    if "date" not in df:
        raise DataError("A Transaction Date column is required.")
    df["original_date"] = _clean_text(df["date"])
    df["date"], calendar_used, cal_warnings = _parse_dates(df["date"], day_first=day_first, calendar_mode=calendar_mode)
    warnings.extend(cal_warnings)
    report["calendar_used"] = calendar_used
    if calendar_used == "EC":
        actions.append("Converted Ethiopian Calendar (E.C.) dates accurately to normalized dates for charts and trends, keeping original dates.")

    # 3. Numbers (ETB / currency symbol tolerant)
    invalid_numbers = 0
    for field in NUMBER_FIELDS:
        if field in df:
            before = _clean_text(df[field])
            df[field] = _to_number(df[field])
            invalid_numbers += int((before.notna() & df[field].isna()).sum())
    if invalid_numbers:
        warnings.append(f"{invalid_numbers} values in number columns were not numbers. They were marked as missing.")
    report["invalid_numbers"] = invalid_numbers

    # Missing values summary before row filtering
    missing_list = [
        {"column": STANDARD_FIELDS[field]["label"], "missing": int(df[field].isna().sum())}
        for field in STANDARD_FIELDS
        if field in df
    ]
    report["missing"] = missing_list
    missing_values_total = sum(item["missing"] for item in missing_list)

    # 4. Drop rows with missing/invalid dates
    df, count = _remove_rows(df, df["date"].isna(), total_rows, "have a missing or invalid date", max_removed_percent)
    report["invalid_dates"] = count
    if count:
        actions.append(f"Removed {count} rows with a missing or invalid date.")

    # 5. Refund-aware handling: preserve legitimate negative quantities/totals and flag them
    is_refund = pd.Series(False, index=df.index)
    if "quantity" in df:
        is_refund |= df["quantity"] < 0
    if "total_amount" in df:
        is_refund |= df["total_amount"] < 0
    df["is_refund"] = is_refund.astype(bool)

    invalid = pd.Series(False, index=df.index)
    if "quantity" in df:
        invalid |= df["quantity"] == 0
    if "unit_price" in df:
        invalid |= df["unit_price"] < 0
    df, count = _remove_rows(df, invalid, total_rows, "have zero quantity or a negative unit price", max_removed_percent)
    report["invalid_values_removed"] = count
    if count:
        actions.append(f"Removed {count} rows with zero quantity or a negative unit price.")

    # 6. Totals: compute when missing, warn on mismatches
    if "total_amount" not in df:
        df["total_amount"] = np.nan
    report["totals_calculated"] = 0
    report["total_mismatch"] = 0
    if "quantity" in df and "unit_price" in df:
        calculated = df["quantity"] * df["unit_price"]
        fill = df["total_amount"].isna() & calculated.notna()
        df.loc[fill, "total_amount"] = calculated[fill]
        report["totals_calculated"] = int(fill.sum())
        both = df["total_amount"].notna() & calculated.notna() & ~fill
        same = np.isclose(df["total_amount"].fillna(0), calculated.fillna(0), rtol=0.01, atol=0.01)
        report["total_mismatch"] = int((both & ~same).sum())
    if report["totals_calculated"]:
        actions.append(f"Calculated {report['totals_calculated']} missing totals as Quantity x Unit Price.")
    if report["total_mismatch"]:
        warnings.append(
            f"{report['total_mismatch']} rows have a Total Amount that differs from Quantity x Unit Price. "
            "We kept the supplied Total Amount."
        )

    df, count = _remove_rows(df, df["total_amount"].isna(), total_rows, "have no total and it cannot be calculated", max_removed_percent)
    report["missing_total_removed"] = count
    if count:
        actions.append(f"Removed {count} rows where the total amount is missing and cannot be calculated.")

    # 7. Exact duplicates
    check_cols = [c for c in ["transaction_id", "customer_id", "product", "date", "quantity", "total_amount"] if c in df.columns]
    dup_mask = df.duplicated(subset=check_cols, keep="first") if check_cols else pd.Series(False, index=df.index)
    dup_found = int(dup_mask.sum())
    report["duplicates_found"] = dup_found
    if "transaction_id" in df and df["transaction_id"].notna().all():
        df = df[~dup_mask]
        report["duplicates_removed"] = dup_found
        if dup_found:
            actions.append(f"Removed {dup_found} exact duplicate transaction rows.")
    else:
        report["duplicates_removed"] = 0
        if dup_found:
            warnings.append(f"Found {dup_found} repeated rows without complete Transaction IDs; kept them to avoid removing legitimate repeat sales.")

    # Recompute refund stats AFTER duplicate removal
    refund_count = int(df["is_refund"].sum())
    refund_amount = float(df.loc[df["is_refund"], "total_amount"].sum()) if refund_count else 0.0
    report["refund_count"] = refund_count
    report["refund_amount"] = round(refund_amount, 2)
    if refund_count:
        actions.append(
            f"Preserved and flagged {refund_count} refund/return rows (net impact: {refund_amount:,.2f}) instead of deleting them."
        )

    # 8. Customer ID availability summary
    has_cust = "customer_id" in df.columns and df["customer_id"].notna().any()
    report["customer_available"] = bool(has_cust)
    report["missing_customer_rows"] = int(df["customer_id"].isna().sum()) if "customer_id" in df.columns else len(df)
    if not has_cust:
        warnings.append("No Customer ID column available. Customer grouping will be skipped honestly.")

    # 9. Derived GC & EC calendar features for dashboards, filters, and reports
    if not df.empty:
        df["year"] = df["date"].dt.year
        df["month"] = df["date"].dt.month
        df["weekday"] = df["date"].dt.day_name()
        df["year_month"] = df["date"].dt.strftime("%Y-%m")
        df["date_ec"] = df["date"].apply(lambda d: format_ec_date(d, include_name=False))
        df["currency"] = currency_used

    df = df.reset_index(drop=True)
    report["rows_final"] = len(df)
    report["rows_removed"] = total_rows - len(df)
    report["date_min"] = str(df["date"].min().date()) if not df.empty else None
    report["date_max"] = str(df["date"].max().date()) if not df.empty else None
    report["date_min_ec"] = format_ec_date(df["date"].min()) if not df.empty else None
    report["date_max_ec"] = format_ec_date(df["date"].max()) if not df.empty else None
    report["standardized_product_names"] = changed_products
    report["standardized_categories"] = changed_categories
    report["actions"] = actions
    report["warnings"] = warnings

    # Plain-language "YOUR FILE IS READY" summary card payload
    attention_count = int(report["total_mismatch"] + report["invalid_numbers"] + (dup_found if report["duplicates_removed"] == 0 else 0))
    report["ready_summary"] = {
        "headline": "YOUR FILE IS READY",
        "original_records": total_rows,
        "records_retained": len(df),
        "duplicates_removed": report["duplicates_removed"],
        "missing_values": missing_values_total,
        "invalid_dates": report["invalid_dates"],
        "corrected_formats": changed_labels + report["totals_calculated"],
        "standardized_product_names": changed_products,
        "records_requiring_attention": attention_count,
        "calendar_used": calendar_used,
        "currency_detected": report["currency_detected"],
        "currency_used": report["currency_used"],
        "currency_source": report["currency_source"],
        "currency_notice": report["currency_notice"],
        "plain_summary": (
            f"We checked {total_rows:,} records and kept {len(df):,} clean sales rows ready for analysis. "
            f"Dates are stored in both Gregorian (G.C.) and Ethiopian (E.C.) calendars."
        ),
    }
    return df, report
