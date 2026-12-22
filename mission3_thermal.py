"""VoltShadow Mission 3, workstream 3: hourly thermal and extreme-weather decomposition.

For every zone and year an hourly regression splits metered load into
  * a weather-insensitive base (hour-of-day x weekday/weekend profile + within-year drift),
  * a cooling response (per degree C above 18 C, with an extra slope above 32 C),
  * a heating response (per degree C below 15 C, with an extra slope below -5 C).
Peak percentiles and peak-to-median ratios are then compared 2019 -> 2025/2026 for the
Dominion zone and for the four peer zones.
"""
import sys

import numpy as np
import pandas as pd
import statsmodels.api as sm

from util import connect, save, section

TARGET = "DOM"
PEERS = ["BC", "PEP", "PL", "AE"]
POOLED = "PEERS_POOLED"
YEARS = range(2019, 2027)
BASE_YEAR, LAST_FULL_YEAR = 2019, 2025
COOL_C, HEAT_C = 18.0, 15.0          # hinge points of the ordinary cooling / heating response
HOT_C, FREEZE_C = 32.0, -5.0         # extreme-weather thresholds set in the brief
MIN_EXTREME_HOURS = 24               # below this an extreme slope is not reported
HAC_LAGS = 24
N_BOOT, BLOCK_DAYS, SEED = 2000, 7, 20261212


def load_zone_hours(con):
    df = con.execute(f"""
        SELECT l.zone, l.utc_hour_end, l.local_hour_end - INTERVAL 1 HOUR AS local_start,
               l.demand_mw, w.temp_c
        FROM b_pjm_zone_load_hourly l
        JOIN b_zone_weather_hourly w
          ON w.zone = l.zone AND w.utc_hour_start = l.utc_hour_end - INTERVAL 1 HOUR
        WHERE NOT l.is_suspect AND l.demand_mw IS NOT NULL AND l.zone IN ({",".join(repr(z) for z in [TARGET] + PEERS)})
        ORDER BY l.zone, l.utc_hour_end""").df()
    # pooled peer control: summed load, simple mean of the four zone temperatures
    peers = df[df["zone"].isin(PEERS)]
    n = peers.groupby("utc_hour_end")["zone"].transform("size")
    pooled = (peers[n == len(PEERS)].groupby(["utc_hour_end", "local_start"])
              .agg(demand_mw=("demand_mw", "sum"), temp_c=("temp_c", "mean")).reset_index())
    pooled["zone"] = POOLED
    df = pd.concat([df, pooled], ignore_index=True).sort_values(["zone", "utc_hour_end"])
    df["year"] = df["local_start"].dt.year
    df["temp_24h"] = df.groupby("zone")["temp_c"].transform(lambda s: s.rolling(24, 12).mean())
    return df[df["year"].isin(YEARS)].dropna(subset=["temp_c", "temp_24h"]).reset_index(drop=True)


def thermal_terms(temp, temp_24h):
    return pd.DataFrame({
        "cool": (temp - COOL_C).clip(lower=0), "hot_extra": (temp - HOT_C).clip(lower=0),
        "heat": (HEAT_C - temp).clip(lower=0), "freeze_extra": (FREEZE_C - temp).clip(lower=0),
        "cool_24h": (temp_24h - COOL_C).clip(lower=0), "heat_24h": (HEAT_C - temp_24h).clip(lower=0),
    })


def profile_dummies(local_start):
    key = local_start.dt.hour + 24 * (local_start.dt.dayofweek >= 5)
    return pd.get_dummies(key, prefix="h").astype(float)


