"""VoltShadow Mission 3, workstream 4: peak-flexibility and substation BESS screening.

(a) System level. A flat block of new load (1, 2, 3.8 GW) is added to the Dominion
    zone's measured 2025 hourly load. The script finds what it takes to keep the zone
    at or below its historical peak:
      * curtailing the new load only in the hours that would exceed the peak
        (the "curtailment-enabled headroom" method of Norris et al. 2025, Duke
        Nicholas Institute, "Rethinking Load Growth"),
      * the smallest 4-hour battery (85% round-trip efficiency), by linear programme,
      * combinations: battery plus curtailment limited to the top K load hours.
(b) Local level. The Loudoun data center parcels, footprints and land layers are
    attached to the nearest transmission substation (>= 115 kV) and ranked.

The load profile is measured. Everything computed from it here is a model result.
"""
import sys

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.optimize import brentq, linprog
from scipy.sparse import coo_matrix, csr_matrix, hstack, identity, vstack
from shapely import wkt
from shapely.geometry import shape

import sources as S
from util import connect, save, section

# ---- (a) system level
ZONE = "DOM"
PROFILE_YEAR = 2025
GROWTH_MW = [1000, 2000, 3800]
BESS_GROWTH_MW = [500, 1000, 1500, 2000, 3000, 3800]
TOP_K = [20, 50, 100]
CURTAIL_DEPTH = [0.25, 0.50, 1.00]          # largest share of the new load that may be shed
CURTAIL_RATES = [0.0025, 0.005, 0.01, 0.05]  # the four rates used by Norris et al.
BESS_HOURS = 4.0
ROUND_TRIP = 0.85
WARM_MONTHS = [5, 6, 7, 8, 9]               # own season split for the seasonal-threshold variant

# ---- (b) local level
UTM = 32618
TRANSMISSION_KV = 115
SITE_MERGE_M = 100                          # OSM substation polygons closer than this are one site
LAND_RADIUS_M = 1500                        # vacant land is counted within this distance of a site
GAP_PERMIT_M = 500                          # Mission 2A rule: no data center air permit within 500 m
MIN_FOOTPRINT_M2 = 1000
DENSITY_KW_M2 = {"low": 1.11, "central": 1.56, "high": 2.14}   # Guidi et al. 2026, per m2 footprint
SQFT_M2 = 0.09290304
ACRE_M2 = 4046.8564224


# =========================================================================
# (a) system-level peak shaving
# =========================================================================
def load_profile(con):
    hist = con.execute(f"""
        SELECT local_hour_end - INTERVAL 1 HOUR AS local_start, utc_hour_end, demand_mw
        FROM b_pjm_zone_load_hourly
        WHERE zone = '{ZONE}' AND NOT is_suspect AND demand_mw IS NOT NULL
        ORDER BY utc_hour_end""").df()
    hist["year"] = hist["local_start"].dt.year
    hist["warm"] = hist["local_start"].dt.month.isin(WARM_MONTHS)
    return hist


def curtail_as_needed(load, growth, threshold):
    """MW of the new block that must be shed each hour so load + block <= threshold."""
    return np.clip(load + growth - threshold, 0, growth)


def event_lengths(mask, utc):
    """Lengths (hours) of runs of consecutive True hours; a gap in the clock ends a run."""
    lengths, run = [], 0
    prev = None
    for m, t in zip(mask, utc):
        contiguous = prev is not None and (t - prev) == pd.Timedelta(hours=1)
        if m and run and contiguous:
            run += 1
        elif m:
            if run:
                lengths.append(run)
            run = 1
        elif run:
            lengths.append(run)
            run = 0
        prev = t
    if run:
        lengths.append(run)
    return np.array(lengths)


