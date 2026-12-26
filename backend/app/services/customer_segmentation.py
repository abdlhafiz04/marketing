"""Customer segmentation with K-Means on RFM values.

Steps:
1. Log-transform RFM values (reduces the effect of very large spenders).
2. Scale with StandardScaler so Recency, Frequency, and Monetary have equal weight.
3. Group customers with K-Means clustering.
4. Assign a broad segment category to each cluster using RFM ratios.
5. If multiple clusters share the same broad category, distinguish them using
   real differences in their RFM averages (or mark them transparently if similar).
6. Compute 2D PCA coordinates for visualization.

Used by: customer_routes.py and business_insights.py
"""
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.metrics import adjusted_rand_score, silhouette_score
from sklearn.preprocessing import StandardScaler

from app.utils.errors import DataError

MIN_CUSTOMERS = 10
DEFAULT_K = 4
MAX_K = 8
RANDOM_STATE = 42  # Fixed seed so results are repeatable
SIMILARITY_TOLERANCE = 0.05  # 5% difference across all RFM metrics = genuinely similar

# Rules shown in the technical details section.
SEGMENT_RULES = [
    "High-Value Customers: recency at or below average, frequency and spending at or above average.",
    "Loyal Customers: recency at or below average and frequency at or above average (spending below average).",
    "Recent Customers: recency at or below average but frequency below average.",
    "Inactive Customers: recency at least 1.5 times the average and frequency below average.",
    "At-Risk Customers: not recent (recency above average) but frequency or spending at or above average.",
    "Low-Frequency Customers: all other groups (not recent, low frequency, low spending).",
]

# Base category -> translation key prefix, plain-language meaning, and practical advice.
BASE_CATEGORY_META = {
    "High-Value Customers": {
        "key": "segment.high_value",
        "meaning": "They visit often, spend the most, and shopped recently. They bring a large share of your sales.",
        "advice": "Thank them with loyalty rewards, early access to popular items, or personal appreciation.",
    },
    "Loyal Customers": {
        "key": "segment.loyal",
        "meaning": "They come back often and visited recently, spending steady amounts each time.",
        "advice": "Keep them happy with bundle deals or small bonuses to encourage slightly bigger baskets.",
    },
    "Recent Customers": {
        "key": "segment.recent",
        "meaning": "They bought from you recently, but have not visited many times yet.",
        "advice": "Make a great impression and invite them back with a friendly welcome offer on their next visit.",
    },
    "At-Risk Customers": {
        "key": "segment.at_risk",
        "meaning": "They used to buy often or spend well, but they have not visited for a longer time than usual.",
        "advice": "Reach out with a special discount or reminder about popular items to win them back.",
    },
    "Inactive Customers": {
        "key": "segment.inactive",
        "meaning": "They have not bought in a long time and did not visit often.",
        "advice": "Try a strong 'We miss you' promotion, or focus most of your budget on active regulars.",
    },
    "Low-Frequency Customers": {
        "key": "segment.low_frequency",
        "meaning": "They buy only once in a while and spend small amounts.",
        "advice": "Show them everyday essentials near the checkout to turn occasional visits into habits.",
    },
}

