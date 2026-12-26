"""Small helpers shared by the test files."""
import pandas as pd

from app.services.data_cleaner import clean_dataset

COLUMNS = ["transaction_id", "customer_id", "product", "category", "quantity", "unit_price", "date", "total_amount"]
MAPPING = {column: column for column in COLUMNS}

# A tiny dataset with numbers that are easy to check by hand
SMALL_ROWS = [
    ("T1", "C1", "Milk", "Dairy", "2", "10", "2024-01-01", "20"),
    ("T1", "C1", "Bread", "Bakery", "1", "5", "2024-01-01", "5"),
    ("T2", "C2", "Milk", "Dairy", "1", "10", "2024-01-15", "10"),
    ("T3", "C1", "Bread", "Bakery", "3", "5", "2024-02-10", "15"),
    ("T4", "C3", "Milk", "Dairy", "1", "10", "2024-02-20", "10"),
]


def raw_frame(rows, columns=COLUMNS):
    """Make a raw (all text) table like the one we read from an uploaded file."""
    return pd.DataFrame(rows, columns=columns)


def cleaned(rows=SMALL_ROWS):
    clean_df, _report = clean_dataset(raw_frame(rows), MAPPING)
    return clean_df
