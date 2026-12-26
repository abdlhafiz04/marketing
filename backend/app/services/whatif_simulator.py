"""What-If Business Scenario Simulator (hypothetical calculations only).

Never modifies the uploaded dataset. Clearly labels all results as hypothetical simulations.
"""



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


def run_simulation(df, price_pct=0.0, volume_pct=0.0, cost_pct=0.0, demand_pct=0.0, customer_pct=0.0):
    df = _norm_cols(df)
    if df is None or df.empty:
        return {"status": "empty"}

    price_pct = max(-50.0, min(100.0, float(price_pct)))
    volume_pct = max(-50.0, min(150.0, float(volume_pct)))
    cost_pct = max(-50.0, min(100.0, float(cost_pct)))
    demand_pct = max(-50.0, min(100.0, float(demand_pct)))
    customer_pct = max(-50.0, min(100.0, float(customer_pct)))

    base_rev = float(df["revenue"].sum()) if "revenue" in df.columns else 0.0
    base_qty = float(df["quantity"].sum()) if "quantity" in df.columns else float(len(df))
    base_tx = int(len(df))

    has_cost = "unit_cost" in df.columns and "quantity" in df.columns and df["unit_cost"].notna().any()
    if has_cost:
        base_cost = float((df["unit_cost"].fillna(0) * df["quantity"].fillna(0)).sum())
    else:
        base_cost = None

    price_mult = 1.0 + price_pct / 100.0
    qty_mult = (1.0 + volume_pct / 100.0) * (1.0 + demand_pct / 100.0) * (1.0 + customer_pct / 100.0)
    cost_mult = 1.0 + cost_pct / 100.0

    sim_qty = base_qty * qty_mult
    sim_rev = base_rev * price_mult * qty_mult
    sim_tx = int(round(base_tx * (1.0 + demand_pct / 100.0) * (1.0 + customer_pct / 100.0)))

    if has_cost and base_cost is not None:
        base_profit = base_rev - base_cost
        base_margin = (base_profit / base_rev * 100.0) if base_rev > 0 else 0.0
        sim_cost = base_cost * qty_mult * cost_mult
        sim_profit = sim_rev - sim_cost
        sim_margin = (sim_profit / sim_rev * 100.0) if sim_rev > 0 else 0.0
    else:
        base_profit = base_margin = sim_cost = sim_profit = sim_margin = None

    categories = []
    if "category" in df.columns and "revenue" in df.columns:
        for cat, grp_rev in df.groupby("category")["revenue"].sum().nlargest(8).items():
            b_r = float(grp_rev)
            s_r = b_r * price_mult * qty_mult
            categories.append({
                "category": str(cat),
                "base_revenue": round(b_r, 2),
                "sim_revenue": round(s_r, 2),
                "delta": round(s_r - b_r, 2),
                "delta_pct": round((s_r - b_r) / max(1e-9, b_r) * 100.0, 1),
            })

    return {
        "status": "ok",
        "hypothetical": True,
        "has_cost": has_cost,
        "inputs": {
            "price_pct": price_pct,
            "volume_pct": volume_pct,
            "cost_pct": cost_pct,
            "demand_pct": demand_pct,
            "customer_pct": customer_pct,
        },
        "baseline": {
            "revenue": round(base_rev, 2),
            "quantity": round(base_qty, 1),
            "transactions": base_tx,
            "cost": round(base_cost, 2) if base_cost is not None else None,
            "profit": round(base_profit, 2) if base_profit is not None else None,
            "margin_pct": round(base_margin, 1) if base_margin is not None else None,
        },
        "simulated": {
            "revenue": round(sim_rev, 2),
            "quantity": round(sim_qty, 1),
            "transactions": sim_tx,
            "cost": round(sim_cost, 2) if sim_cost is not None else None,
            "profit": round(sim_profit, 2) if sim_profit is not None else None,
            "margin_pct": round(sim_margin, 1) if sim_margin is not None else None,
        },
        "delta": {
            "revenue": round(sim_rev - base_rev, 2),
            "revenue_pct": round((sim_rev - base_rev) / max(1e-9, base_rev) * 100.0, 1),
            "profit": round(sim_profit - base_profit, 2) if (sim_profit is not None and base_profit is not None) else None,
            "margin_pts": round(sim_margin - base_margin, 1) if (sim_margin is not None and base_margin is not None) else None,
        },
        "categories": categories,
        "disclaimer": "Hypothetical simulation only — assumes constant product mix and no price elasticity beyond the sliders you set.",
    }