def curtailment_row(prof, growth, threshold, label):
    load = prof["demand_mw"].to_numpy()
    thr = threshold if np.ndim(threshold) else np.full(len(load), threshold)
    cut = curtail_as_needed(load, growth, thr)
    on = cut > 0
    ev = event_lengths(on, prof["utc_hour_end"])
    return {
        "threshold": label, "growth_mw": growth, "hours_curtailed": int(on.sum()),
        "days_with_curtailment": int(prof.loc[on, "local_start"].dt.date.nunique()),
        "energy_curtailed_gwh": cut.sum() / 1000,
        "curtailment_rate_pct": 100 * cut.sum() / (growth * len(load)),
        "max_cut_mw": cut.max(), "mean_cut_pct_of_block_when_on": 100 * cut[on].mean() / growth if on.any() else 0,
        "pct_curtailed_hours_keeping_half": 100 * (cut[on] <= growth / 2).mean() if on.any() else np.nan,
        "events": len(ev), "mean_event_h": ev.mean() if len(ev) else 0, "longest_event_h": ev.max() if len(ev) else 0,
        "winter_share_of_hours_pct": 100 * (~prof.loc[on, "warm"]).mean() if on.any() else np.nan,
    }


def headroom_at_rate(load, threshold, rate):
    """Largest flat block whose as-needed curtailment stays at `rate` of its annual energy."""
    f = lambda g: curtail_as_needed(load, g, threshold).sum() / (g * len(load)) - rate
    return brentq(f, 1.0, 60000.0)


def min_bess(load, growth, threshold, top_idx=None, depth=0.0):
    """Smallest 4-hour battery (MW) keeping load + growth - curtailment + charge - discharge
    <= threshold in every hour. Curtailment is a free choice between 0 and depth x growth,
    but only in the hours listed in top_idx. State of charge is cyclic over the year.
    Variables: [P, charge(n), discharge(n), state(n), curtail(k)]."""
    n = len(load)
    k = 0 if top_idx is None else len(top_idx)
    eta = np.sqrt(ROUND_TRIP)
    iP, ic, id_, is_, iu = 0, 1, 1 + n, 1 + 2 * n, 1 + 3 * n
    nv = 1 + 3 * n + k
    eye = identity(n, format="csr")
    zero_col = csr_matrix((n, 1))
    ones_col = csr_matrix(np.ones((n, 1)))
    zk = csr_matrix((n, k))
    nxt = coo_matrix((np.ones(n), (np.arange(n), (np.arange(n) + 1) % n)), shape=(n, n)).tocsr()

    # state[t+1] - state[t] - eta*charge[t] + discharge[t]/eta = 0
    a_eq = hstack([zero_col, -eta * eye, eye / eta, nxt - eye, zk], format="csr")
    b_eq = np.zeros(n)

    sel = csr_matrix((n, k)) if k == 0 else coo_matrix(
        (np.ones(k), (np.asarray(top_idx), np.arange(k))), shape=(n, k)).tocsr()
    zn = csr_matrix((n, n))
    a_ub = vstack([
        hstack([zero_col, eye, -eye, zn, -sel]),               # net load <= threshold
        hstack([-ones_col, eye, zn, zn, zk]),                  # charge <= P
        hstack([-ones_col, zn, eye, zn, zk]),                  # discharge <= P
        hstack([-BESS_HOURS * ones_col, zn, zn, eye, zk]),     # state <= 4 h x P
    ], format="csr")
    b_ub = np.concatenate([threshold - load - growth, np.zeros(3 * n)])

    cost = np.zeros(nv)
    cost[iP] = 1.0
    cost[ic:is_] = 1e-8                                        # no pointless cycling
    cost[iu:] = 1e-6                                           # shed only what is needed
    bounds = [(0, None)] * (1 + 3 * n) + [(0, depth * growth)] * k
    res = linprog(cost, A_ub=a_ub, b_ub=b_ub, A_eq=a_eq, b_eq=b_eq, bounds=bounds, method="highs")
    if res.status != 0:
        return {"feasible": False, "bess_mw": np.nan, "bess_gwh": np.nan, "discharge_gwh": np.nan,
                "equivalent_full_cycles": np.nan, "days_discharging": np.nan,
                "curtailed_gwh": np.nan, "curtail_hours": np.nan}
    x = res.x
    p, dis, cut = x[iP], x[id_:is_], x[iu:]
    return {"feasible": True, "bess_mw": p, "bess_gwh": BESS_HOURS * p / 1000,
            "discharge_gwh": dis.sum() / 1000,
            "equivalent_full_cycles": dis.sum() / (BESS_HOURS * p * eta) if p > 1e-6 else 0.0,
            "discharge_hours": int((dis > 1e-3).sum()),
            "curtailed_gwh": cut.sum() / 1000, "curtail_hours": int((cut > 1e-3).sum())}