# All valid segment names (base categories + data-backed sub-labels) and their meanings.
SEGMENT_INFO = {
    "High-Value Customers": BASE_CATEGORY_META["High-Value Customers"]["meaning"],
    "Top-Tier Best Customers": "The highest-spending group among your best, most active customers.",
    "Core Best Customers": "Strong, active customers who visit often and spend well above average.",
    "Most Frequent Best Customers": "Your most frequent shoppers among high-value, recent customers.",
    "Most Recent Best Customers": "High-value customers who visited most recently.",

    "Loyal Customers": BASE_CATEGORY_META["Loyal Customers"]["meaning"],
    "Higher-Spend Regular Customers": "Regular customers who spend more per customer than other loyal groups.",
    "Very Frequent Regular Customers": "Regular customers who visit the store especially often.",
    "Everyday Regular Customers": "Steady, repeat customers who visit regularly with moderate spending.",

    "Recent Customers": BASE_CATEGORY_META["Recent Customers"]["meaning"],
    "High-Spend New Customers": "Recent customers who spent a higher amount on their first visits.",
    "Brand-New Customers": "Customers who made a purchase very recently.",
    "Recent Occasional Customers": "Customers who bought recently with smaller basket sizes.",

    "At-Risk Customers": BASE_CATEGORY_META["At-Risk Customers"]["meaning"],
    "Valuable Customers Slipping Away": "High-spending or frequent past customers who have not visited recently.",
    "Recently Slipping Customers": "Previously active customers who started slowing down more recently.",
    "Longer-Absent At-Risk Customers": "Previously active customers who have been away for a longer time.",

    "Inactive Customers": BASE_CATEGORY_META["Inactive Customers"]["meaning"],
    "Recently Inactive Customers": "Customers who stopped buying more recently than long-term inactive groups.",
    "Moderately Inactive Customers": "Customers who have been away for a moderate period with low visit counts.",
    "Long-Term Inactive Customers": "Customers who have been inactive for the longest time.",
    "Former Higher-Spend Inactive Customers": "Inactive customers who spent more in the past than other inactive groups.",
    "Low-Spend Inactive Customers": "Inactive customers who spent very little and rarely visited.",

    "Low-Frequency Customers": BASE_CATEGORY_META["Low-Frequency Customers"]["meaning"],
    "Higher-Spend Occasional Customers": "Occasional shoppers who spend more per visit than other low-frequency groups.",
    "Small-Basket Occasional Customers": "Occasional shoppers who buy rarely and spend small amounts.",
    "Less-Delayed Occasional Customers": "Occasional shoppers who visited more recently than other low-frequency groups.",
}

# Mapping from resolved English name -> i18n translation key.
SEGMENT_TO_KEY = {
    "High-Value Customers": "segment.high_value",
    "Top-Tier Best Customers": "segment.high_value.top_spend",
    "Core Best Customers": "segment.high_value.core",
    "Most Frequent Best Customers": "segment.high_value.frequent",
    "Most Recent Best Customers": "segment.high_value.recent",

    "Loyal Customers": "segment.loyal",
    "Higher-Spend Regular Customers": "segment.loyal.high_spend",
    "Very Frequent Regular Customers": "segment.loyal.frequent",
    "Everyday Regular Customers": "segment.loyal.everyday",

    "Recent Customers": "segment.recent",
    "High-Spend New Customers": "segment.recent.high_spend",
    "Brand-New Customers": "segment.recent.very_recent",
    "Recent Occasional Customers": "segment.recent.occasional",

    "At-Risk Customers": "segment.at_risk",
    "Valuable Customers Slipping Away": "segment.at_risk.high_value",
    "Recently Slipping Customers": "segment.at_risk.recent",
    "Longer-Absent At-Risk Customers": "segment.at_risk.long",

    "Inactive Customers": "segment.inactive",
    "Recently Inactive Customers": "segment.inactive.recent",
    "Moderately Inactive Customers": "segment.inactive.moderate",
    "Long-Term Inactive Customers": "segment.inactive.long_term",
    "Former Higher-Spend Inactive Customers": "segment.inactive.high_spend",
    "Low-Spend Inactive Customers": "segment.inactive.low_spend",

    "Low-Frequency Customers": "segment.low_frequency",
    "Higher-Spend Occasional Customers": "segment.low_frequency.high_spend",
    "Small-Basket Occasional Customers": "segment.low_frequency.low_spend",
    "Less-Delayed Occasional Customers": "segment.low_frequency.recent",
}


def prepare_features(rfm):
    """Log-transform RFM values and scale them with StandardScaler."""
    features = np.log1p(rfm[["recency", "frequency", "monetary"]].astype(float))
    return StandardScaler().fit_transform(features)


def _check_customer_count(rfm):
    if len(rfm) < MIN_CUSTOMERS:
        raise DataError(
            f"Only {len(rfm)} customers were found. We need at least {MIN_CUSTOMERS} customers to make reliable groups."
        )


