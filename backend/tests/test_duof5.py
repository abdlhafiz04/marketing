"""Pytest tests for MarketMind DuoFace 7 active services."""
import numpy as np
import pandas as pd

from app.services.anomaly_detection import detect_anomalies
from app.services.data_quality import analyze_data_quality
from app.services.dataset_comparison import compare_datasets
from app.services.whatif_simulator import run_simulation


def _sample_df(rows=180, seed=7):
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2025-01-01", periods=rows, freq="D")
    qty = rng.integers(1, 10, rows)
    price = rng.choice([50.0, 120.0, 260.0, 410.0], rows)
    cost = price * 0.72
    df = pd.DataFrame({
        "date": dates,
        "invoice_id": [f"INV-{i:05d}" for i in range(rows)],
        "product": rng.choice(["Milk 1L", "Bread", "Rice 5kg", "Coffee"], rows),
        "category": rng.choice(["Dairy", "Bakery", "Grains", "Beverages"], rows),
        "customer_id": rng.choice([f"C{i:03d}" for i in range(1, 31)], rows),
        "quantity": qty,
        "unit_price": price,
        "unit_cost": cost,
        "revenue": qty * price,
        "total_amount": qty * price,
        "profit": (price - cost) * qty,
    })
    df.loc[10, "revenue"] = df.loc[10, "revenue"] * 15
    return df


def test_data_quality_no_mutation():
    df = _sample_df()
    orig_len = len(df)
    report = analyze_data_quality(df)
    assert 0 <= report["score"] <= 100
    assert report["total_rows"] == orig_len
    assert len(df) == orig_len


def test_dataset_comparison_3_tuples():
    df_a = _sample_df(seed=1)
    df_b = _sample_df(seed=2)
    res = compare_datasets("Dataset_1.csv", df_a, "Dataset_2.csv", df_b)
    assert res["name_a"] == "Dataset_1.csv"
    assert res["name_b"] == "Dataset_2.csv"
    assert all(len(row) == 3 for row in res["comparison_rows"])


def test_anomalies_and_simulator():
    df = _sample_df()
    anom = detect_anomalies(df)
    assert anom["status"] == "ok"
    assert "do not" in anom["disclaimer"].lower()

    sim = run_simulation(df, price_pct=10, volume_pct=5, cost_pct=2, demand_pct=0, customer_pct=0)
    assert sim["hypothetical"] is True
    assert sim["simulated"]["revenue"] > sim["baseline"]["revenue"]