def system_level(con):
    section("(a) SYSTEM LEVEL - flat new load on the measured 2025 Dominion zone profile")
    hist = load_profile(con)
    prof = hist[hist["year"] == PROFILE_YEAR].reset_index(drop=True)
    load = prof["demand_mw"].to_numpy()
    upto = hist[hist["year"] <= PROFILE_YEAR]
    peak = upto["demand_mw"].max()
    peak_row = upto.loc[upto["demand_mw"].idxmax()]
    warm_peak = upto.loc[upto["warm"], "demand_mw"].max()
    cold_peak = upto.loc[~upto["warm"], "demand_mw"].max()
    seasonal = np.where(prof["warm"], warm_peak, cold_peak)
    print(f"profile: {len(prof):,} measured hours of {PROFILE_YEAR} "
          f"({8760 - len(prof)} hours missing in EIA-930, not filled)")
    print(f"history: {hist['local_start'].min()} -> {upto['local_start'].max()}")
    print(f"historical peak (single threshold): {peak:,.0f} MW at {peak_row['local_start']} local")
    print(f"seasonal thresholds: May-Sep {warm_peak:,.0f} MW, Oct-Apr {cold_peak:,.0f} MW")
    by_year = hist.groupby("year")["demand_mw"].max()
    print("annual maximum MW:", {int(y): int(v) for y, v in by_year.items()})

    # how the top of the 2025 load curve is shaped
    order = np.argsort(-load)
    ranked = load[order]
    shape_rows = []
    for k in [1, 10] + TOP_K + [200, 500, 1000]:
        idx = order[:k]
        shape_rows.append({
            "top_hours": k, "load_of_last_hour_mw": ranked[k - 1], "gap_to_peak_mw": peak - ranked[k - 1],
            "days_spanned": prof.loc[idx, "local_start"].dt.date.nunique(),
            "winter_share_pct": 100 * (~prof.loc[idx, "warm"]).mean()})
    top_shape = pd.DataFrame(shape_rows)
    print("\nTop of the 2025 load-duration curve (measured)")
    print(top_shape.round(1).to_string(index=False))
    save(con, "c_peak_top_hours_2025", top_shape)

    # --- Norris-style curtailment as needed
    rows = []
    for label, thr in (("single historical peak", peak), ("seasonal peaks", seasonal)):
        for g in GROWTH_MW:
            rows.append(curtailment_row(prof, g, thr, label))
    curt = pd.DataFrame(rows)
    print("\nCurtailment of the new block only when needed (Norris et al. method) - MODEL")
    print(curt.round(2).to_string(index=False))
    save(con, "c_curtailment_as_needed", curt)

    head = pd.DataFrame([{
        "threshold": label, "curtailment_rate_pct": 100 * r,
        "headroom_mw": headroom_at_rate(load, thr, r),
        "headroom_pct_of_peak": 100 * headroom_at_rate(load, thr, r) / peak}
        for label, thr in (("single historical peak", peak), ("seasonal peaks", seasonal))
        for r in CURTAIL_RATES])
    print("\nFlat load that fits under the peak at a given curtailment rate - MODEL")
    print(head.round(2).to_string(index=False))
    save(con, "c_curtailment_headroom", head)

    # --- curtailment restricted to the top K hours
    topk = []
    for g in GROWTH_MW:
        need = curtail_as_needed(load, g, peak)
        n_exc = int((need > 0).sum())
        for k in TOP_K:
            idx = order[:k]
            outside = np.delete(need, idx)
            topk.append({
                "growth_mw": g, "top_k_hours": k, "hours_over_peak": n_exc,
                "k_hours_sufficient": n_exc <= k,
                "mean_reduction_of_block_in_top_k_pct": 100 * need[idx].mean() / g,
                "max_reduction_of_block_pct": 100 * need[idx].max() / g,
                "energy_shed_in_top_k_gwh": need[idx].sum() / 1000,
                "hours_still_over_peak": int((outside > 0).sum()),
                "max_residual_mw": outside.max(), "residual_energy_gwh": outside.sum() / 1000,
                "largest_block_k_hours_can_absorb_mw": peak - ranked[k]})
    topk = pd.DataFrame(topk)
    print("\nCurtailment limited to the top K load hours (block shed as needed, up to 100%) - MODEL")
    print(topk.round(1).to_string(index=False))
    save(con, "c_curtailment_top_k", topk)

    # --- battery, alone and with top-K curtailment
    print("\nSolving linear programmes (HiGHS) ...")
    trade = []
    for g in BESS_GROWTH_MW:
        r = min_bess(load, g, peak)
        trade.append({"growth_mw": g, "top_k_hours": 0, "max_curtail_pct_of_block": 0, **r})
        print(f"  battery only, +{g:,} MW: {r['bess_mw']:,.0f} MW / {r['bess_gwh']:.1f} GWh")
    for g in GROWTH_MW:
        for k in TOP_K:
            for depth in CURTAIL_DEPTH:
                r = min_bess(load, g, peak, top_idx=order[:k], depth=depth)
                trade.append({"growth_mw": g, "top_k_hours": k,
                              "max_curtail_pct_of_block": int(100 * depth), **r})
    trade = pd.DataFrame(trade)
    trade["bess_mw_per_mw_growth"] = trade["bess_mw"] / trade["growth_mw"]
    print("\nMinimum 4-hour battery (85% round trip) to hold the historical peak - MODEL")
    print(trade.drop(columns="feasible").round(2).to_string(index=False))
    assert trade["feasible"].all()
    save(con, "c_peak_shaving_tradeoff", trade)

    pivot = trade[trade["growth_mw"].isin(GROWTH_MW)].pivot_table(
        index=["top_k_hours", "max_curtail_pct_of_block"], columns="growth_mw", values="bess_mw")
    print("\nTradeoff curve: battery MW needed (rows: curtailment allowed; columns: MW of new flat load)")
    print(pivot.round(0).to_string())

    # --- what the following year actually did (measured, partial year)
    nxt = hist[hist["year"] == PROFILE_YEAR + 1]
    if len(nxt):
        over = nxt[nxt["demand_mw"] > peak]
        check = pd.DataFrame([{
            "year": PROFILE_YEAR + 1, "hours_measured": len(nxt), "last_hour": nxt["local_start"].max(),
            "threshold_mw": peak, "hours_above_threshold": len(over),
            "days_above_threshold": over["local_start"].dt.date.nunique(),
            "max_mw": nxt["demand_mw"].max(), "max_excess_mw": nxt["demand_mw"].max() - peak,
            "energy_above_threshold_gwh": (over["demand_mw"] - peak).sum() / 1000,
            "dates": ", ".join(sorted({str(d) for d in over["local_start"].dt.date}))}])
        print(f"\nMeasured check: {PROFILE_YEAR + 1} hours above the {peak:,.0f} MW record")
        print(check.round(2).T.to_string(header=False))
        save(con, "c_peak_threshold_check_next_year", check)