def elbow_table(rfm, k_max=MAX_K):
    """Calculate inertia (Elbow Method) and silhouette score for k = 2 ... k_max."""
    _check_customer_count(rfm)
    features = prepare_features(rfm)
    rows = []
    upper_k = min(k_max, len(rfm) - 1)
    for k in range(2, upper_k + 1):
        model = KMeans(n_clusters=k, n_init=10, random_state=RANDOM_STATE).fit(features)
        score = silhouette_score(
            features, model.labels_, sample_size=min(len(rfm), 2000), random_state=RANDOM_STATE
        )
        rows.append({"k": k, "inertia": float(model.inertia_), "silhouette": float(score)})
    return pd.DataFrame(rows)


def assign_segment(recency_ratio, frequency_ratio, monetary_ratio):
    """Assign a broad segment category using cluster-to-overall RFM ratios."""
    if recency_ratio <= 1 and frequency_ratio >= 1 and monetary_ratio >= 1:
        return "High-Value Customers"
    if recency_ratio <= 1 and frequency_ratio >= 1:
        return "Loyal Customers"
    if recency_ratio <= 1:
        return "Recent Customers"
    if recency_ratio >= 1.5 and frequency_ratio < 1:
        return "Inactive Customers"
    if frequency_ratio >= 1 or monetary_ratio >= 1:
        return "At-Risk Customers"
    return "Low-Frequency Customers"


def _relative_spread(values):
    """Measure how much a metric varies across a group of clusters."""
    mean_value = float(values.mean())
    if mean_value <= 0:
        return 0.0
    return float((values.max() - values.min()) / mean_value)


def _are_clusters_similar(group_df):
    """Return True if all clusters in group_df are within 5% on R, F, and M."""
    r_spread = _relative_spread(group_df["avg_recency"])
    f_spread = _relative_spread(group_df["avg_frequency"])
    m_spread = _relative_spread(group_df["avg_monetary"])
    return (
        r_spread < SIMILARITY_TOLERANCE
        and f_spread < SIMILARITY_TOLERANCE
        and m_spread < SIMILARITY_TOLERANCE
    )


def _pick_sublabels(base_segment, group_df):
    """Choose meaningful, data-backed labels for clusters sharing a broad category.

    Returns a dict mapping DataFrame index -> resolved segment name.
    """
    r_spread = _relative_spread(group_df["avg_recency"])
    f_spread = _relative_spread(group_df["avg_frequency"])
    m_spread = _relative_spread(group_df["avg_monetary"])

    # Sort direction and label palettes depend on which RFM metric separates them most.
    if base_segment == "Inactive Customers":
        if r_spread >= m_spread and r_spread >= 0.10:
            ordered = group_df.sort_values("avg_recency", ascending=True)
            names = ["Recently Inactive Customers", "Moderately Inactive Customers", "Long-Term Inactive Customers"]
        else:
            ordered = group_df.sort_values("avg_monetary", ascending=False)
            names = ["Former Higher-Spend Inactive Customers", "Inactive Customers", "Low-Spend Inactive Customers"]

    elif base_segment == "At-Risk Customers":
        if m_spread >= r_spread and m_spread >= 0.20:
            ordered = group_df.sort_values("avg_monetary", ascending=False)
            names = ["Valuable Customers Slipping Away", "Recently Slipping Customers", "Longer-Absent At-Risk Customers"]
        else:
            ordered = group_df.sort_values("avg_recency", ascending=True)
            names = ["Recently Slipping Customers", "At-Risk Customers", "Longer-Absent At-Risk Customers"]

    elif base_segment == "High-Value Customers":
        if m_spread >= f_spread and m_spread >= r_spread:
            ordered = group_df.sort_values("avg_monetary", ascending=False)
            names = ["Top-Tier Best Customers", "Core Best Customers", "Most Frequent Best Customers"]
        elif f_spread >= r_spread:
            ordered = group_df.sort_values("avg_frequency", ascending=False)
            names = ["Most Frequent Best Customers", "Core Best Customers", "Top-Tier Best Customers"]
        else:
            ordered = group_df.sort_values("avg_recency", ascending=True)
            names = ["Most Recent Best Customers", "Core Best Customers", "Top-Tier Best Customers"]

    elif base_segment == "Loyal Customers":
        if m_spread >= f_spread:
            ordered = group_df.sort_values("avg_monetary", ascending=False)
            names = ["Higher-Spend Regular Customers", "Everyday Regular Customers", "Very Frequent Regular Customers"]
        else:
            ordered = group_df.sort_values("avg_frequency", ascending=False)
            names = ["Very Frequent Regular Customers", "Everyday Regular Customers", "Higher-Spend Regular Customers"]

    elif base_segment == "Recent Customers":
        if m_spread >= r_spread:
            ordered = group_df.sort_values("avg_monetary", ascending=False)
            names = ["High-Spend New Customers", "Recent Occasional Customers", "Brand-New Customers"]
        else:
            ordered = group_df.sort_values("avg_recency", ascending=True)
            names = ["Brand-New Customers", "Recent Occasional Customers", "High-Spend New Customers"]

    else:  # Low-Frequency Customers
        if m_spread >= r_spread:
            ordered = group_df.sort_values("avg_monetary", ascending=False)
            names = ["Higher-Spend Occasional Customers", "Low-Frequency Customers", "Small-Basket Occasional Customers"]
        else:
            ordered = group_df.sort_values("avg_recency", ascending=True)
            names = ["Less-Delayed Occasional Customers", "Low-Frequency Customers", "Small-Basket Occasional Customers"]

    # Map ordered rows to distinct names: for 2 clusters use first and last; for 3 use all 3.
    idx_list = list(ordered.index)
    if len(idx_list) == 2:
        chosen = [names[0], names[-1]]
    elif len(idx_list) == 3:
        chosen = names[:3]
    else:
        # More than 3 clusters in one category: pick evenly across the available names
        # and mark any remaining overflow transparently if needed.
        chosen = [names[min(i, len(names) - 1)] for i in range(len(idx_list))]

    return dict(zip(idx_list, chosen))