def fit_zone_year(g):
    g = g.reset_index(drop=True)
    X = thermal_terms(g["temp_c"], g["temp_24h"])
    n_hot, n_freeze = int((g["temp_c"] > HOT_C).sum()), int((g["temp_c"] < FREEZE_C).sum())
    if n_hot < MIN_EXTREME_HOURS:
        X = X.drop(columns="hot_extra")
    if n_freeze < MIN_EXTREME_HOURS:
        X = X.drop(columns="freeze_extra")
    X["drift"] = g["local_start"].dt.dayofyear / 365.0 - 0.5
    X = pd.concat([X, profile_dummies(g["local_start"])], axis=1)
    fit = sm.OLS(g["demand_mw"], X).fit(cov_type="HAC", cov_kwds={"maxlags": HAC_LAGS})
    b, cov = fit.params, fit.cov_params()

    def combo(names):
        names = [n for n in names if n in b.index]
        est = b[names].sum()
        se = np.sqrt(cov.loc[names, names].values.sum())
        return est, est - 1.96 * se, est + 1.96 * se

    cooling = (X[[c for c in ("cool", "hot_extra", "cool_24h") if c in X]] * b).sum(axis=1)
    heating = (X[[c for c in ("heat", "freeze_extra", "heat_24h") if c in X]] * b).sum(axis=1)
    base = g["demand_mw"] - fit.resid - cooling - heating       # profile + drift
    actual_minus_base = g["demand_mw"] - base                   # weather part incl. residual
    hot, cold = g["temp_c"] > HOT_C, g["temp_c"] < FREEZE_C
    row = {
        "n_hours": len(g), "r2": fit.rsquared, "mean_load_mw": g["demand_mw"].mean(),
        "base_mw": base.mean(), "cooling_avg_mw": cooling.mean(), "heating_avg_mw": heating.mean(),
        "base_share_pct": base.mean() / g["demand_mw"].mean() * 100,
        "n_hot_hours": n_hot, "n_freeze_hours": n_freeze,
        "hot_uplift_mw": actual_minus_base[hot].mean() if n_hot else np.nan,
        "freeze_uplift_mw": actual_minus_base[cold].mean() if n_freeze else np.nan,
    }
    # marginal MW per degree C: concurrent + 24-hour terms move together in a sustained event
    for name, terms in (("cool_slope", ["cool", "cool_24h"]), ("heat_slope", ["heat", "heat_24h"])):
        row[f"{name}_mw_per_c"], row[f"{name}_lo"], row[f"{name}_hi"] = combo(terms)
    if "hot_extra" in b.index:
        row["hot_slope_mw_per_c"], row["hot_slope_lo"], row["hot_slope_hi"] = combo(
            ["cool", "cool_24h", "hot_extra"])
    if "freeze_extra" in b.index:
        row["freeze_slope_mw_per_c"], row["freeze_slope_lo"], row["freeze_slope_hi"] = combo(
            ["heat", "heat_24h", "freeze_extra"])
    return row, fit, list(X.columns)


def peak_stats(load):
    q = load.quantile([0.5, 0.99, 0.999])
    return {"hours": len(load), "mean_mw": load.mean(), "median_mw": q[0.5], "p99_mw": q[0.99],
            "p99_9_mw": q[0.999], "max_mw": load.max(),
            "p99_to_median": q[0.99] / q[0.5], "p99_9_to_median": q[0.999] / q[0.5],
            "max_to_median": load.max() / q[0.5], "load_factor_mean_over_max": load.mean() / load.max()}


