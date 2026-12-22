"""VoltShadow Mission 3, workstream 2: wholesale prices, congestion and capacity cost.

PJM's Data Miner 2 API (da_hrl_lmps) needs a subscription key. When PJM_API_KEY is not
set this script uses two free sources instead:

  * EIA wholesale-market archive: hourly PJM day-ahead zonal LMP with its energy,
    congestion and loss components (published Sep 2020 - Jun 2025 only);
  * PJM's Base Residual Auction result workbooks, 2019/20 - 2028/29.

It then tests whether the Dominion zone's congestion price moved away from peer zones
while its baseload grew, controlling for gas price and degree hours.
"""
import os
import sys

import numpy as np
import pandas as pd
import requests
import statsmodels.api as sm

import sources as S
from util import connect, save, section, stars

TARGET = "DOM"
PEERS = ["BC", "PEP", "PL", "AE"]
LMP_YEARS = range(2019, 2027)
BRA_YEARS = [f"{y}-{y + 1}" for y in range(2019, 2029)]
BASE_TEMP_C = 18.0
HAC_LAGS_DAYS = 14
PERIODS = {            # baseline = first period
    "2020-21": ("2020-09-01", "2021-12-31"),
    "2022": ("2022-01-01", "2022-12-31"),
    "2023": ("2023-01-01", "2023-12-31"),
    "2024": ("2024-01-01", "2024-12-31"),
    "2025 H1": ("2025-01-01", "2025-06-30"),
}
# EIA's zone names -> the EIA-930 sub-region codes used in the load tables
ZONE_CODES = {
    "Allegheny Power System": "AP", "American Electric Power Co., Inc": "AEP",
    "American Transmission Systems, Inc": "ATSI", "Atlantic Electric Company": "AE",
    "Baltimore Gas and Electric Company": "BC", "ComEd": "CE",
    "Dayton Power and Light Company": "DAY", "Delmarva Power and Light": "DPL",
    "Dominion Energy": "DOM", "Duke Energy Ohio/Kentucky": "DEOK", "Duquesne Light": "DUQ",
    "East Kentucky Power Coop": "EKPC", "Jersey Central Power and Light Company": "JC",
    "Metropolitan Edison Company": "ME", "Ohio Valley Electric": "OVEC", "PECO Energy": "PE",
    "PJM Total": "PJM", "PPL Electric Utilities": "PL", "Pennsylvania Electric": "PN",
    "Potomac Electric Power": "PEP", "Public Service Electric and Gas Company": "PS",
    "Rockland Electric Company": "RECO",
}
NOT_LOAD_ZONES = ["OVEC", "PJM"]
COMPONENTS = {" LMP": "lmp", " (Congestion)": "congestion", " (Energy)": "energy",
              " (Loss)": "loss"}


# --------------------------------------------------------------------------
# ingestion
# --------------------------------------------------------------------------
def pjm_key_status():
    key = os.environ.get("PJM_API_KEY")
    if key:
        return "PJM_API_KEY is set"
    r = requests.get(f"{S.PJM_DATAMINER}/da_hrl_lmps", params={"rowCount": 1}, timeout=60)
    return f"PJM_API_KEY is not set; da_hrl_lmps without a key returns HTTP {r.status_code}"


def read_lmp_year(year, refresh):
    path = S.eia_pjm_da_zone_lmp(year, refresh)
    wide = pd.read_csv(path, skiprows=3)
    assert list(wide.columns[:5]) == [
        "UTC Timestamp (Interval Ending)", "Local Timestamp Eastern Time (Interval Beginning)",
        "Local Timestamp Eastern Time (Interval Ending)", "Local Date", "Hour Number"], \
        list(wide.columns[:5])
    parts = []
    for suffix, comp in COMPONENTS.items():
        cols = [c for c in wide.columns if c.endswith(suffix)]
        names = [c[: -len(suffix)] for c in cols]
        assert sorted(names) == sorted(ZONE_CODES), set(names) ^ set(ZONE_CODES)
        block = wide[cols].copy()
        block.columns = [ZONE_CODES[n] for n in names]
        block.insert(0, "utc_hour_end", pd.to_datetime(wide.iloc[:, 0]))
        block.insert(1, "local_date", pd.to_datetime(wide["Local Date"]))
        parts.append(block.melt(["utc_hour_end", "local_date"], var_name="zone",
                                value_name=comp).set_index(["utc_hour_end", "local_date", "zone"]))
    return pd.concat(parts, axis=1).reset_index()


