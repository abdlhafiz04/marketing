"""Tests for sales numbers and business insights."""
import pandas as pd

from app.services.business_insights import generate_insights
from app.services.sales_analyzer import (
    apply_filters, complete_period_revenue, compute_kpis, revenue_by_period, top_items, weekday_revenue,
)
from helpers import COLUMNS, MAPPING, cleaned, raw_frame


def test_kpis_match_hand_calculation():
    kpis = compute_kpis(cleaned())
    assert kpis["revenue"] == 60
    assert kpis["transactions"] == 4
    assert kpis["average_transaction"] == 15
    assert kpis["customers"] == 3 and kpis["products"] == 2
    assert kpis["average_quantity"] == 2.0


def test_kpis_are_none_when_columns_are_missing():
    mapping = {key: value for key, value in MAPPING.items() if key not in ("customer_id", "product", "quantity")}
    from app.services.data_cleaner import clean_dataset
    df, _ = clean_dataset(raw_frame([r for r in [("T1", "C1", "Milk", "Dairy", "2", "10", "2024-01-01", "20")]]), mapping)
    kpis = compute_kpis(df)
    assert kpis["customers"] is None and kpis["products"] is None and kpis["average_quantity"] is None


def test_filters_by_date_and_category():
    df = cleaned()
    assert len(apply_filters(df, start="2024-02-01")) == 2
    assert len(apply_filters(df, end="2024-01-31")) == 3
    assert apply_filters(df, category="Bakery")["total_amount"].sum() == 20
    assert len(apply_filters(df, start="not a date")) == 5  # a wrong filter is ignored


def test_monthly_revenue_values():
    monthly = revenue_by_period(cleaned(), "M")
    assert list(monthly.values) == [35, 25]


def test_top_items_are_sorted_by_revenue():
    top = top_items(cleaned(), "product")
    assert list(top.index) == ["Milk", "Bread"] and top["Milk"] == 40


def test_weekday_revenue_has_seven_days():
    assert len(weekday_revenue(cleaned())) == 7


def test_partial_first_and_last_weeks_are_removed():
    days = pd.date_range("2024-01-03", "2024-01-23")  # starts on Wednesday, ends on Tuesday
    rows = [(f"T{i}", "C1", "Milk", "Dairy", "1", "10", d.strftime("%Y-%m-%d"), "10") for i, d in enumerate(days)]
    weeks = complete_period_revenue(cleaned(rows), "W")
    assert len(weeks) == 2 and list(weeks.values) == [70, 70]


def test_insights_come_from_real_numbers(sample_df):
    items = generate_insights(sample_df)
    assert len(items) >= 4
    assert all({"title", "text", "how"} <= set(item) for item in items)
    best = sample_df.groupby("product")["total_amount"].sum().idxmax()
    assert best in items[0]["text"]


def test_sample_dataset_is_consistent(sample_df):
    assert sample_df["total_amount"].gt(0).all()
    assert (sample_df["quantity"] * sample_df["unit_price"]).round(2).eq(sample_df["total_amount"].round(2)).all()
    assert sample_df["customer_id"].nunique() > 200 and sample_df["product"].nunique() > 20
