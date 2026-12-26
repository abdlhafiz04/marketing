"""Data Quality Checker engine.

Inspects uploaded or processed datasets without silently modifying the original file.
Evaluates:
- Missing values (count & percentage per column)
- Duplicate records
- Invalid dates
- Invalid numerical values / unexpected data types
- Negative quantities & invalid (zero/negative) prices
- Inconsistent categories (whitespace / case variants)
- Invalid transaction totals (when quantity, unit_price, and revenue/total exist)
- Potential numeric outliers (IQR method)
"""
import numpy as np
import pandas as pd


def _col_by_role(df, mapping, role):
    if mapping and mapping.get(role) and mapping[role] in df.columns:
        return mapping[role]
    if role in df.columns:
        return role
    return None


def analyze_data_quality(df, mapping=None):
    """Run a comprehensive data quality inspection and return a structured report dict."""
    if df is None or len(df) == 0:
        return {
            "score": 0.0,
            "grade": "F",
            "total_rows": 0,
            "valid_rows": 0,
            "warning_rows": 0,
            "critical_rows": 0,
            "duplicate_count": 0,
            "duplicate_pct": 0.0,
            "missing_by_column": [],
            "issues": [{"type": "empty", "severity": "critical", "count": 0, "pct": 100.0, "detail": "Dataset contains no rows."}],
            "recommendations": ["Upload a non-empty CSV or Excel file containing transaction records."],
        }

    total_rows = int(len(df))
    missing_by_col = []
    total_cells = max(1, total_rows * max(1, len(df.columns)))
    total_missing_cells = 0

    for col in df.columns:
        miss = int(df[col].isna().sum())
        if df[col].dtype == object:
            blank = int((df[col].astype(str).str.strip() == "").sum()) - miss
            miss += max(0, blank)
        total_missing_cells += miss
        if miss > 0:
            missing_by_col.append({
                "column": str(col),
                "missing_count": miss,
                "missing_pct": round(miss / total_rows * 100.0, 2),
                "dtype": str(df[col].dtype),
            })
    missing_by_col.sort(key=lambda x: x["missing_pct"], reverse=True)

    issues = []
    critical_mask = np.zeros(total_rows, dtype=bool)
    warning_mask = np.zeros(total_rows, dtype=bool)

    # 1. Duplicate records
    dup_mask = df.duplicated(keep="first").to_numpy()
    dup_count = int(dup_mask.sum())
    dup_pct = round(dup_count / total_rows * 100.0, 2)
    if dup_count > 0:
        warning_mask |= dup_mask
        issues.append({
            "type": "duplicates",
            "severity": "warning",
            "count": dup_count,
            "pct": dup_pct,
            "detail": f"{dup_count:,} exact duplicate row(s) detected ({dup_pct}%).",
        })

    # 2. Missing values overall
    miss_pct_overall = round(total_missing_cells / total_cells * 100.0, 2)
    if missing_by_col:
        row_miss = df.isna().any(axis=1).to_numpy()
        warning_mask |= row_miss
        issues.append({
            "type": "missing_values",
            "severity": "warning" if miss_pct_overall < 10 else "critical",
            "count": int(row_miss.sum()),
            "pct": round(float(row_miss.sum()) / total_rows * 100.0, 2),
            "detail": f"{total_missing_cells:,} missing/blank cell(s) across {len(missing_by_col)} column(s) ({miss_pct_overall}% of all cells).",
        })

    # 3. Invalid dates
    date_col = _col_by_role(df, mapping, "date")
    if date_col:
        parsed_dates = pd.to_datetime(df[date_col], errors="coerce")
        inv_dates = df[date_col].notna() & parsed_dates.isna()
        cnt = int(inv_dates.sum())
        if cnt > 0:
            critical_mask |= inv_dates.to_numpy()
            issues.append({
                "type": "invalid_dates",
                "severity": "critical",
                "count": cnt,
                "pct": round(cnt / total_rows * 100.0, 2),
                "detail": f"{cnt:,} row(s) in '{date_col}' could not be parsed as valid dates.",
            })

    # 4. Quantity checks
    qty_col = _col_by_role(df, mapping, "quantity")
    if qty_col:
        qty_num = pd.to_numeric(df[qty_col], errors="coerce")
        bad_num = df[qty_col].notna() & qty_num.isna()
        if int(bad_num.sum()) > 0:
            cnt = int(bad_num.sum())
            critical_mask |= bad_num.to_numpy()
            issues.append({
                "type": "invalid_quantity_type",
                "severity": "critical",
                "count": cnt,
                "pct": round(cnt / total_rows * 100.0, 2),
                "detail": f"{cnt:,} non-numeric value(s) in quantity column '{qty_col}'.",
            })
        neg_qty = qty_num < 0
        if int(neg_qty.sum()) > 0:
            cnt = int(neg_qty.sum())
            warning_mask |= neg_qty.to_numpy()
            issues.append({
                "type": "negative_quantity",
                "severity": "warning",
                "count": cnt,
                "pct": round(cnt / total_rows * 100.0, 2),
                "detail": f"{cnt:,} row(s) have negative quantity (may indicate refunds/returns).",
            })

    # 5. Price checks
    price_col = _col_by_role(df, mapping, "unit_price")
    if price_col:
        price_num = pd.to_numeric(df[price_col], errors="coerce")
        bad_p = df[price_col].notna() & price_num.isna()
        if int(bad_p.sum()) > 0:
            cnt = int(bad_p.sum())
            critical_mask |= bad_p.to_numpy()
            issues.append({
                "type": "invalid_price_type",
                "severity": "critical",
                "count": cnt,
                "pct": round(cnt / total_rows * 100.0, 2),
                "detail": f"{cnt:,} non-numeric value(s) in price column '{price_col}'.",
            })
        invalid_p = price_num <= 0
        if int(invalid_p.sum()) > 0:
            cnt = int(invalid_p.sum())
            critical_mask |= invalid_p.to_numpy()
            issues.append({
                "type": "invalid_price_value",
                "severity": "critical",
                "count": cnt,
                "pct": round(cnt / total_rows * 100.0, 2),
                "detail": f"{cnt:,} row(s) have zero or negative unit price.",
            })

    # 6. Revenue / transaction total consistency
    rev_col = _col_by_role(df, mapping, "revenue")
    if rev_col and qty_col and price_col:
        rev_num = pd.to_numeric(df[rev_col], errors="coerce")
        qty_num = pd.to_numeric(df[qty_col], errors="coerce")
        price_num = pd.to_numeric(df[price_col], errors="coerce")
        expected = qty_num * price_num
        valid_both = rev_num.notna() & expected.notna() & (expected.abs() > 0.01)
        mismatch = valid_both & ((rev_num - expected).abs() > np.maximum(0.05, expected.abs() * 0.05))
        cnt = int(mismatch.sum())
        if cnt > 0:
            warning_mask |= mismatch.to_numpy()
            issues.append({
                "type": "total_mismatch",
                "severity": "warning",
                "count": cnt,
                "pct": round(cnt / total_rows * 100.0, 2),
                "detail": f"{cnt:,} row(s) have a >5% difference between '{rev_col}' and quantity x unit price (discounts or tax may explain this).",
            })

    # 7. Category casing / whitespace consistency
    cat_col = _col_by_role(df, mapping, "category")
    if cat_col:
        non_null = df[cat_col].dropna().astype(str)
        raw_unique = set(non_null.unique())
        norm_groups = {}
        for val in raw_unique:
            key = val.strip().lower()
            norm_groups.setdefault(key, set()).add(val)
        inconsistent = [v for v in norm_groups.values() if len(v) > 1]
        if inconsistent:
            issues.append({
                "type": "inconsistent_categories",
                "severity": "warning",
                "count": len(inconsistent),
                "pct": round(len(inconsistent) / max(1, len(norm_groups)) * 100.0, 2),
                "detail": f"{len(inconsistent)} category name(s) have inconsistent capitalization or extra spaces.",
            })

    # 8. Numeric outliers (IQR method on revenue or unit_price)
    outlier_col = rev_col or price_col
    if outlier_col:
        vals = pd.to_numeric(df[outlier_col], errors="coerce")
        valid_vals = vals.dropna()
        if len(valid_vals) >= 20:
            q1, q3 = valid_vals.quantile(0.25), valid_vals.quantile(0.75)
            iqr = q3 - q1
            if iqr > 0:
                lower, upper = q1 - 3.0 * iqr, q3 + 3.0 * iqr
                out_mask = ((vals < lower) | (vals > upper)).fillna(False)
                cnt = int(out_mask.sum())
                if cnt > 0:
                    warning_mask |= out_mask.to_numpy()
                    issues.append({
                        "type": "outliers",
                        "severity": "info",
                        "count": cnt,
                        "pct": round(cnt / total_rows * 100.0, 2),
                        "detail": f"{cnt:,} extreme statistical outlier(s) in '{outlier_col}' (outside 3x IQR; verify bulk orders or entry typos).",
                    })

    critical_rows = int(critical_mask.sum())
    warning_rows = int((warning_mask & ~critical_mask).sum())
    valid_rows = max(0, total_rows - critical_rows - warning_rows)

    # Transparent 0–100 Data Quality Score
    penalty = (
        (critical_rows / total_rows) * 60.0
        + (warning_rows / total_rows) * 20.0
        + min(15.0, miss_pct_overall * 1.2)
        + min(10.0, dup_pct * 0.8)
    )
    score = round(max(0.0, min(100.0, 100.0 - penalty)), 1)
    if score >= 90:
        grade = "A"
    elif score >= 80:
        grade = "B"
    elif score >= 65:
        grade = "C"
    elif score >= 50:
        grade = "D"
    else:
        grade = "F"

    recommendations = []
    if critical_rows > 0:
        recommendations.append("Inspect rows with invalid dates, non-numeric quantities/prices, or zero/negative prices before relying on forecasts.")
    if dup_count > 0:
        recommendations.append("Review duplicate rows to confirm whether they are repeated scans or genuine identical purchases.")
    if missing_by_col:
        top_col = missing_by_col[0]["column"]
        recommendations.append(f"Fill or verify missing entries in '{top_col}' ({missing_by_col[0]['missing_pct']}% missing) to improve segmentation and reporting.")
    if not recommendations:
        recommendations.append("Data quality looks strong! All core fields are clean and ready for BI analytics and forecasting.")

    return {
        "score": score,
        "grade": grade,
        "total_rows": total_rows,
        "valid_rows": valid_rows,
        "warning_rows": warning_rows,
        "critical_rows": critical_rows,
        "duplicate_count": dup_count,
        "duplicate_pct": dup_pct,
        "missing_pct_overall": miss_pct_overall,
        "missing_by_column": missing_by_col,
        "issues": issues,
        "recommendations": recommendations,
        "column_count": int(len(df.columns)),
    }