def ingest_lmp(refresh):
    frames, missing = [], []
    for year in LMP_YEARS:
        try:
            frames.append(read_lmp_year(year, refresh))
        except RuntimeError:
            missing.append(year)
    lmp = pd.concat(frames, ignore_index=True)
    assert not lmp.duplicated(["utc_hour_end", "zone"]).any()
    return lmp, missing


def _num(v):
    return pd.to_numeric(v, errors="coerce")


def read_bra(delivery_year, refresh):
    """Zonal table and LDA price table from one auction workbook."""
    path = S.pjm_bra_workbook(delivery_year, refresh)
    raw = pd.read_excel(path, sheet_name="BRA Load Pricing Results", header=None)
    first = raw[0].astype(str).str.strip()

    lda_hdr = raw.index[first == "LDA"][0]
    hdr = raw.loc[lda_hdr].astype(str).str.strip()
    col = {name: next(i for i, h in hdr.items() if h.startswith(name))
           for name in ("LDA Base UCAP Obligation", "System Marginal Price",
                        "Locational Price Adder", "LDA Capacity Price")}
    rows = []
    for i in range(lda_hdr + 1, len(raw)):
        if pd.isna(raw.loc[i, 0]) or pd.isna(_num(raw.loc[i, col["LDA Capacity Price"]])):
            break
        rows.append({"delivery_year": delivery_year, "lda": str(raw.loc[i, 0]).strip(),
                     "ucap_obligation_mw": _num(raw.loc[i, col["LDA Base UCAP Obligation"]]),
                     "system_marginal_price": _num(raw.loc[i, col["System Marginal Price"]]),
                     "locational_price_adder": _num(raw.loc[i, col["Locational Price Adder"]]),
                     "lda_capacity_price": _num(raw.loc[i, col["LDA Capacity Price"]])})
    lda = pd.DataFrame(rows)

    zone_hdr = raw.index[first == "Zone"][0]
    hdr = raw.loc[zone_hdr].astype(str).str.replace(r"\s+", " ", regex=True).str.strip()
    assert "W/N Coincident Peak" in hdr[4] and "Prelim. Zonal Peak Load" in hdr[6] \
        and "UCAP Obligation" in hdr[9] and hdr[10].startswith("Preliminary Zonal Capacity Price"), \
        hdr.tolist()
    has_adjustment = "RPM Load Adjustments" in hdr[7]
    rows = []
    for i in range(zone_hdr + 1, len(raw)):
        label = raw.loc[i, 0]
        if pd.isna(label) or pd.isna(_num(raw.loc[i, 9])):
            break
        label = str(label).strip()
        rows.append({
            "delivery_year": delivery_year, "zone": label.rstrip("* ").strip(),
            "footnote_mark": label[len(label.rstrip("* ")):].strip(),
            "wn_coincident_peak_mw": _num(raw.loc[i, 4]),
            "forecast_peak_mw": _num(raw.loc[i, 6]),
            "rpm_load_adjustment_mw": _num(raw.loc[i, 7]) if has_adjustment else np.nan,
            "ucap_obligation_mw": _num(raw.loc[i, 9]),
            "zonal_capacity_price": _num(raw.loc[i, 10]),
        })
    zonal = pd.DataFrame(rows)
    # the block ends with an unlabelled total row; keep it only if it matches the RTO figure
    total = zonal["zonal_capacity_price"].isna()
    rto_mw = lda.loc[lda["lda"] == "RTO", "ucap_obligation_mw"].iloc[0]
    assert total.sum() == 1 and abs(zonal.loc[total, "ucap_obligation_mw"].iloc[0] - rto_mw) < 1
    zonal.loc[total, "zone"] = "RTO_TOTAL"
    assert {"DOM", "BGE", "PEPCO", "PL", "AE"} <= set(zonal["zone"]), zonal["zone"].tolist()
    return lda, zonal


def degree_hours(con):
    """Daily cooling/heating degree hours (base 18 C) per zone, by Eastern local date."""
    w = con.execute("SELECT zone, utc_hour_start, temp_c FROM b_zone_weather_hourly").df()
    local = w["utc_hour_start"].dt.tz_localize("UTC").dt.tz_convert("America/New_York")
    w["local_date"] = local.dt.tz_localize(None).dt.normalize()
    w["cdh"] = (w["temp_c"] - BASE_TEMP_C).clip(lower=0)
    w["hdh"] = (BASE_TEMP_C - w["temp_c"]).clip(lower=0)
    return w.groupby(["zone", "local_date"])[["cdh", "hdh"]].sum().reset_index()