def resolve_duplicate_segments(summary):
    """Ensure clusters with the same broad category are distinguished by real RFM differences.

    If two clusters in the same category have nearly identical RFM averages (within 5%),
    we keep the honest category name and set `similar_profile = True` instead of inventing
    fake differences.
    """
    resolved_names = summary["base_segment"].tolist()
    similar_flags = [False] * len(summary)

    for base_segment, group_df in summary.groupby("base_segment", sort=False):
        if len(group_df) <= 1:
            continue

        if _are_clusters_similar(group_df):
            for idx in group_df.index:
                similar_flags[idx] = True
            continue

        sublabel_map = _pick_sublabels(base_segment, group_df)
        for idx, new_name in sublabel_map.items():
            resolved_names[idx] = new_name

    summary["segment"] = resolved_names
    summary["similar_profile"] = similar_flags
    summary["segment_key"] = summary["segment"].map(SEGMENT_TO_KEY)
    summary["meaning"] = summary["segment"].map(SEGMENT_INFO)
    summary["meaning_key"] = summary["base_segment"].map(lambda s: BASE_CATEGORY_META[s]["key"] + ".meaning")
    summary["advice"] = summary["base_segment"].map(lambda s: BASE_CATEGORY_META[s]["advice"])
    summary["advice_key"] = summary["base_segment"].map(lambda s: BASE_CATEGORY_META[s]["key"] + ".advice")
    return summary




def _silhouette_band(score):
    """Plain-language interpretation of a Silhouette Score (-1 to +1)."""
    if score >= 0.50:
        return "Strong separation"
    if score >= 0.25:
        return "Moderate separation"
    if score >= 0.10:
        return "Weak separation"
    return "Overlapping groups"


def _compute_cluster_stability(features, k, seeds=(7, 21, 42, 84, 123)):
    """Measure clustering stability as mean pairwise Adjusted Rand Index across random seeds."""
    label_sets = [
        KMeans(n_clusters=k, n_init=10, random_state=s).fit_predict(features)
        for s in seeds
    ]
    scores = []
    for i in range(len(label_sets)):
        for j in range(i + 1, len(label_sets)):
            scores.append(float(adjusted_rand_score(label_sets[i], label_sets[j])))
    return float(np.mean(scores)) if scores else 1.0


