"""Create the SYNTHETIC sample dataset (data/sample_data.csv).

All records are made up by this script with a random generator. They are not real business data.
Run from the project folder:  python scripts/generate_sample_data.py
The seed is fixed, so everybody gets the same file.
"""
from pathlib import Path

import numpy as np
import pandas as pd

rng = np.random.default_rng(42)
START, END = pd.Timestamp("2024-01-01"), pd.Timestamp("2025-12-31")
CUSTOMER_COUNT = 300

# (product, category, base price in ETB, max quantity per line)
PRODUCTS = [
    ("Teff Flour 5kg", "Grocery", 420, 2), ("Sugar 1kg", "Grocery", 95, 3), ("Cooking Oil 1L", "Grocery", 210, 2),
    ("Rice 2kg", "Grocery", 260, 2), ("Pasta 500g", "Grocery", 70, 4), ("Salt 1kg", "Grocery", 30, 2),
    ("Milk 1L", "Dairy and Eggs", 85, 4), ("Eggs Dozen", "Dairy and Eggs", 150, 2), ("Butter 250g", "Dairy and Eggs", 320, 2),
    ("Yogurt 500ml", "Dairy and Eggs", 90, 4), ("Bottled Water 1.5L", "Beverages", 30, 6), ("Orange Juice 1L", "Beverages", 150, 3),
    ("Soft Drink 500ml", "Beverages", 35, 6), ("Coffee Beans 500g", "Beverages", 380, 2), ("Tea Pack 100g", "Beverages", 120, 2),
    ("Bread Loaf", "Bakery", 45, 3), ("Injera Pack", "Bakery", 120, 3), ("Biscuits Pack", "Bakery", 40, 5),
    ("Laundry Soap", "Household", 150, 3), ("Dish Soap 1L", "Household", 130, 2), ("Toilet Paper 6-pack", "Household", 240, 2),
    ("Detergent 1kg", "Household", 280, 2), ("Toothpaste", "Personal Care", 110, 2), ("Shampoo 250ml", "Personal Care", 190, 2),
    ("Body Lotion", "Personal Care", 230, 2), ("Bath Soap", "Personal Care", 60, 4),
]
CATEGORIES = sorted({p[1] for p in PRODUCTS})
WEEKDAY_FACTOR = [0.8, 0.8, 0.85, 0.9, 1.0, 1.15, 1.0]  # Monday ... Sunday
MONTH_FACTOR = {1: 1.05, 9: 1.1, 12: 1.1}  # small seasonal effect; other months = 1.0

# Customer types: share of customers, average days between visits, average items per visit
TYPES = [("loyal", 0.20, 12, 3.0), ("regular", 0.35, 30, 2.2), ("occasional", 0.25, 75, 1.8), ("lapsed", 0.20, 20, 2.2)]


def make_visits():
    """Return a list of (date, customer_id, basket_size, category_weights)."""
    visits = []
    shares = [t[1] for t in TYPES]
    for number in range(1, CUSTOMER_COUNT + 1):
        kind = TYPES[rng.choice(len(TYPES), p=shares)]
        _, _, gap, basket = kind
        start = START + pd.Timedelta(days=int(rng.integers(0, 365))) if rng.random() < 0.3 else START
        stop = END
        if kind[0] == "lapsed":  # these customers stop buying at some point
            stop = START + pd.Timedelta(days=int(rng.integers(120, 540)))
        preferences = rng.dirichlet(np.ones(len(CATEGORIES)))
        current = start + pd.Timedelta(days=float(rng.exponential(gap)))
        while current <= min(stop, END):
            day = current.normalize()
            keep = WEEKDAY_FACTOR[day.dayofweek] * MONTH_FACTOR.get(day.month, 1.0) / 1.265
            if rng.random() < keep:
                visits.append((day, f"C{number:04d}", 1 + int(rng.poisson(basket - 1)), preferences))
            current += pd.Timedelta(days=max(1.0, float(rng.exponential(gap))))
    return visits


def build_dataset():
    visits = sorted(make_visits(), key=lambda v: (v[0], v[1]))
    rows = []
    for index, (day, customer, basket, preferences) in enumerate(visits, start=1):
        transaction_id = f"T{index:06d}"
        weights = np.array([preferences[CATEGORIES.index(p[1])] for p in PRODUCTS])
        weights = weights / weights.sum()
        chosen = rng.choice(len(PRODUCTS), size=min(basket, 6), replace=False, p=weights)
        years = (day - START).days / 365.25
        for product_index in chosen:
            name, category, base_price, max_quantity = PRODUCTS[product_index]
            quantity = int(rng.integers(1, max_quantity + 1))
            price = round(base_price * (1 + 0.08 * years), 2)  # prices rise 8% per year
            rows.append((transaction_id, customer, name, category, quantity, price, day.strftime("%Y-%m-%d"), round(quantity * price, 2)))
    columns = ["Transaction ID", "Customer ID", "Product Name", "Category", "Quantity", "Unit Price", "Transaction Date", "Total Amount"]
    return pd.DataFrame(rows, columns=columns)


if __name__ == "__main__":
    data = build_dataset()
    target = Path(__file__).resolve().parent.parent / "data" / "sample_data.csv"
    data.to_csv(target, index=False)
    print(f"Saved {len(data)} rows, {data['Transaction ID'].nunique()} transactions, {data['Customer ID'].nunique()} customers to {target}")