# --------------------------------------------------------------------------
# econometrics
# --------------------------------------------------------------------------
def daily_spread(daily, value, controls):
    """Daily DOM minus control-zone mean for one price component."""
    wide = daily.pivot(index="local_date", columns="zone", values=value)
    return (wide[TARGET] - wide[controls].mean(axis=1)).rename("spread").dropna()


def design(index, dh, gas):
    x = pd.DataFrame(index=index)
    d = dh.pivot(index="local_date", columns="zone")
    x["cdh_dom"] = d["cdh"][TARGET].reindex(index) / 24
    x["hdh_dom"] = d["hdh"][TARGET].reindex(index) / 24
    x["cdh_peers"] = d["cdh"][PEERS].mean(axis=1).reindex(index) / 24
    x["hdh_peers"] = d["hdh"][PEERS].mean(axis=1).reindex(index) / 24
    x["henry_hub"] = gas.reindex(index)
    months = pd.get_dummies(index.month, prefix="m", drop_first=True).astype(float)
    months.index = index
    return x.join(months)


def did_by_period(y, x):
    """y on period dummies (baseline = first period) + controls, Newey-West SE."""
    X = x.copy()
    for name, (lo, hi) in list(PERIODS.items())[1:]:
        X[f"period_{name}"] = ((y.index >= lo) & (y.index <= hi)).astype(float)
    ok = X.notna().all(axis=1) & y.notna()
    fit = sm.OLS(y[ok], sm.add_constant(X[ok])).fit(cov_type="HAC",
                                                    cov_kwds={"maxlags": HAC_LAGS_DAYS})
    return fit, int(ok.sum())


def did_trend(y, x):
    X = x.copy()
    X["trend_per_year"] = (y.index - y.index[0]).days / 365.25
    ok = X.notna().all(axis=1) & y.notna()
    fit = sm.OLS(y[ok], sm.add_constant(X[ok])).fit(cov_type="HAC",
                                                    cov_kwds={"maxlags": HAC_LAGS_DAYS})
    return fit, int(ok.sum())


def coef_rows(fit, n, outcome, control_group, keys):
    ci = fit.conf_int()
    return [{"outcome": outcome, "control_group": control_group, "term": k,
             "coef_usd_mwh": fit.params[k], "ci95_low": ci.loc[k, 0], "ci95_high": ci.loc[k, 1],
             "p_value": fit.pvalues[k], "n_days": n} for k in keys]


def placebo_trends(daily, value, zones):
    """Trend of (zone - mean of all other zones), monthly means, for every zone in turn."""
    wide = daily.pivot(index="local_date", columns="zone", values=value)[zones].dropna()
    monthly = wide.groupby(wide.index.to_period("M")).mean()
    t = np.arange(len(monthly)) / 12
    rows = []
    for z in zones:
        gap = monthly[z] - monthly.drop(columns=z).mean(axis=1)
        slope = np.polyfit(t, gap.values, 1)[0]
        first = gap[gap.index.year <= 2021].mean()
        last = gap[gap.index.year >= 2024].mean()
        rows.append({"zone": z, "trend_usd_mwh_per_year": slope,
                     "gap_2020_21": first, "gap_2024_25": last, "gap_change": last - first})
    out = pd.DataFrame(rows).sort_values("trend_usd_mwh_per_year", ascending=False)
    out["rank_of_20"] = np.arange(1, len(out) + 1)
    return out.reset_index(drop=True), len(monthly)