def block_bootstrap_shift(a, b, rng):
    """CI for the change in peak statistics between two years, resampling 7-day blocks."""
    def blocks(g):
        day = g["local_start"].dt.dayofyear.values
        return [g["demand_mw"].values[(day - 1) // BLOCK_DAYS == k]
                for k in range(int(np.ceil(366 / BLOCK_DAYS)))
                if ((day - 1) // BLOCK_DAYS == k).any()]
    A, B = blocks(a), blocks(b)
    keys = ["median_mw", "p99_mw", "p99_9_mw", "p99_9_to_median", "max_to_median"]
    draws = []
    for _ in range(N_BOOT):
        sa = pd.Series(np.concatenate([A[i] for i in rng.integers(0, len(A), len(A))]))
        sb = pd.Series(np.concatenate([B[i] for i in rng.integers(0, len(B), len(B))]))
        pa, pb = peak_stats(sa), peak_stats(sb)
        draws.append([pb[k] - pa[k] for k in keys])
    draws = np.array(draws)
    pa, pb = peak_stats(a["demand_mw"]), peak_stats(b["demand_mw"])
    return [{"statistic": k, "change": pb[k] - pa[k],
             "ci95_low": np.percentile(draws[:, i], 2.5),
             "ci95_high": np.percentile(draws[:, i], 97.5)} for i, k in enumerate(keys)]


if __name__ == "__main__":
    pd.set_option("display.width", 230)
    pd.set_option("display.max_columns", 40)
    pd.set_option("display.float_format", lambda v: f"{v:,.2f}")
    con = connect()
    df = load_zone_hours(con)

    section("W3.1 INPUT")
    print(f"Hourly rows with load and temperature: {len(df):,}; zones {sorted(df['zone'].unique())}")
    print(df[df["zone"] == TARGET].head(5).to_string(index=False))
    span = df.groupby("year")["local_start"].agg(["min", "max", "size"])
    print(span.to_string())
    ext = df[df["zone"].isin([TARGET, POOLED])].groupby(["zone", "year"])["temp_c"].agg(
        hours_above_32c=lambda s: (s > HOT_C).sum(), hours_below_minus5c=lambda s: (s < FREEZE_C).sum(),
        max_c="max", min_c="min").unstack("zone")
    print("\nExtreme-temperature hours (zone-mean temperature):")
    print(ext.to_string())

    section("W3.2 HOURLY DECOMPOSITION BY ZONE AND YEAR")
    rows, fits = [], {}
    for (zone, year), g in df.groupby(["zone", "year"]):
        row, fit, cols = fit_zone_year(g)
        rows.append({"zone": zone, "year": year, **row})
        fits[(zone, year)] = (fit, cols)
    dec = pd.DataFrame(rows)
    show = ["year", "n_hours", "r2", "mean_load_mw", "base_mw", "base_share_pct",
            "cooling_avg_mw", "heating_avg_mw", "cool_slope_mw_per_c", "heat_slope_mw_per_c"]
    for zone in (TARGET, POOLED):
        print(f"\n{zone}: weather-insensitive base and average weather-driven load")
        print(dec.loc[dec["zone"] == zone, show].to_string(index=False))
    show = ["year", "n_hot_hours", "hot_uplift_mw", "hot_slope_mw_per_c", "hot_slope_lo",
            "hot_slope_hi", "n_freeze_hours", "freeze_uplift_mw", "freeze_slope_mw_per_c",
            "freeze_slope_lo", "freeze_slope_hi"]
    for zone in (TARGET, POOLED):
        print(f"\n{zone}: extreme-weather response (slopes with 95% CI; blank = fewer than "
              f"{MIN_EXTREME_HOURS} such hours)")
        print(dec.loc[dec["zone"] == zone, show].to_string(index=False, na_rep=""))

    section("W3.3 WHAT GREW: BASE VS WEATHER RESPONSE")
    piv = dec.set_index(["zone", "year"])
    rows = []
    for zone in [TARGET, POOLED] + PEERS:
        a = piv.loc[(zone, BASE_YEAR)]
        for year in (LAST_FULL_YEAR, max(YEARS)):
            b = piv.loc[(zone, year)]
            rows.append({
                "zone": zone, "from_year": BASE_YEAR, "to_year": year,
                "mean_load_change_mw": b["mean_load_mw"] - a["mean_load_mw"],
                "base_change_mw": b["base_mw"] - a["base_mw"],
                "base_change_pct": (b["base_mw"] / a["base_mw"] - 1) * 100,
                "cooling_avg_change_mw": b["cooling_avg_mw"] - a["cooling_avg_mw"],
                "heating_avg_change_mw": b["heating_avg_mw"] - a["heating_avg_mw"],
                "cool_slope_change_pct": (b["cool_slope_mw_per_c"] / a["cool_slope_mw_per_c"] - 1) * 100,
                "heat_slope_change_pct": (b["heat_slope_mw_per_c"] / a["heat_slope_mw_per_c"] - 1) * 100,
            })
    growth = pd.DataFrame(rows)
    growth["base_share_of_load_change_pct"] = (growth["base_change_mw"]
                                               / growth["mean_load_change_mw"] * 100)
    print(growth.to_string(index=False))
    d = piv.loc[TARGET]
    for name in ("cool_slope", "heat_slope"):
        a, b = d.loc[BASE_YEAR], d.loc[LAST_FULL_YEAR]
        se = np.hypot((a[f"{name}_hi"] - a[f"{name}_lo"]) / 3.92, (b[f"{name}_hi"] - b[f"{name}_lo"]) / 3.92)
        diff = b[f"{name}_mw_per_c"] - a[f"{name}_mw_per_c"]
        print(f"DOM {name} {BASE_YEAR} -> {LAST_FULL_YEAR}: {a[f'{name}_mw_per_c']:.0f} -> "
              f"{b[f'{name}_mw_per_c']:.0f} MW per C; change {diff:+.0f} "
              f"(95% CI {diff - 1.96 * se:+.0f} to {diff + 1.96 * se:+.0f})")

    section("W3.4 PEAK PERCENTILES AND PEAK-TO-MEDIAN RATIO (measured)")
    pk = pd.DataFrame([{"zone": z, "year": y, **peak_stats(g["demand_mw"])}
                       for (z, y), g in df.groupby(["zone", "year"])])
    show = ["year", "hours", "median_mw", "p99_mw", "p99_9_mw", "max_mw", "p99_to_median",
            "p99_9_to_median", "max_to_median", "load_factor_mean_over_max"]
    pd.set_option("display.float_format", lambda v: f"{v:,.3f}")
    for zone in (TARGET, POOLED):
        print(f"\n{zone}:")
        print(pk.loc[pk["zone"] == zone, show].to_string(index=False))
    print(f"\nNote: {max(YEARS)} is a partial year (data end "
          f"{df['local_start'].max():%d %b %Y}); late-December hours are missing.")

    rng = np.random.default_rng(SEED)
    boot = []
    for zone in (TARGET, POOLED):
        a = df[(df["zone"] == zone) & (df["year"] == BASE_YEAR)]
        b = df[(df["zone"] == zone) & (df["year"] == LAST_FULL_YEAR)]
        for r in block_bootstrap_shift(a, b, rng):
            boot.append({"zone": zone, "from_year": BASE_YEAR, "to_year": LAST_FULL_YEAR, **r})
    boot = pd.DataFrame(boot)
    print(f"\nChange {BASE_YEAR} -> {LAST_FULL_YEAR} with 95% CI ({N_BOOT} resamples of "
          f"{BLOCK_DAYS}-day blocks):")
    print(boot.to_string(index=False))

    section("W3.5 WEATHER-NORMALISED PEAKS (modeled)")
    # each year's fitted model run over the same seven weather years, 2019-2025
    weather = df[df["year"].between(BASE_YEAR, LAST_FULL_YEAR)]
    rows = []
    for zone in (TARGET, POOLED):
        w = weather[weather["zone"] == zone].reset_index(drop=True)
        for year in YEARS:
            fit, cols = fits[(zone, year)]
            X = thermal_terms(w["temp_c"], w["temp_24h"])
            X["drift"] = 0.0
            X = pd.concat([X, profile_dummies(w["local_start"])], axis=1).reindex(columns=cols,
                                                                                  fill_value=0.0)
            pred = pd.Series(X.values @ fit.params.values)
            # put back that year's model error so the tails are not understated
            sim = pred + np.random.default_rng(SEED).choice(fit.resid.values, len(pred))
            s = peak_stats(sim)
            rows.append({"zone": zone, "model_year": year, "weather_years": "2019-2025",
                         **{k: s[k] for k in ("median_mw", "p99_mw", "p99_9_mw",
                                              "p99_9_to_median")}})
    norm = pd.DataFrame(rows)
    print(norm.to_string(index=False))
    n = norm.set_index(["zone", "model_year"])
    for zone in (TARGET, POOLED):
        a, b = n.loc[(zone, BASE_YEAR)], n.loc[(zone, LAST_FULL_YEAR)]
        print(f"{zone} {BASE_YEAR} -> {LAST_FULL_YEAR} on identical weather: median "
              f"{b['median_mw'] - a['median_mw']:+,.0f} MW, P99 {b['p99_mw'] - a['p99_mw']:+,.0f} MW, "
              f"P99.9 {b['p99_9_mw'] - a['p99_9_mw']:+,.0f} MW, P99.9/median "
              f"{a['p99_9_to_median']:.3f} -> {b['p99_9_to_median']:.3f}")

    save(con, "c_thermal_decomposition", dec)
    save(con, "c_thermal_growth_split", growth)
    save(con, "c_peak_percentiles", pk)
    save(con, "c_peak_shift_bootstrap", boot)
    save(con, "c_peak_weather_normalised", norm)
    con.close()
    print("\nSaved c_* tables to DuckDB and data/c_*.csv")