def run_segmentation(rfm, k=DEFAULT_K):
    """Run K-Means and return customers, cluster summary, and quality metrics."""
    _check_customer_count(rfm)
    max_allowed_k = min(MAX_K, len(rfm) - 1)
    if not 2 <= k <= max_allowed_k:
        raise DataError(f"The number of clusters must be between 2 and {max_allowed_k}.")

    customers = rfm.copy()
    features = prepare_features(customers)
    model = KMeans(n_clusters=k, n_init=10, random_state=RANDOM_STATE).fit(features)
    customers["cluster"] = model.labels_

    # Number clusters 1..k from highest to lowest average spending so Cluster 1 is top-spending.
    order = customers.groupby("cluster")["monetary"].mean().sort_values(ascending=False).index
    cluster_map = {old_id: new_id for new_id, old_id in enumerate(order, start=1)}
    customers["cluster"] = customers["cluster"].map(cluster_map)

    overall = customers[["recency", "frequency", "monetary"]].mean()
    summary = (
        customers.groupby("cluster")
        .agg(
            customers=("customer_id", "count"),
            avg_recency=("recency", "mean"),
            avg_frequency=("frequency", "mean"),
            avg_monetary=("monetary", "mean"),
            revenue=("monetary", "sum"),
        )
        .reset_index()
    )
    summary["customer_share"] = summary["customers"] / summary["customers"].sum() * 100
    total_revenue = summary["revenue"].sum()
    summary["revenue_share"] = summary["revenue"] / total_revenue * 100 if total_revenue else 0.0

    base_segments = []
    reasons = []
    for _, row in summary.iterrows():
        recency_ratio = row["avg_recency"] / overall["recency"] if overall["recency"] else 1.0
        frequency_ratio = row["avg_frequency"] / overall["frequency"] if overall["frequency"] else 1.0
        monetary_ratio = row["avg_monetary"] / overall["monetary"] if overall["monetary"] else 1.0

        base_segments.append(assign_segment(recency_ratio, frequency_ratio, monetary_ratio))
        reasons.append(
            f"Recency {row['avg_recency']:.0f} days (all customers: {overall['recency']:.0f}); "
            f"frequency {row['avg_frequency']:.1f} (all: {overall['frequency']:.1f}); "
            f"spending {row['avg_monetary']:,.0f} (all: {overall['monetary']:,.0f})."
        )

    summary["base_segment"] = base_segments
    summary["reason"] = reasons
    summary = resolve_duplicate_segments(summary)

    # Keep customer rows 100% consistent with the resolved summary table.
    segment_by_cluster = dict(zip(summary["cluster"], summary["segment"]))
    key_by_cluster = dict(zip(summary["cluster"], summary["segment_key"]))
    label_by_cluster = {
        row["cluster"]: f"Cluster {row['cluster']}: {row['segment']}"
        for _, row in summary.iterrows()
    }
    customers["segment"] = customers["cluster"].map(segment_by_cluster)
    customers["segment_key"] = customers["cluster"].map(key_by_cluster)
    customers["cluster_label"] = customers["cluster"].map(label_by_cluster)

    # Reduce to 2 dimensions with PCA for the scatter plot.
    pca = PCA(n_components=2, random_state=RANDOM_STATE)
    points = pca.fit_transform(features)
    customers["pc1"] = points[:, 0]
    customers["pc2"] = points[:, 1]

    sil_score = float(
        silhouette_score(
            features,
            customers["cluster"],
            sample_size=min(len(customers), 2000),
            random_state=RANDOM_STATE,
        )
    )

    return {
        "k": k,
        "customers": customers,
        "summary": summary,
        "silhouette": sil_score,
        "silhouette_band": _silhouette_band(sil_score),
        "stability_ari": _compute_cluster_stability(features, k),
        "metric_note": "Customer grouping is unsupervised clustering. Classification metrics (Accuracy, Precision, Recall, F1) do not apply here.",
        "explained_variance": float(pca.explained_variance_ratio_.sum() * 100),
        "overall": {key: float(value) for key, value in overall.items()},
    }