if __name__ == "__main__":
    refresh = "--refresh" in sys.argv
    pd.set_option("display.width", 220)
    pd.set_option("display.max_columns", 40)
    pd.set_option("display.float_format", lambda v: f"{v:,.3f}")
    con = connect()

    section("W2.0 DATA ACCESS")
    print(pjm_key_status())
    print("-> Data Miner 2 ingestion not built (no key to test it against); using EIA "
          "wholesale archive + PJM auction workbooks.")

    section("W2.1 EIA DAY-AHEAD ZONAL LMP: SCHEMA AND COVERAGE")
    lmp, missing_years = ingest_lmp(refresh)
    print(f"Years not published by EIA at this path: {missing_years}")
    print(f"Rows: {len(lmp):,}; zones: {lmp['zone'].nunique()}; "
          f"{lmp['utc_hour_end'].min()} -> {lmp['utc_hour_end'].max()} UTC")
    print(lmp[lmp["zone"] == TARGET].head(5).to_string(index=False))
    resid = (lmp["lmp"] - lmp[["energy", "congestion", "loss"]].sum(axis=1)).abs()
    spread_e = lmp.groupby("utc_hour_end")["energy"].agg(lambda s: s.max() - s.min())
    print(f"Check LMP = energy + congestion + loss: max abs gap {resid.max():.4f} $/MWh")
    print(f"Check energy component identical across zones: max spread {spread_e.max():.4f} $/MWh")
    hours = lmp[lmp["zone"] == TARGET].groupby(lmp["local_date"].dt.year).agg(
        hours=("lmp", "size"), first_day=("local_date", "min"), last_day=("local_date", "max"))
    hours["hours_in_year"] = [8784 if y % 4 == 0 else 8760 for y in hours.index]
    hours["coverage_pct"] = hours["hours"] / hours["hours_in_year"] * 100
    print("\nCoverage by year:")
    print(hours.to_string())

    n = lmp.groupby(["zone", "local_date"])["lmp"].transform("size")
    daily = (lmp[n >= 23].groupby(["zone", "local_date"])[list(COMPONENTS.values())]
             .mean().reset_index())
    print(f"\nComplete days kept: {daily['local_date'].nunique():,}")

    section("W2.2 DOM VS PEERS: ANNUAL AVERAGES (simple time averages, $/MWh)")
    daily["year"] = daily["local_date"].dt.year
    zones20 = sorted(set(ZONE_CODES.values()) - set(NOT_LOAD_ZONES))
    others = [z for z in zones20 if z != TARGET]
    def yearly(value, zs):
        return daily[daily["zone"].isin(zs)].groupby("year")[value].mean()
    annual = pd.DataFrame({
        "days": daily[daily["zone"] == TARGET].groupby("year").size(),
        "dom_lmp": yearly("lmp", [TARGET]), "peers_lmp": yearly("lmp", PEERS),
        "other19_lmp": yearly("lmp", others),
        "dom_congestion": yearly("congestion", [TARGET]),
        "peers_congestion": yearly("congestion", PEERS),
        "other19_congestion": yearly("congestion", others),
        "dom_loss": yearly("loss", [TARGET]), "energy": yearly("energy", [TARGET]),
    })
    annual["dom_minus_peers_congestion"] = annual["dom_congestion"] - annual["peers_congestion"]
    annual["dom_minus_other19_congestion"] = annual["dom_congestion"] - annual["other19_congestion"]
    print(annual.to_string())
    by_zone = daily[daily["zone"].isin([TARGET] + PEERS)].pivot_table(
        index="year", columns="zone", values="congestion")[[TARGET] + PEERS]
    print("\nCongestion component by zone:")
    print(by_zone.to_string())

    # load-weighted: what the congestion component adds to DOM's day-ahead energy bill
    load = con.execute(f"""SELECT utc_hour_end, demand_mw FROM b_pjm_zone_load_hourly
                           WHERE zone = '{TARGET}' AND NOT is_suspect""").df()
    dom = lmp[lmp["zone"] == TARGET].merge(load, on="utc_hour_end")
    dom["year"] = dom["local_date"].dt.year
    lw = dom.groupby("year").apply(lambda g: pd.Series({
        "hours": len(g),
        "load_weighted_lmp": (g["lmp"] * g["demand_mw"]).sum() / g["demand_mw"].sum(),
        "load_weighted_congestion": (g["congestion"] * g["demand_mw"]).sum() / g["demand_mw"].sum(),
        "congestion_usd_m_covered_hours": (g["congestion"] * g["demand_mw"]).sum() / 1e6,
        "energy_bill_usd_m_covered_hours": (g["lmp"] * g["demand_mw"]).sum() / 1e6}))
    lw["congestion_share_of_bill_pct"] = (lw["congestion_usd_m_covered_hours"]
                                          / lw["energy_bill_usd_m_covered_hours"] * 100)
    print("\nDOM metered load x day-ahead price (gross, before any FTR/ARR offsets; "
          "covered hours only):")
    print(lw.to_string())

    section("W2.3 DIFFERENCE-IN-DIFFERENCES: DOM MINUS CONTROLS, DAILY")
    dh = degree_hours(con)
    gas = S.henry_hub_daily(refresh).set_index("date")["henry_hub_usd_mmbtu"]
    gas = gas.reindex(pd.date_range(gas.index.min(), gas.index.max())).ffill()
    results, period_keys = [], [f"period_{k}" for k in list(PERIODS)[1:]]
    for outcome in ("congestion", "lmp"):
        for label, controls in (("4 peers (BC, PEP, PL, AE)", PEERS),
                                ("19 other PJM zones", others)):
            y = daily_spread(daily, outcome, controls)
            x = design(y.index, dh, gas)
            fit, n_days = did_by_period(y, x)
            results += coef_rows(fit, n_days, outcome, label, period_keys)
            results += coef_rows(fit, n_days, outcome, label,
                                 ["henry_hub", "cdh_dom", "hdh_dom"])
            fit_t, _ = did_trend(y, x)
            results += coef_rows(fit_t, n_days, outcome, label, ["trend_per_year"])
            print(f"\nOutcome: DOM {outcome} minus {label}; n = {n_days} days; "
                  f"baseline {list(PERIODS)[0]}; Newey-West {HAC_LAGS_DAYS} lags")
            ci = fit.conf_int()
            for k in period_keys:
                print(f"  {k:<16} {fit.params[k]:+7.2f} $/MWh  95% CI [{ci.loc[k, 0]:+.2f}, "
                      f"{ci.loc[k, 1]:+.2f}]  p = {fit.pvalues[k]:.4f} {stars(fit.pvalues[k])}")
            ci = fit_t.conf_int()
            k = "trend_per_year"
            print(f"  linear trend     {fit_t.params[k]:+7.2f} $/MWh per year  95% CI "
                  f"[{ci.loc[k, 0]:+.2f}, {ci.loc[k, 1]:+.2f}]  p = {fit_t.pvalues[k]:.4f} "
                  f"{stars(fit_t.pvalues[k])}")
            if outcome == "congestion" and controls is PEERS:
                print(f"  controls: Henry Hub {fit.params['henry_hub']:+.2f} per $/MMBtu "
                      f"(p = {fit.pvalues['henry_hub']:.3f}); DOM cooling degree "
                      f"{fit.params['cdh_dom']:+.2f} (p = {fit.pvalues['cdh_dom']:.3f}); "
                      f"DOM heating degree {fit.params['hdh_dom']:+.2f} "
                      f"(p = {fit.pvalues['hdh_dom']:.3f}); R2 = {fit.rsquared:.3f}")
    # same test with the spread scaled by the system energy price (fuel-price neutral)
    energy = daily[daily["zone"] == TARGET].set_index("local_date")["energy"]
    for label, controls in (("4 peers (BC, PEP, PL, AE)", PEERS), ("19 other PJM zones", others)):
        y = (daily_spread(daily, "congestion", controls) / energy.clip(lower=5) * 100).dropna()
        x = design(y.index, dh, gas).drop(columns="henry_hub")
        fit, n_days = did_by_period(y, x)
        fit_t, _ = did_trend(y, x)
        results += coef_rows(fit, n_days, "congestion_pct_of_energy_price", label, period_keys)
        results += coef_rows(fit_t, n_days, "congestion_pct_of_energy_price", label,
                             ["trend_per_year"])
        print(f"\nOutcome: DOM congestion minus {label}, as % of the system energy price; "
              f"n = {n_days} days")
        ci = fit.conf_int()
        for k in period_keys:
            print(f"  {k:<16} {fit.params[k]:+7.2f} pts  95% CI [{ci.loc[k, 0]:+.2f}, "
                  f"{ci.loc[k, 1]:+.2f}]  p = {fit.pvalues[k]:.4f} {stars(fit.pvalues[k])}")
        ci, k = fit_t.conf_int(), "trend_per_year"
        print(f"  linear trend     {fit_t.params[k]:+7.2f} pts per year  95% CI "
              f"[{ci.loc[k, 0]:+.2f}, {ci.loc[k, 1]:+.2f}]  p = {fit_t.pvalues[k]:.4f} "
              f"{stars(fit_t.pvalues[k])}")
    did = pd.DataFrame(results).rename(columns={"coef_usd_mwh": "coef"})

    section("W2.4 PLACEBO TEST: IS DOM'S TREND UNUSUAL AMONG THE 20 ZONES?")
    placebo, n_months = placebo_trends(daily, "congestion", zones20)
    rank = int(placebo.loc[placebo["zone"] == TARGET, "rank_of_20"].iloc[0])
    slope = placebo.loc[placebo["zone"] == TARGET, "trend_usd_mwh_per_year"].iloc[0]
    n_extreme = int((placebo["trend_usd_mwh_per_year"].abs() >= abs(slope)).sum())
    print(f"Monthly congestion gap (zone minus mean of other 19), {n_months} months, "
          "trend per year:")
    print(placebo.to_string(index=False))
    print(f"\nDOM rank by upward trend: {rank} of 20 -> one-sided permutation p = {rank}/20 "
          f"= {rank / 20:.2f}; two-sided (|trend| at least as large): {n_extreme}/20 = "
          f"{n_extreme / 20:.2f}")

    section("W2.5 CAPACITY MARKET: BASE RESIDUAL AUCTION RESULTS")
    ldas, zonals = [], []
    for dy in BRA_YEARS:
        lda, zonal = read_bra(dy, refresh)
        ldas.append(lda)
        zonals.append(zonal)
    lda, zonal = pd.concat(ldas, ignore_index=True), pd.concat(zonals, ignore_index=True)
    print(f"Auctions parsed: {zonal['delivery_year'].nunique()}; zonal rows {len(zonal)}; "
          f"LDA rows {len(lda)}")
    print(zonal[zonal["zone"] == "DOM"].to_string(index=False))
    price = zonal.pivot(index="delivery_year", columns="zone", values="zonal_capacity_price")
    rto = lda[lda["lda"] == "RTO"].set_index("delivery_year")
    cap = pd.DataFrame({
        "rto_price": rto["lda_capacity_price"],
        "dom_price": price["DOM"], "bge_price": price["BGE"], "pepco_price": price["PEPCO"],
        "ppl_price": price["PL"], "ae_price": price["AE"],
    })
    cap["dom_minus_rto"] = cap["dom_price"] - cap["rto_price"]
    d = zonal[zonal["zone"] == "DOM"].set_index("delivery_year")
    cap["dom_forecast_peak_mw"] = d["forecast_peak_mw"]
    cap["dom_rpm_load_adjustment_mw"] = d["rpm_load_adjustment_mw"]
    cap["dom_ucap_obligation_mw"] = d["ucap_obligation_mw"]
    cap["dom_share_of_rto_obligation_pct"] = d["ucap_obligation_mw"] / rto["ucap_obligation_mw"] * 100
    cap["dom_mostly_outside_auction"] = d["ucap_obligation_mw"] < 0.5 * d["ucap_obligation_mw"].max()
    cap["dom_obligation_x_price_usd_m"] = (d["ucap_obligation_mw"] * d["zonal_capacity_price"]
                                           * 365 / 1e6)
    cap["price_cap_binding"] = cap.index.isin(["2026-2027", "2027-2028", "2028-2029"])
    print("\nZonal capacity price, $/MW-day (UCAP), and DOM obligation:")
    print(cap.to_string())
    full = cap[~cap["dom_mostly_outside_auction"]]
    free = full[~full["price_cap_binding"]]
    print(f"\nAuctions with DOM load fully in the auction: {len(full)}; of those not at the "
          f"administrative cap: {len(free)}; DOM priced above RTO in "
          f"{int((free['dom_minus_rto'] > 0.5).sum())} of them "
          f"({', '.join(free.index[free['dom_minus_rto'] > 0.5])})")
    adj = zonal.dropna(subset=["rpm_load_adjustment_mw"]).pivot(
        index="zone", columns="delivery_year", values="rpm_load_adjustment_mw")
    adj = adj.sort_values(adj.columns[-1], ascending=False)
    assert np.allclose(adj.drop(index="RTO_TOTAL").sum(), adj.loc["RTO_TOTAL"], atol=1)
    adj.loc["DOM share of total, %"] = adj.loc["DOM"] / adj.loc["RTO_TOTAL"] * 100
    print("\nPJM 'RPM Load Adjustments' inside each zone's forecast peak, MW (top zones):")
    print(pd.concat([adj.head(6), adj.tail(1)]).to_string())

    save(con, "c_da_lmp_hourly", lmp, csv=False)
    save(con, "c_da_lmp_daily", daily, csv=False)
    save(con, "c_lmp_coverage", hours.reset_index(names="year"))
    save(con, "c_lmp_annual_dom_vs_peers", annual.reset_index())
    save(con, "c_dom_congestion_load_weighted", lw.reset_index())
    save(con, "c_congestion_did", did)
    save(con, "c_congestion_placebo_zones", placebo)
    save(con, "c_rpm_bra_zonal", zonal)
    save(con, "c_rpm_bra_lda", lda)
    save(con, "c_capacity_price_dom_vs_rto", cap.reset_index())
    con.close()
    print("\nSaved c_* tables to DuckDB and data/c_*.csv")
