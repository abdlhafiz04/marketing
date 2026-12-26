"""Generate clearly labelled SYNTHETIC Ethiopian supermarket practice datasets.

Outputs:
- data/sample_ethiopia_supermarket.csv (GC + EC dates, ETB prices, unit costs, refunds, 1,800 rows)
- data/sample_ethiopia_ec_dates.csv (EC-only date strings including Meskerem 1 & Pagume 5/6 leap year)

NEVER claim these files are real store records. They exist strictly for demos, training, and QA.
"""
from __future__ import annotations

import csv
import random
import sys
from datetime import date, timedelta
from pathlib import Path

import importlib.util
ROOT = Path(__file__).resolve().parent.parent
_ec_spec = importlib.util.spec_from_file_location("ethiopian_calendar", ROOT / "app" / "utils" / "ethiopian_calendar.py")
_ec_mod = importlib.util.module_from_spec(_ec_spec)
_ec_spec.loader.exec_module(_ec_mod)
ethiopian_to_gregorian = _ec_mod.ethiopian_to_gregorian
format_ec_date = _ec_mod.format_ec_date
gregorian_to_ethiopian = _ec_mod.gregorian_to_ethiopian

PRODUCTS = [
    # (product, category, unit_price_etb, unit_cost_etb)
    ("Magna Teff Flour 5kg", "Grains & Flour", 780.0, 640.0),
    ("White Teff Grain 5kg", "Grains & Flour", 720.0, 595.0),
    ("Wheat Flour 5kg", "Grains & Flour", 460.0, 385.0),
    ("Mitin Shiro Powder 1kg", "Spices & Legumes", 240.0, 175.0),
    ("Berbere Spice Mix 500g", "Spices & Legumes", 320.0, 230.0),
    ("Red Lentils (Misir) 1kg", "Spices & Legumes", 210.0, 165.0),
    ("Cooking Oil 5L", "Oils & Fats", 1150.0, 960.0),
    ("Sugar 2kg", "Pantry Staples", 240.0, 195.0),
    ("Macaroni Pasta 500g", "Pantry Staples", 95.0, 72.0),
    ("Spaghetti 500g", "Pantry Staples", 90.0, 68.0),
    ("Yirgacheffe Coffee 500g", "Beverages", 490.0, 360.0),
    ("Addis Tea 100g", "Beverages", 85.0, 60.0),
    ("Bottled Water 1.5L (6-pack)", "Beverages", 165.0, 120.0),
    ("Shola Fresh Milk 1L", "Dairy & Eggs", 110.0, 86.0),
    ("Fresh Eggs (12-pack)", "Dairy & Eggs", 220.0, 175.0),
    ("Table Butter 250g", "Dairy & Eggs", 290.0, 230.0),
    ("Fresh Injera Pack (10 pcs)", "Bakery", 200.0, 150.0),
    ("Sliced Bread Loaf", "Bakery", 65.0, 48.0),
    ("Laundry Detergent 1kg", "Household", 260.0, 195.0),
    ("Bath Soap (3-pack)", "Household", 150.0, 110.0),
    ("Dishwashing Liquid 500ml", "Household", 145.0, 105.0),
    ("Natural Honey 500g", "Pantry Staples", 580.0, 440.0),
]

FIELDNAMES = [
    "transaction_id", "customer_id", "date", "date_ec", "product", "category",
    "quantity", "unit_price", "unit_cost", "total_amount", "currency", "data_origin",
]


def generate_main_dataset(out_path: Path, n_rows: int = 1800, seed: int = 2026) -> None:
    rng = random.Random(seed)
    start_date = date(2025, 1, 1)
    end_date = date(2026, 12, 15)
    span_days = (end_date - start_date).days
    customers = [f"ETH-CUST-{i:04d}" for i in range(1, 161)]

    rows = []
    tx_counter = 10001
    for i in range(n_rows):
        d = start_date + timedelta(days=rng.randint(0, span_days))
        ey, em, ed = gregorian_to_ethiopian(d.year, d.month, d.day)
        ec_str = f"{ey:04d}-{em:02d}-{ed:02d}"
        prod, cat, base_price, base_cost = rng.choice(PRODUCTS)
        # Small realistic price variation (+/- 8%)
        factor = rng.uniform(0.92, 1.08)
        price = round(base_price * factor, 2)
        cost = round(base_cost * factor, 2)
        qty = rng.choices([1, 2, 3, 4, 5], weights=[50, 26, 12, 7, 5])[0]

        # Include ~2.5% realistic refund/return rows
        if i % 40 == 17:
            qty = -1
        total = round(qty * price, 2)
        tx_id = f"TX-ET-{tx_counter}"
        if rng.random() > 0.35:
            tx_counter += 1

        rows.append({
            "transaction_id": tx_id,
            "customer_id": rng.choice(customers),
            "date": d.isoformat(),
            "date_ec": ec_str,
            "product": prod,
            "category": cat,
            "quantity": qty,
            "unit_price": price,
            "unit_cost": cost,
            "total_amount": total,
            "currency": "ETB",
            "data_origin": "SYNTHETIC_PRACTICE_DATA",
        })

    rows.sort(key=lambda r: (r["date"], r["transaction_id"]))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)


def generate_ec_boundary_dataset(out_path: Path, seed: int = 2025) -> None:
    """Small dataset using Ethiopian Calendar date strings including Pagume 5/6 & Meskerem 1."""
    rng = random.Random(seed)
    ec_dates = [
        (2015, 13, 5),   # Pagume 5, 2015 EC (normal year)
        (2015, 13, 6),   # Pagume 6, 2015 EC (leap year! 2015 % 4 == 3)
        (2016, 1, 1),    # Meskerem 1, 2016 EC (New Year after EC leap year -> Sep 12, 2023 GC)
        (2017, 1, 1),    # Meskerem 1, 2017 EC -> Sep 11, 2024 GC
        (2017, 13, 5),   # Pagume 5, 2017 EC
        (2018, 1, 1),    # Meskerem 1, 2018 EC -> Sep 11, 2025 GC
        (2019, 1, 1),    # Meskerem 1, 2019 EC -> Sep 11, 2026 GC
    ]
    rows = []
    for i in range(120):
        ey, em, ed = ec_dates[i % len(ec_dates)] if i < 28 else (2018, rng.randint(1, 12), rng.randint(1, 28))
        prod, cat, price, cost = rng.choice(PRODUCTS)
        qty = rng.randint(1, 3)
        gc_d = ethiopian_to_gregorian(ey, em, ed)
        rows.append({
            "transaction_id": f"TX-EC-{2000 + i}",
            "customer_id": f"EC-CUST-{(i % 25) + 1:03d}",
            "date": f"{ey:04d}-{em:02d}-{ed:02d} E.C.",
            "date_ec": format_ec_date(gc_d, include_name=True),
            "product": prod,
            "category": cat,
            "quantity": qty,
            "unit_price": price,
            "unit_cost": cost,
            "total_amount": round(qty * price, 2),
            "currency": "ETB",
            "data_origin": "SYNTHETIC_PRACTICE_DATA",
        })
    with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    data_dir = ROOT / "data"
    generate_main_dataset(data_dir / "sample_ethiopia_supermarket.csv")
    generate_ec_boundary_dataset(data_dir / "sample_ethiopia_ec_dates.csv")
    print("Generated synthetic Ethiopian practice datasets in", data_dir)
