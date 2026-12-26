"""Market Basket Analysis using the Apriori algorithm (pure Python/Pandas).

Discovers products frequently purchased together in the same transaction.
Computes Support, Confidence, and Lift honestly from actual transaction baskets.

Formulas:
    Support(A -> B)    = count(A & B) / total_baskets
    Confidence(A -> B) = count(A & B) / count(A)
    Lift(A -> B)       = Support(A & B) / (Support(A) * Support(B))
"""
from collections import Counter
from itertools import combinations


def analyze_market_basket(df, min_support=0.02, min_confidence=0.20, max_rules=25):
    """Run Apriori association rule mining on transaction-level product baskets."""
    if "transaction_id" not in df.columns or "product" not in df.columns:
        return {
            "status": "unavailable",
            "reason": (
                "Market Basket Analysis needs both a Transaction ID column and a Product column "
                "so MarketMind can see which items were bought together on the same receipt."
            ),
        }

    clean = df.dropna(subset=["transaction_id", "product"])
    if clean.empty:
        return {
            "status": "unavailable",
            "reason": "No transactions with both Transaction ID and Product were found.",
        }

    # Build deduplicated baskets (frozenset of products per transaction)
    baskets = (
        clean.groupby("transaction_id")["product"]
        .apply(lambda s: frozenset(s.astype(str).unique()))
        .tolist()
    )
    total_baskets = len(baskets)
    multi_item_baskets = sum(1 for b in baskets if len(b) >= 2)

    if total_baskets < 5 or multi_item_baskets == 0:
        return {
            "status": "insufficient",
            "total_baskets": total_baskets,
            "multi_item_baskets": multi_item_baskets,
            "reason": (
                f"Found {total_baskets} transactions ({multi_item_baskets} with 2+ items). "
                "Association rules need multiple transactions containing at least two different products."
            ),
        }

    min_count = max(2, int(round(min_support * total_baskets)))

    # Level 1 frequent itemsets
    item_counts = Counter()
    for basket in baskets:
        for item in basket:
            item_counts[item] += 1

    freq_items = {item for item, cnt in item_counts.items() if cnt >= min_count}
    if len(freq_items) < 2:
        return {
            "status": "insufficient",
            "total_baskets": total_baskets,
            "multi_item_baskets": multi_item_baskets,
            "reason": (
                "Not enough products appeared frequently enough at this minimum support level. "
                "Try lowering the minimum support slider."
            ),
        }

    # Level 2 frequent pairs (Apriori candidate pruning using L1)
    pair_counts = Counter()
    for basket in baskets:
        filtered = sorted(item for item in basket if item in freq_items)
        if len(filtered) >= 2:
            for pair in combinations(filtered, 2):
                pair_counts[pair] += 1

    rules = []
    for (a, b), both_cnt in pair_counts.items():
        if both_cnt < min_count:
            continue
        support = both_cnt / total_baskets
        sup_a = item_counts[a] / total_baskets
        sup_b = item_counts[b] / total_baskets

        for ant, cons, sup_ant, sup_cons in ((a, b, sup_a, sup_b), (b, a, sup_b, sup_a)):
            confidence = support / sup_ant if sup_ant > 0 else 0.0
            lift = (support / (sup_ant * sup_cons)) if (sup_ant > 0 and sup_cons > 0) else 0.0
            if confidence >= min_confidence:
                rules.append({
                    "antecedent": ant,
                    "consequent": cons,
                    "count": int(both_cnt),
                    "support": round(support, 4),
                    "support_pct": round(support * 100, 1),
                    "confidence": round(confidence, 4),
                    "confidence_pct": round(confidence * 100, 1),
                    "lift": round(lift, 2),
                })

    rules.sort(key=lambda r: (r["lift"], r["confidence"], r["support"]), reverse=True)
    return {
        "status": "ok",
        "total_baskets": total_baskets,
        "multi_item_baskets": multi_item_baskets,
        "frequent_item_count": len(freq_items),
        "min_support": min_support,
        "min_confidence": min_confidence,
        "rules": rules[:max_rules],
    }
