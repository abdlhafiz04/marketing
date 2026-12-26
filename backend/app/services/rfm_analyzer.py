"""RFM analysis: Recency, Frequency, Monetary.

Recency   = days between the customer's last purchase and the "snapshot" day
            (snapshot = last date in the data + 1 day). Lower is better.
Frequency = number of different transactions (or purchase days if there is no Transaction ID).
Monetary  = total money spent by the customer.
"""
import pandas as pd

from app.utils.errors import DataError


def compute_rfm(df, snapshot_date=None):
    """Return one row per customer with recency, frequency and monetary."""
    if "customer_id" not in df:
        raise DataError(
            "Customer segmentation needs a Customer ID column, and this dataset does not have one. "
            "We do not create customer information, because the result would not be reliable."
        )
    data = df.dropna(subset=["customer_id"])
    if data.empty:
        raise DataError("All rows have an empty Customer ID, so customers cannot be analyzed.")

    snapshot = snapshot_date or (data["date"].max() + pd.Timedelta(days=1))
    grouped = data.groupby("customer_id")

    # Count transactions if every row has a Transaction ID, otherwise count purchase days
    if "transaction_id" in data and data["transaction_id"].notna().all():
        frequency = grouped["transaction_id"].nunique()
    else:
        frequency = grouped["date"].nunique()

    rfm = pd.DataFrame(
        {
            "recency": (snapshot - grouped["date"].max()).dt.days,
            "frequency": frequency,
            "monetary": grouped["total_amount"].sum().round(2),
        }
    )
    return rfm.reset_index()
