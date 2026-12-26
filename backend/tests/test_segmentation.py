"""Tests for RFM analysis and K-Means customer segmentation."""
import pandas as pd
import pytest

from app.services.customer_segmentation import (
    SEGMENT_INFO,
    SEGMENT_TO_KEY,
    assign_segment,
    elbow_table,
    resolve_duplicate_segments,
    run_segmentation,
)
from app.services.rfm_analyzer import compute_rfm
from app.utils.errors import DataError
from helpers import cleaned


def test_rfm_values_match_hand_calculation():
    rfm = compute_rfm(cleaned()).set_index("customer_id")
    # The snapshot day is 2024-02-21 (the last date + 1 day)
    assert rfm.loc["C1", "recency"] == 11 and rfm.loc["C1", "frequency"] == 2 and rfm.loc["C1", "monetary"] == 40
    assert rfm.loc["C2", "recency"] == 37 and rfm.loc["C2", "frequency"] == 1
    assert rfm.loc["C3", "recency"] == 1


def test_rfm_without_customer_column_gives_clear_error(sample_df):
    with pytest.raises(DataError, match="Customer ID"):
        compute_rfm(sample_df.drop(columns=["customer_id"]))


def test_kmeans_returns_requested_number_of_clusters(sample_df):
    rfm = compute_rfm(sample_df)
    result = run_segmentation(rfm, k=4)
    summary = result["summary"]
    assert len(summary) == 4 and sorted(summary["cluster"]) == [1, 2, 3, 4]
    assert summary["customers"].sum() == len(rfm)
    assert abs(summary["revenue_share"].sum() - 100) < 1e-6
    assert set(summary["segment"]) <= set(SEGMENT_INFO)
    assert -1 <= result["silhouette"] <= 1


def test_cluster_one_has_the_highest_average_spending(sample_df):
    summary = run_segmentation(compute_rfm(sample_df), k=3)["summary"].set_index("cluster")
    assert summary["avg_monetary"].idxmax() == 1


def test_segmentation_is_repeatable(sample_df):
    rfm = compute_rfm(sample_df)
    first = run_segmentation(rfm, 3)["customers"]["cluster"].tolist()
    second = run_segmentation(rfm, 3)["customers"]["cluster"].tolist()
    assert first == second


def test_too_few_customers_gives_clear_error():
    with pytest.raises(DataError, match="at least"):
        run_segmentation(compute_rfm(cleaned()), k=2)


def test_invalid_cluster_count_is_rejected(sample_df):
    with pytest.raises(DataError, match="between 2 and"):
        run_segmentation(compute_rfm(sample_df), k=50)


def test_elbow_table_has_one_row_per_k(sample_df):
    table = elbow_table(compute_rfm(sample_df))
    assert list(table["k"]) == list(range(2, 9))
    assert table["inertia"].is_monotonic_decreasing


def test_segment_naming_rules():
    assert assign_segment(0.5, 1.5, 1.5) == "High-Value Customers"
    assert assign_segment(0.8, 1.2, 0.5) == "Loyal Customers"
    assert assign_segment(0.4, 0.3, 0.3) == "Recent Customers"
    assert assign_segment(2.0, 0.3, 0.3) == "Inactive Customers"
    assert assign_segment(1.2, 1.5, 0.8) == "At-Risk Customers"
    assert assign_segment(1.2, 0.5, 0.5) == "Low-Frequency Customers"


def test_duplicate_segments_are_distinguished_by_real_rfm_differences():
    summary = pd.DataFrame([
        {
            "cluster": 1, "customers": 50, "avg_recency": 5.0, "avg_frequency": 8.0,
            "avg_monetary": 500.0, "revenue": 25000.0, "base_segment": "High-Value Customers",
        },
        {
            "cluster": 2, "customers": 40, "avg_recency": 45.0, "avg_frequency": 1.5,
            "avg_monetary": 80.0, "revenue": 3200.0, "base_segment": "Inactive Customers",
        },
        {
            "cluster": 3, "customers": 30, "avg_recency": 180.0, "avg_frequency": 1.1,
            "avg_monetary": 40.0, "revenue": 1200.0, "base_segment": "Inactive Customers",
        },
    ])
    resolved = resolve_duplicate_segments(summary)
    assert resolved["segment"].nunique() == 3
    assert set(resolved["segment"]) == {
        "High-Value Customers",
        "Recently Inactive Customers",
        "Long-Term Inactive Customers",
    }
    assert resolved["similar_profile"].tolist() == [False, False, False]
    assert all(seg in SEGMENT_TO_KEY for seg in resolved["segment"])


def test_indistinguishable_clusters_are_handled_transparently():
    summary = pd.DataFrame([
        {
            "cluster": 1, "customers": 50, "avg_recency": 100.0, "avg_frequency": 1.20,
            "avg_monetary": 50.0, "revenue": 2500.0, "base_segment": "Inactive Customers",
        },
        {
            "cluster": 2, "customers": 45, "avg_recency": 102.0, "avg_frequency": 1.22,
            "avg_monetary": 51.0, "revenue": 2295.0, "base_segment": "Inactive Customers",
        },
    ])
    resolved = resolve_duplicate_segments(summary)
    assert resolved["similar_profile"].tolist() == [True, True]


def test_no_duplicate_labels_and_consistent_mapping_on_sample_data(sample_df):
    rfm = compute_rfm(sample_df)
    for k in (2, 3, 4, 5, 6):
        result = run_segmentation(rfm, k=k)
        summary = result["summary"]
        customers = result["customers"]

        # Distinct clusters must not get confusingly identical names unless marked similar_profile
        non_similar = summary[~summary["similar_profile"]]
        assert non_similar["segment"].nunique() == len(non_similar)

        # Customer assignments must match summary 1-to-1
        expected_map = dict(zip(summary["cluster"], summary["segment"]))
        assert customers["segment"].tolist() == customers["cluster"].map(expected_map).tolist()
