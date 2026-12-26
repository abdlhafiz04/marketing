"""Sales numbers: filters, KPIs and revenue tables.

All values are calculated from the uploaded data. Nothing is hard-coded.
Used by: analytics_routes.py, sales_forecasting.py, business_insights.py, bi_routes.py
"""
import pandas as pd

WEEKDAY_ORDER = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def apply_filters(df, start=None, end=None, category=None, product=None):
    """Return only the rows that match the filters."""
    result = df
    start_date = pd.to_datetime(start, errors="coerce") if start else pd.NaT
    end_date = pd.to_datetime(end, errors="coerce") if end else pd.NaT
    if pd.notna(start_date):
        result = result[result["date"] >= start_date]
    if pd.notna(end_date):
        result = result[result["date"] <= end_date]
    if category and "category" in result:
        result = result[result["category"] == category]
    if product and "product" in result:
        result = result[result["product"] == product]
    return result


def filter_options(df):
    """Values for the filter menus."""
    return {
        "min_date": df["date"].min().strftime("%Y-%m-%d"),
        "max_date": df["date"].max().strftime("%Y-%m-%d"),
        "categories": sorted(df["category"].dropna().unique()) if "category" in df else [],
        "products": sorted(df["product"].dropna().unique())[:500] if "product" in df else [],
    }


def _refund_mask(df):
    """Boolean mask identifying legitimate refund/return rows without double-counting."""
    if "is_refund" in df.columns:
        return df["is_refund"].fillna(False).astype(bool)
    mask = pd.Series(False, index=df.index)
    if "total_amount" in df.columns:
        mask |= pd.to_numeric(df["total_amount"], errors="coerce") < 0
    if "quantity" in df.columns:
        mask |= pd.to_numeric(df["quantity"], errors="coerce") < 0
    return mask


def transaction_values(df):
    """Money value of each transaction. One transaction can have many rows (items)."""
    if "transaction_id" in df:
        with_id = df.dropna(subset=["transaction_id"]).groupby("transaction_id")["total_amount"].sum()
        without_id = df.loc[df["transaction_id"].isna(), "total_amount"]  # each row counts as one transaction
        return pd.concat([with_id, without_id], ignore_index=True)
    return df["total_amount"].reset_index(drop=True)


def _quantity_per_transaction(df):
    """Total quantity of each transaction (rows without Transaction ID count as one transaction each)."""
    if "transaction_id" in df:
        with_id = df.dropna(subset=["transaction_id"]).groupby("transaction_id")["quantity"].sum()
        without_id = df.loc[df["transaction_id"].isna(), "quantity"]
        return pd.concat([with_id, without_id], ignore_index=True)
    return df["quantity"].reset_index(drop=True)


def compute_kpis(df):
    """KPI values calculated directly from the active dataset.

    'revenue' is net revenue (positive sales + negative refunds).
    Refund rows are tracked separately in 'refund_count' and 'refund_amount'
    and never double-counted.
    """
    values = transaction_values(df)
    revenue = float(df["total_amount"].sum())
    transactions = int(len(values))

    refund_mask = _refund_mask(df)
    refund_count = int(refund_mask.sum())
    refund_amount = float(df.loc[refund_mask, "total_amount"].sum()) if refund_count else 0.0
    gross_revenue = float(df.loc[~refund_mask, "total_amount"].sum())

    average_quantity = None
    if "quantity" in df:
        average_quantity = float(_quantity_per_transaction(df).mean())

    return {
        "revenue": revenue,
        "gross_revenue": gross_revenue,
        "refund_count": refund_count,
        "refund_amount": round(refund_amount, 2),
        "transactions": transactions,
        "average_transaction": revenue / transactions if transactions else 0.0,
        "customers": int(df["customer_id"].nunique()) if "customer_id" in df else None,
        "products": int(df["product"].nunique()) if "product" in df else None,
        "average_quantity": average_quantity,
    }


def _revenue_by_period_index(df, freq):
    """Revenue per period (D, W or M) with a PeriodIndex. Empty periods get 0."""
    periods = df["date"].dt.to_period(freq)
    sales = df.groupby(periods)["total_amount"].sum()
    full_range = pd.period_range(sales.index.min(), sales.index.max(), freq=freq)
    return sales.reindex(full_range, fill_value=0.0)


def revenue_by_period(df, freq):
    """Revenue per day ('D'), week ('W') or month ('M'). The index is the start date of each period."""
    if df.empty:
        return pd.Series(dtype=float)
    sales = _revenue_by_period_index(df, freq)
    sales.index = sales.index.to_timestamp()
    return sales


def complete_period_revenue(df, freq):
    """Like revenue_by_period, but the first and last period are removed
    if the data does not cover them fully (a half week would look like a sales drop).
    Returns a Series with a PeriodIndex."""
    if df.empty:
        return pd.Series(dtype=float)
    sales = _revenue_by_period_index(df, freq)
    if df["date"].min() > sales.index[0].start_time.normalize():
        sales = sales.iloc[1:]
    if len(sales) and df["date"].max() < sales.index[-1].end_time.normalize():
        sales = sales.iloc[:-1]
    return sales


def top_items(df, column, n=10, value="total_amount"):
    """Top n products or categories by revenue (or by quantity). Empty if the column is missing."""
    if column not in df or value not in df:
        return pd.Series(dtype=float)
    return df.dropna(subset=[column]).groupby(column)[value].sum().sort_values(ascending=False).head(n)


def weekday_revenue(df):
    """Total revenue per weekday. Safely derives weekday from 'date' if missing."""
    if df.empty:
        return pd.Series(0.0, index=WEEKDAY_ORDER)
    if "weekday" in df.columns:
        weekdays = df["weekday"]
    elif "date" in df.columns:
        weekdays = pd.to_datetime(df["date"], errors="coerce").dt.day_name()
    else:
        return pd.Series(0.0, index=WEEKDAY_ORDER)
    return df.groupby(weekdays)["total_amount"].sum().reindex(WEEKDAY_ORDER, fill_value=0.0)


def orders_per_customer(df):
    """How many transactions each customer made."""
    if "customer_id" not in df:
        return pd.Series(dtype=float)
    data = df.dropna(subset=["customer_id"])
    if "transaction_id" in data:
        return data.groupby("customer_id")["transaction_id"].nunique()
    return data.groupby("customer_id")["date"].nunique()