# =========================================================================
# (b) substation clusters
# =========================================================================
def table_gdf(con, name, where=""):
    df = con.execute(f"SELECT * FROM {name} {where}").df()
    return gpd.GeoDataFrame(df, geometry=df["geometry"].apply(wkt.loads), crs=4326).to_crs(UTM)


def fc_gdf(fc):
    return gpd.GeoDataFrame([f["properties"] for f in fc["features"]],
                            geometry=[shape(f["geometry"]) for f in fc["features"]], crs=4326).to_crs(UTM)


def substation_sites(con):
    """Transmission substations from OSM; polygons within SITE_MERGE_M of each other form one site."""
    subs = table_gdf(con, "a_osm_substations", f"WHERE max_kv >= {TRANSMISSION_KV}")
    merged = gpd.GeoDataFrame(geometry=list(subs.buffer(SITE_MERGE_M / 2).union_all().geoms), crs=UTM)
    merged["site_id"] = range(len(merged))
    j = gpd.sjoin(subs, merged, predicate="within")
    assert len(j) == len(subs)
    sites = j.dissolve("site_id", aggfunc={
        "name": lambda s: " + ".join(sorted(set(s.dropna()))) or None,
        "operator": lambda s: " / ".join(sorted(set(s.dropna()))) or None,
        "max_kv": "max", "osm_id": "count"}).rename(columns={"osm_id": "osm_polygons"}).reset_index()
    sites["name"] = sites["name"].fillna("unnamed (OSM)")
    return subs, sites


