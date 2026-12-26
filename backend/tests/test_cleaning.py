"""Tests for data cleaning."""
import pytest

from app.services.data_cleaner import clean_dataset
from app.utils.errors import DataError
from app.utils.validators import validate_mapping
from helpers import COLUMNS, MAPPING, SMALL_ROWS, cleaned, raw_frame


def test_clean_data_keeps_rows_and_adds_features():
    df, report = clean_dataset(raw_frame(SMALL_ROWS), MAPPING)
    assert len(df) == 5 and report["rows_removed"] == 0
    assert {"year", "month", "weekday", "year_month"} <= set(df.columns)
    assert df["total_amount"].sum() == 60


def test_missing_total_is_calculated():
    rows = [("T1", "C1", "Milk", "Dairy", "3", "10", "2024-01-01", "")]
    df, report = clean_dataset(raw_frame(rows), MAPPING)
    assert df["total_amount"].iloc[0] == 30 and report["totals_calculated"] == 1


def test_rows_without_any_total_are_removed_and_reported():
    rows = SMALL_ROWS + [("T9", "C1", "Milk", "Dairy", "", "", "2024-03-01", "")]
    df, report = clean_dataset(raw_frame(rows), MAPPING)
    assert len(df) == 5 and report["missing_total_removed"] == 1


def test_exact_duplicates_are_removed_when_transaction_id_exists():
    df, report = clean_dataset(raw_frame(SMALL_ROWS + [SMALL_ROWS[0]]), MAPPING)
    assert len(df) == 5 and report["duplicates_removed"] == 1


def test_invalid_dates_are_removed_and_reported():
    rows = SMALL_ROWS + [("T8", "C1", "Milk", "Dairy", "1", "10", "not a date", "10")]
    df, report = clean_dataset(raw_frame(rows), MAPPING)
    assert len(df) == 5 and report["invalid_dates"] == 1
    assert any("invalid date" in action for action in report["actions"])


def test_negative_quantity_refund_preserved_and_zero_removed():
    # Legitimate refund (negative qty and negative total, positive unit price) is kept and flagged
    refund_row = ("T7", "C1", "Milk", "Dairy", "-2", "10", "2024-03-01", "-20")
    zero_row = ("T8", "C1", "Milk", "Dairy", "0", "10", "2024-03-02", "0")
    df, report = clean_dataset(raw_frame(SMALL_ROWS + [refund_row, zero_row]), MAPPING, max_removed_percent=50)
    assert len(df) == 6
    assert report["invalid_values_removed"] == 1
    assert report["refund_count"] == 1
    assert report["refund_amount"] == -20.0
    flagged = df[df["is_refund"]]
    assert len(flagged) == 1
    assert flagged["transaction_id"].iloc[0] == "T7"
    assert flagged["quantity"].iloc[0] == -2
    assert flagged["total_amount"].iloc[0] == -20


def test_negative_unit_price_is_removed():
    bad_price_row = ("T9", "C1", "Milk", "Dairy", "1", "-10", "2024-03-03", "-10")
    df, report = clean_dataset(raw_frame(SMALL_ROWS + [bad_price_row]), MAPPING, max_removed_percent=50)
    assert len(df) == 5
    assert report["invalid_values_removed"] == 1


def test_text_in_number_column_is_treated_as_missing():
    rows = SMALL_ROWS + [("T6", "C1", "Milk", "Dairy", "two", "10", "2024-03-01", "20")]
    df, report = clean_dataset(raw_frame(rows), MAPPING)
    assert report["invalid_numbers"] == 1 and len(df) == 6


def test_too_many_bad_rows_stops_cleaning():
    rows = [("T1", "C1", "Milk", "Dairy", "1", "10", "bad", "10")] * 6 + list(SMALL_ROWS[:4])
    with pytest.raises(DataError, match="too many"):
        clean_dataset(raw_frame(rows), MAPPING)


def test_same_product_with_different_case_becomes_one_name():
    rows = [("T1", "C1", "milk", "Dairy", "1", "10", "2024-01-01", "10"),
            ("T2", "C1", "Milk", "Dairy", "1", "10", "2024-01-02", "10"),
            ("T3", "C1", "MILK ", "Dairy", "1", "10", "2024-01-03", "10")]
    df, _report = clean_dataset(raw_frame(rows), MAPPING)
    assert df["product"].nunique() == 1


def test_missing_customer_ids_are_never_invented():
    rows = SMALL_ROWS + [("T5", "", "Milk", "Dairy", "1", "10", "2024-03-01", "10")]
    df, report = clean_dataset(raw_frame(rows), MAPPING)
    assert df["customer_id"].isna().sum() == 1 and report["missing_customer_rows"] == 1


def test_no_customer_column_gives_a_warning():
    mapping = {key: value for key, value in MAPPING.items() if key != "customer_id"}
    df, report = clean_dataset(raw_frame(SMALL_ROWS), mapping)
    assert "customer_id" not in df and report["customer_available"] is False
    assert any("Customer ID" in warning for warning in report["warnings"])


def test_original_data_is_not_changed():
    raw = raw_frame(SMALL_ROWS + [SMALL_ROWS[0]])
    before = raw.copy()
    clean_dataset(raw, MAPPING)
    assert raw.equals(before)


def test_mapping_validation_messages():
    assert validate_mapping(MAPPING, COLUMNS) == []
    assert any("Transaction Date" in e for e in validate_mapping({**MAPPING, "date": ""}, COLUMNS))
    assert any("only one time" in e for e in validate_mapping({**MAPPING, "product": "category"}, COLUMNS))
    no_money = {**MAPPING, "total_amount": "", "unit_price": ""}
    assert any("Total Amount" in e for e in validate_mapping(no_money, COLUMNS))
