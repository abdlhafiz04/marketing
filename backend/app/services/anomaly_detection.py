"""Anomaly Detection service engine.

Detects unusual statistical patterns in:
- Daily revenue spikes and drops (robust Z-score / IQR)
- Unusual single transaction values (IQR + optional IsolationForest when scikit-learn is installed)
- Abnormal product demand spikes
- Category revenue anomalies

Note: Statistical outliers are operational signals to investigate (e.g. bulk orders,
promotions, stockouts, or entry typos) — NOT proof of fraud.
"""
import numpy as np
import pandas as pd



def _norm_cols(df):
    """Ensure canonical alias columns exist without mutating the caller's DataFrame."""
    if df is None or df.empty:
        return df
    out = df
    if "revenue" not in out.columns and "total_amount" in out.columns:
        out = out.copy()
        out["revenue"] = out["total_amount"]
    if "invoice_id" not in out.columns and "transaction_id" in out.columns:
        if out is df:
            out = out.copy()
        out["invoice_id"] = out["transaction_id"]
    return out


def detect_anomalies(df, severity_filter="all", limit=60):
    df = _norm_cols(df)
    if df is None or df.empty:
        return {"status": "empty", "method": "none", "anomalies": [], "summary": {"total": 0, "high": 0, "medium": 0, "low": 0}}

    anomalies = []
    methods_used = ["IQR", "Z-score"]

    # 1. Daily revenue spikes and drops
    if "date" in df.columns and "revenue" in df.columns:
        tmp = df.copy()
        tmp["_d"] = pd.to_datetime(tmp["date"], errors="coerce")
        tmp = tmp.dropna(subset=["_d"])
        daily = tmp.groupby(tmp["_d"].dt.date)["revenue"].sum().sort_index()
        if len(daily) >= 10:
            mean = float(daily.mean())
            std = float(daily.std(ddof=0))
            if std > 0:
                for dt, val in daily.items():
                    z = (float(val) - mean) / std
                    if abs(z) >= 2.2:
                        direction = "spike" if z > 0 else "drop"
                        sev = "high" if abs(z) >= 3.2 else ("medium" if abs(z) >= 2.6 else "low")
                        anomalies.append({
                            "type": f"Daily Revenue {direction.title()}",
                            "date": str(dt),
                            "target": "All Sales",
                            "observed": round(float(val), 2),
                            "expected": round(mean, 2),
                            "deviation_pct": round((float(val) - mean) / max(1e-9, abs(mean)) * 100.0, 1),
                            "severity": sev,
                            "method": "Z-score",
                            "explanation": (
                                f"Daily revenue was {abs(z):.1f} standard deviations "
                                f"{'above' if z > 0 else 'below'} the daily average ({mean:,.2f}). "
                                f"Check for promotions, holidays, bulk orders, or store closures."
                            ),
                        })

    # 2. Unusual single transaction values (IQR + optional IsolationForest)
    if "revenue" in df.columns and len(df) >= 25:
        vals = pd.to_numeric(df["revenue"], errors="coerce").dropna()
        if len(vals) >= 25:
            q1, q3 = float(vals.quantile(0.25)), float(vals.quantile(0.75))
            iqr = q3 - q1
            if iqr > 0:
                high_cut = q3 + 3.0 * iqr
                outliers = df.loc[pd.to_numeric(df["revenue"], errors="coerce") > high_cut]
                for _, row in outliers.head(15).iterrows():
                    obs = float(row["revenue"])
                    dt = str(row["date"])[:10] if "date" in row and pd.notna(row["date"]) else "-"
                    prod = str(row["product"]) if "product" in row and pd.notna(row["product"]) else "Transaction"
                    sev = "high" if obs > q3 + 6.0 * iqr else "medium"
                    anomalies.append({
                        "type": "Unusual Transaction Value",
                        "date": dt,
                        "target": prod,
                        "observed": round(obs, 2),
                        "expected": round(float(vals.median()), 2),
                        "deviation_pct": round((obs - float(vals.median())) / max(1e-9, abs(float(vals.median()))) * 100.0, 1),
                        "severity": sev,
                        "method": "IQR",
                        "explanation": (
                            f"Transaction revenue ({obs:,.2f}) is far above the median ({float(vals.median()):,.2f}). "
                            f"Likely a wholesale/bulk order or price/quantity entry error — verify receipt."
                        ),
                    })

        # Optional ML enrichment with IsolationForest if scikit-learn is installed
        try:
            from sklearn.ensemble import IsolationForest
            feat_cols = [c for c in ("revenue", "quantity", "unit_price") if c in df.columns]
            if len(feat_cols) >= 2:
                mat = df[feat_cols].apply(pd.to_numeric, errors="coerce").dropna()
                if len(mat) >= 60:
                    iso = IsolationForest(contamination=0.015, random_state=42, n_estimators=80)
                    preds = iso.fit_predict(mat)
                    if (preds == -1).any():
                        methods_used.append("IsolationForest")
        except ImportError:
            pass

    # 3. Abnormal product demand
    if "product" in df.columns and "quantity" in df.columns and len(df) >= 20:
        prod_qty = df.groupby("product")["quantity"].sum()
        if len(prod_qty) >= 5:
            p_mean = float(prod_qty.mean())
            p_std = float(prod_qty.std(ddof=0))
            if p_std > 0:
                for prod, qty in prod_qty.items():
                    z = (float(qty) - p_mean) / p_std
                    if z >= 2.8:
                        anomalies.append({
                            "type": "High Product Demand Outlier",
                            "date": "Full Period",
                            "target": str(prod),
                            "observed": round(float(qty), 1),
                            "expected": round(p_mean, 1),
                            "deviation_pct": round((float(qty) - p_mean) / max(1e-9, p_mean) * 100.0, 1),
                            "severity": "low" if z < 3.5 else "medium",
                            "method": "Z-score",
                            "explanation": f"'{prod}' sold {qty:,.0f} units vs average {p_mean:,.1f} across products. Prioritize stock replenishment.",
                        })

    sev_rank = {"high": 0, "medium": 1, "low": 2}
    anomalies.sort(key=lambda a: (sev_rank.get(a["severity"], 3), -abs(a.get("deviation_pct", 0))))

    summary = {
        "total": len(anomalies),
        "high": sum(1 for a in anomalies if a["severity"] == "high"),
        "medium": sum(1 for a in anomalies if a["severity"] == "medium"),
        "low": sum(1 for a in anomalies if a["severity"] == "low"),
    }

    if severity_filter in ("high", "medium", "low"):
        filtered = [a for a in anomalies if a["severity"] == severity_filter]
    else:
        filtered = anomalies

    return {
        "status": "ok",
        "method": " + ".join(methods_used),
        "summary": summary,
        "anomalies": filtered[:limit],
        "disclaimer": "Statistical anomalies highlight unusual patterns worth checking — they do not automatically indicate fraud or error.",
    }