def nearest_site(gdf, sites, max_m=None):
    j = gpd.sjoin_nearest(gdf, sites[["site_id", "geometry"]], distance_col="dist_site_m", max_distance=max_m)
    return j[~j.index.duplicated()].drop(columns="index_right")


def local_level(con):
    section("(b) LOCAL LEVEL - Loudoun data center land attached to the nearest >=115 kV substation")
    subs, sites = substation_sites(con)
    boundary = fc_gdf(S.loudoun_boundary()).geometry.union_all()
    sites["in_loudoun"] = sites.intersects(boundary)
    county = S.loudoun_county_substations()
    county_existing, county_proposed = fc_gdf(county["existing"]), fc_gdf(county["proposed"])
    sites["on_county_substation_parcel"] = sites.geometry.apply(
        lambda g: bool((county_existing.distance(g) <= 50).any()))
    sites["county_proposed_substations_nearby"] = sites.geometry.apply(
        lambda g: int((county_proposed.distance(g) <= LAND_RADIUS_M).sum()))
    print(f"OSM substation polygons >= {TRANSMISSION_KV} kV: {len(subs)} -> {len(sites)} sites after merging "
          f"polygons within {SITE_MERGE_M} m ({int(sites['in_loudoun'].sum())} inside Loudoun)")
    print(f"sites that sit on a county 'existing substation' parcel: {int(sites['on_county_substation_parcel'].sum())}"
          f" of {int(sites['in_loudoun'].sum())} inside the county")

    # --- data center parcels -> nearest site
    parcels = table_gdf(con, "a_county_dc_parcels")
    parcels = nearest_site(parcels, sites)
    parcels["is_gap"] = (parcels["dist_nearest_dc_permit_m"] > GAP_PERMIT_M) & (parcels["n_structures"] > 0)
    parcels["no_structure"] = parcels["n_structures"].fillna(0) == 0
    pin_site = parcels.set_index("LU_PIN")["site_id"]
    print(f"\ndata center parcels: {len(parcels)}; distance to assigned site: median "
          f"{parcels['dist_site_m'].median():.0f} m, p90 {parcels['dist_site_m'].quantile(.9):.0f} m, "
          f"max {parcels['dist_site_m'].max():.0f} m; sites with at least one parcel: {parcels['site_id'].nunique()}")

    # --- county building footprints on those parcels
    fp = con.execute("SELECT parcel_pin, area_m2 FROM a_county_dc_buildings").df()
    fp = fp[fp["area_m2"] >= MIN_FOOTPRINT_M2]
    fp["site_id"] = fp["parcel_pin"].map(pin_site)
    assert fp["site_id"].notna().all()
    fp["is_gap"] = fp["parcel_pin"].map(parcels.set_index("LU_PIN")["is_gap"])

    # --- county floor area (points): parcel's site when the point is on a DC parcel, else nearest
    bld = table_gdf(con, "c_county_dc_buildings")
    on = gpd.sjoin(bld, parcels[["LU_PIN", "geometry"]], predicate="within")
    on = on[~on.index.duplicated()]
    bld["site_id"] = on["LU_PIN"].map(pin_site).reindex(bld.index)
    rest = bld["site_id"].isna()
    bld.loc[rest, "site_id"] = nearest_site(bld[rest].drop(columns="site_id"), sites)["site_id"]
    print(f"county building records: {len(bld)} ({int((~rest).sum())} on a data center parcel, "
          f"{int(rest.sum())} assigned by their own location)")

    # --- OSM it_power tags (crowd-sourced)
    osm = table_gdf(con, "a_osm_dc_features", "WHERE it_power IS NOT NULL")
    tags = con.execute("SELECT osm_id, it_mw FROM c_osm_it_power").df()
    osm = nearest_site(osm.merge(tags, on="osm_id"), sites)

    # --- development pipeline (county dashboard parcels, status 'Proposed')
    pipe = fc_gdf(S.loudoun_dashboard_parcels())
    proposed = nearest_site(pipe[pipe["Category"] == "Proposed"], sites)
    print(f"pipeline parcels (county 'Proposed'): {len(proposed)}, {proposed['ProposedSFPerEntry'].sum() / 1e6:.1f} M sq ft; "
          f"distance to assigned site: median {proposed['dist_site_m'].median():.0f} m, "
          f"max {proposed['dist_site_m'].max():.0f} m")

    # --- vacant industrial land within LAND_RADIUS_M of its nearest site
    vac = fc_gdf(S.loudoun_vacant_industrial())
    vac["in_dc_pipeline"] = vac["LU_PIN"].isin(set(pipe["PIN"].astype(str)))
    vac["is_dc_parcel"] = vac["LU_PIN"].isin(set(parcels["LU_PIN"]))
    vac_near = nearest_site(vac, sites, max_m=LAND_RADIUS_M)
    print(f"vacant industrial parcels: {len(vac)} ({vac['LU_GIS_ACRE'].sum():,.0f} acres); within {LAND_RADIUS_M} m "
          f"of a site: {len(vac_near)} ({vac_near['LU_GIS_ACRE'].sum():,.0f} acres); of those already in the "
          f"data center pipeline: {int(vac_near['in_dc_pipeline'].sum())} "
          f"({vac_near.loc[vac_near['in_dc_pipeline'], 'LU_GIS_ACRE'].sum():,.0f} acres); "
          f"also classed as data center parcels: {int(vac_near['is_dc_parcel'].sum())}")
    free = vac_near[~vac_near["in_dc_pipeline"] & ~vac_near["is_dc_parcel"]]

    # --- assemble
    c = sites.drop(columns="geometry").set_index("site_id")
    c["dc_parcels"] = parcels.groupby("site_id").size()
    c["dc_parcel_acres"] = parcels.groupby("site_id")["acres"].sum()
    c["median_parcel_distance_m"] = parcels.groupby("site_id")["dist_site_m"].median()
    c["dc_parcel_acres_no_structure"] = parcels[parcels["no_structure"]].groupby("site_id")["acres"].sum()
    c["footprint_m2"] = fp.groupby("site_id")["area_m2"].sum()
    for k, d in DENSITY_KW_M2.items():
        c[f"est_mw_{k}"] = c["footprint_m2"] * d / 1000
    c["est_mw_per_parcel_acre"] = c["est_mw_central"] / c["dc_parcel_acres"]
    built = bld[bld["BUILT_STATUS"] == "BUILT"]
    c["county_gfa_built_m2"] = built.groupby("site_id")["gfa_m2"].sum()
    c["county_gfa_under_construction_m2"] = bld[bld["BUILT_STATUS"] != "BUILT"].groupby("site_id")["gfa_m2"].sum()
    c["osm_tagged_it_mw"] = osm.groupby("site_id")["it_mw"].sum()
    c["gap_parcels"] = parcels[parcels["is_gap"]].groupby("site_id").size()
    c["gap_parcel_acres"] = parcels[parcels["is_gap"]].groupby("site_id")["acres"].sum()
    c["gap_footprint_m2"] = fp[fp["is_gap"]].groupby("site_id")["area_m2"].sum()
    c["pipeline_parcels"] = proposed.groupby("site_id").size()
    c["pipeline_proposed_m2"] = proposed.groupby("site_id")["ProposedSFPerEntry"].sum() * SQFT_M2
    c["vacant_acres_entitled"] = free[free["LU_DISPLAY"] == "Vacant: Entitled"].groupby("site_id")["LU_GIS_ACRE"].sum()
    c["vacant_acres_unentitled"] = free[free["LU_DISPLAY"] == "Vacant: Unentitled"].groupby("site_id")["LU_GIS_ACRE"].sum()
    c["largest_vacant_parcel_acres"] = free.groupby("site_id")["LU_GIS_ACRE"].max()
    c = c.fillna({col: 0 for col in c.columns if col not in ("name", "operator", "median_parcel_distance_m")})
    c["vacant_acres"] = c["vacant_acres_entitled"] + c["vacant_acres_unentitled"]
    c = c[c["dc_parcels"] > 0].copy()

    # reconcile with Mission 2A totals
    total_fp = con.execute("SELECT max(footprint_m2) FROM a_mw_envelope WHERE footprint_source LIKE 'county%'").df().iloc[0, 0]
    assert abs(c["footprint_m2"].sum() - total_fp) < 1, (c["footprint_m2"].sum(), total_fp)
    assert c["dc_parcels"].sum() == len(parcels)
    print(f"\nclusters with data center parcels: {len(c)}; footprint total {c['footprint_m2'].sum() / 1e6:.3f} km2 "
          f"(= Mission 2A total), estimated nameplate {c['est_mw_low'].sum():,.0f} / "
          f"{c['est_mw_central'].sum():,.0f} / {c['est_mw_high'].sum():,.0f} MW")
    print(f"unpermitted-gap parcels: {int(c['gap_parcels'].sum())} on {int((c['gap_parcels'] > 0).sum())} clusters, "
          f"{c['gap_footprint_m2'].sum():,.0f} m2 of footprint")

    # screening score: equal-weight percentile ranks of estimated load and of vacant land
    c["rank_load"] = c["est_mw_central"].rank(ascending=False, method="min").astype(int)
    c["rank_land"] = c["vacant_acres"].rank(ascending=False, method="min").astype(int)
    c["load_pctile"] = c["est_mw_central"].rank(pct=True)
    c["land_pctile"] = c["vacant_acres"].rank(pct=True)
    c["priority_score"] = (c["load_pctile"] + c["land_pctile"]) / 2
    c = c.sort_values(["priority_score", "est_mw_central"], ascending=False).reset_index()
    c["priority_rank"] = range(1, len(c) + 1)
    save(con, "c_substation_clusters", c)

    share = c.sort_values("est_mw_central", ascending=False)["est_mw_central"].cumsum() / c["est_mw_central"].sum()
    print(f"concentration: top 5 clusters by estimated load hold {100 * share.iloc[4]:.0f}% of footprint-estimated MW, "
          f"top 10 hold {100 * share.iloc[9]:.0f}%")

    cols = ["priority_rank", "name", "max_kv", "dc_parcels", "dc_parcel_acres", "footprint_m2",
            "est_mw_low", "est_mw_central", "est_mw_high", "est_mw_per_parcel_acre", "osm_tagged_it_mw",
            "county_gfa_built_m2", "county_gfa_under_construction_m2", "pipeline_proposed_m2",
            "gap_parcels", "vacant_acres_entitled", "vacant_acres_unentitled", "largest_vacant_parcel_acres",
            "county_proposed_substations_nearby", "rank_load", "rank_land", "priority_score"]
    top = c.loc[:9, cols]
    print("\nGRID-RELIEF SITING PRIORITY TABLE (top 10; MW are footprint x benchmark = MODELED)")
    print(top.round({"dc_parcel_acres": 0, "footprint_m2": 0, "est_mw_low": 0, "est_mw_central": 0, "est_mw_high": 0,
                     "est_mw_per_parcel_acre": 2, "osm_tagged_it_mw": 0, "county_gfa_built_m2": 0,
                     "county_gfa_under_construction_m2": 0, "pipeline_proposed_m2": 0, "vacant_acres_entitled": 1,
                     "vacant_acres_unentitled": 1, "largest_vacant_parcel_acres": 1,
                     "priority_score": 3}).T.to_string(header=False))
    save(con, "c_grid_relief_priority", top)

    by_load = c.sort_values("est_mw_central", ascending=False).head(10)
    print("\nFor comparison: top 10 by estimated load alone")
    print(by_load[["name", "max_kv", "dc_parcels", "est_mw_central", "osm_tagged_it_mw", "vacant_acres",
                   "pipeline_proposed_m2", "priority_rank"]].round(0).to_string(index=False))

    gaps = c[c["gap_parcels"] > 0][["name", "gap_parcels", "gap_parcel_acres", "gap_footprint_m2", "priority_rank"]]
    print("\nClusters holding the unpermitted-gap parcels")
    print(gaps.round(0).to_string(index=False))


def main():
    con = connect()
    system_level(con)
    local_level(con)
    con.close()


if __name__ == "__main__":
    sys.exit(main())
