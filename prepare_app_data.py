"""Export compact Parquet files for the Streamlit app into data/app/.

Reads data/voltshadow.duckdb read-only. Downloads nothing. Every table is either a
straight copy of a pipeline table (trimmed to the columns the app shows) or a simple
aggregate of one, and the aggregates are checked against the pipeline's own results.

    python prepare_app_data.py
"""
import json
import shutil
import sys
from pathlib import Path

import duckdb
import geopandas as gpd
import numpy as np
import pandas as pd
from shapely import wkt

import flex_model as fm
from mission3_optimizer import TRANSMISSION_KV, UTM, nearest_site, substation_sites, table_gdf

ROOT = Path(__file__).parent
DB = ROOT / "data" / "voltshadow.duckdb"
APP = ROOT / "data" / "app"
BUILD = ROOT / "data" / ".app_build"      # files are built here, then swapped in
SIZE_BUDGET_MB = 15

ZONE = "DOM"
PEERS = ["BC", "PEP", "PL", "AE"]
SIM_YEARS = (2025, 2026)
NIGHT_HOURS_ENDING = (3, 4, 5)          # 02:00-05:00 local, as in Mission 2B
SHOULDER_MONTHS = (4, 5, 10)
ON_PARCEL_M = 30                        # "on the parcel" tolerance, as in Mission 2A
NOT_LOAD_ZONES = ("OVEC", "PJM")          # price nodes in the EIA file that are not load zones
FRONTIER_GW = [round(0.5 + 0.1 * i, 1) for i in range(36)]      # 0.5 ... 4.0 GW, the app slider stops
FRONTIER_K = [0, 20, 50, 100, 150]

# pipeline tables copied as they are (output name -> SQL)
COPIES = {
    # facility audit
    "mw_envelope": "SELECT * FROM a_mw_envelope",
    "substation_siting_test": "SELECT * FROM a_substation_siting_test",
    "dc_structures_by_year": "SELECT * FROM a_dc_structures_by_year",
    "floor_area_ratio": "SELECT * FROM c_floor_area_ratio",
    "osm_it_power": "SELECT * FROM c_osm_it_power",
    "it_capacity_envelope_local": "SELECT * FROM c_it_capacity_envelope_local",
    "buildout_vs_baseload": "SELECT * FROM c_buildout_vs_baseload",
    # grid load
    "night_baseload_filtered": "SELECT * FROM b_night_mild_baseload_by_year ORDER BY zone, year",
    "dom_excess_vs_peers": "SELECT * FROM b_dom_excess_vs_peers ORDER BY year",
    "zone_night_growth": "SELECT * FROM b_pjm_zone_night_growth ORDER BY change_mw DESC",
    # retail attribution
    "utility_sector_year": "SELECT * FROM c_utility_sector_year ORDER BY entity, sector, year",
    "utility_sector_growth": "SELECT * FROM c_utility_sector_growth",
    "utility_nonresidential_growth": "SELECT * FROM c_utility_nonresidential_growth",
    "retail_vs_zone_reconciliation": "SELECT * FROM c_retail_vs_zone_load_reconciliation",
    "virginia_utilities_commercial_growth": "SELECT * FROM c_virginia_utilities_commercial_growth",
    "state_sector_monthly": ("SELECT month_start, state, data_status, res_mwh, com_mwh, ind_mwh "
                             "FROM c_state_sector_monthly ORDER BY state, month_start"),
    "state_sector_trend_test": "SELECT * FROM c_state_sector_trend_test",
    "state_retail_prices": "SELECT * FROM c_state_retail_prices ORDER BY state, year",
    # thermal and peaks
    "thermal_decomposition": "SELECT * FROM c_thermal_decomposition ORDER BY zone, year",
    "thermal_growth_split": "SELECT * FROM c_thermal_growth_split",
    "peak_percentiles": "SELECT * FROM c_peak_percentiles ORDER BY zone, year",
    "peak_shift_bootstrap": "SELECT * FROM c_peak_shift_bootstrap",
    "peak_weather_normalised": "SELECT * FROM c_peak_weather_normalised",
    # prices and capacity
    "lmp_daily": ("SELECT zone, CAST(local_date AS DATE) AS local_date, CAST(lmp AS FLOAT) AS lmp, "
                  "CAST(congestion AS FLOAT) AS congestion, CAST(energy AS FLOAT) AS energy "
                  "FROM c_da_lmp_daily WHERE zone NOT IN ('OVEC', 'PJM') ORDER BY zone, local_date"),
    "congestion_did": "SELECT * FROM c_congestion_did",
    "congestion_placebo_zones": "SELECT * FROM c_congestion_placebo_zones ORDER BY rank_of_20",
    "lmp_annual_dom_vs_peers": "SELECT * FROM c_lmp_annual_dom_vs_peers ORDER BY year",
    "dom_congestion_load_weighted": "SELECT * FROM c_dom_congestion_load_weighted ORDER BY year",
    "lmp_coverage": "SELECT * FROM c_lmp_coverage ORDER BY year",
    "capacity_price_dom_vs_rto": "SELECT * FROM c_capacity_price_dom_vs_rto ORDER BY delivery_year",
    "rpm_bra_zonal": "SELECT * FROM c_rpm_bra_zonal ORDER BY delivery_year, zone",
    # peak flexibility (Mission 3 results, for cross-checks and static tables)
    "peak_shaving_tradeoff": "SELECT * FROM c_peak_shaving_tradeoff",
    "curtailment_as_needed": "SELECT * FROM c_curtailment_as_needed",
    "curtailment_headroom": "SELECT * FROM c_curtailment_headroom",
    "curtailment_top_k": "SELECT * FROM c_curtailment_top_k",
    "peak_top_hours_2025": "SELECT * FROM c_peak_top_hours_2025",
    "peak_threshold_check_next_year": "SELECT * FROM c_peak_threshold_check_next_year",
}


def write(name, df):
    df = pd.DataFrame(df)
    path = BUILD / f"{name}.parquet"
    df.to_parquet(path, compression="zstd", compression_level=19, index=False)
    return {"table": name, "rows": len(df), "columns": df.shape[1], "bytes": path.stat().st_size}


# ------------------------------------------------------------------ facility tables
def facility_tables(con):
    out = {}
    epa = con.execute("""
        SELECT AIRName AS name, SourceID AS source_id, AIRStreet AS street, AIRCity AS city,
               AIRNAICS AS naics, AIRStatus AS status, lat AS epa_lat, lon AS epa_lon,
               has_518210, has_it_telecom_naics, has_real_estate_naics, operating, on_deq_dc_list,
               CAST(deq_registration_no AS BIGINT) AS deq_registration_no, dc_tier,
               best_lat, best_lon, coord_source, dist_county_dc_parcel_m
        FROM a_epa_permits""").df()
    out["epa_permits"] = epa

    deq = con.execute("""
        SELECT d.Site_Name AS site_name, d.Registration_No AS registration_no,
               d.Operational_Status AS status, d.Latitude AS deq_lat, d.Longitude AS deq_lon,
               e.lat AS epa_lat, e.lon AS epa_lon, e.AIRNAICS AS epa_naics, e.has_518210,
               d.match_basis, d.epa_deq_offset_m
        FROM a_deq_data_centers d
        JOIN a_epa_permits e ON e.deq_registration_no = d.Registration_No
        ORDER BY d.Site_Name""").df()
    assert len(deq) == 72 and deq["registration_no"].is_unique
    out["deq_sites"] = deq

    # substations: one point per OSM polygon
    subs = table_gdf(con, "a_osm_substations")
    cen = subs.geometry.centroid.to_crs(4326)
    out["substations"] = pd.DataFrame(subs.drop(columns="geometry")).assign(lon=cen.x.round(6), lat=cen.y.round(6))

    # substation sites (merged polygons) carry the cluster table's site_id
    _, sites = substation_sites(con)
    clusters = con.execute("SELECT * FROM c_substation_clusters ORDER BY priority_rank").df()
    site_cen = sites.set_index("site_id").geometry.centroid.to_crs(4326)
    check = sites.set_index("site_id")["name"].reindex(clusters["site_id"]).to_numpy()
    assert (check == clusters["name"].to_numpy()).all(), "substation site ids no longer match the cluster table"
    clusters["lon"] = site_cen.x.reindex(clusters["site_id"]).round(6).to_numpy()
    clusters["lat"] = site_cen.y.reindex(clusters["site_id"]).round(6).to_numpy()
    out["substation_clusters"] = clusters

    # parcels: attributes, centroid, assigned site, and outline vertices for the map
    parcels = nearest_site(table_gdf(con, "a_county_dc_parcels"), sites)
    counts = parcels.groupby("site_id").size().reindex(clusters["site_id"]).to_numpy()
    assert (counts == clusters["dc_parcels"].to_numpy()).all(), "parcel assignment differs from Mission 3"
    # does each coordinate of a state-confirmed site fall on a county data center parcel?
    # Same 30 m tolerance as Mission 2A, which reported 61 of 72 (state) and 35 of 72 (EPA).
    for src in ("deq", "epa"):
        pts = gpd.points_from_xy(deq[f"{src}_lon"], deq[f"{src}_lat"], crs=4326).to_crs(UTM)
        dist = np.array([parcels.geometry.distance(pt).min() for pt in pts])
        deq[f"{src}_to_dc_parcel_m"] = dist.round()
        deq[f"{src}_on_dc_parcel"] = dist <= ON_PARCEL_M
    got = (int(deq["deq_on_dc_parcel"].sum()), int(deq["epa_on_dc_parcel"].sum()))
    assert got == (61, 35), got
    pc = parcels.geometry.representative_point().to_crs(4326)
    p = pd.DataFrame({
        "pin": parcels["LU_PIN"], "acres": parcels["acres"].round(2), "n_structures": parcels["n_structures"],
        "first_year_built": parcels["first_year_built"], "last_year_built": parcels["last_year_built"],
        "dist_nearest_dc_permit_m": parcels["dist_nearest_dc_permit_m"].round(0),
        "site_id": parcels["site_id"], "dist_site_m": parcels["dist_site_m"].round(0),
        "lon": pc.x.round(6), "lat": pc.y.round(6)})
    p["site_name"] = p["site_id"].map(clusters.set_index("site_id")["name"])
    out["dc_parcels"] = p.reset_index(drop=True)

    rows = []
    simple = parcels.set_index("LU_PIN").geometry.simplify(2.0).to_crs(4326)   # 2 m tolerance
    for pin, geom in simple.items():
        for part, poly in enumerate(getattr(geom, "geoms", [geom])):
            xs, ys = poly.exterior.coords.xy
            rows += [{"pin": pin, "part": part, "seq": i, "lon": round(x, 6), "lat": round(y, 6)}
                     for i, (x, y) in enumerate(zip(xs, ys))]
    out["dc_parcel_vertices"] = pd.DataFrame(rows)

    b = con.execute("""SELECT geometry, YEAR_BUILT AS year_built, BUILT_STATUS AS built_status,
                              SQUARE_FEET AS square_feet, gfa_m2 FROM c_county_dc_buildings""").df()
    pts = b["geometry"].apply(wkt.loads)
    out["county_dc_buildings"] = b.drop(columns="geometry").assign(
        lon=[round(g.x, 6) for g in pts], lat=[round(g.y, 6) for g in pts])
    return out


# ------------------------------------------------------------------ grid tables
def night_tables(con):
    where = (f"hour(local_hour_end) IN {NIGHT_HOURS_ENDING} AND demand_mw IS NOT NULL AND NOT is_suspect")
    year = con.execute(f"""
        SELECT zone, year(local_hour_end) AS year, avg(demand_mw) AS mean_mw, count(*) AS n_hours
        FROM b_pjm_zone_load_hourly
        WHERE {where} AND month(local_hour_end) IN {SHOULDER_MONTHS}
        GROUP BY 1, 2 ORDER BY 1, 2""").df()
    # must reproduce Mission 2B's 20-zone table
    ref = con.execute("SELECT zone, mw_2019, mw_2025 FROM b_pjm_zone_night_growth").df().set_index("zone")
    piv = year.pivot(index="zone", columns="year", values="mean_mw").round()
    assert (piv.loc[ref.index, 2019] == ref["mw_2019"]).all() and (piv.loc[ref.index, 2025] == ref["mw_2025"]).all()
    assert year["zone"].nunique() == 20

    month = con.execute(f"""
        SELECT zone, CAST(date_trunc('month', local_hour_end) AS DATE) AS month_start,
               avg(demand_mw) AS mean_mw, count(*) AS n_hours
        FROM b_pjm_zone_load_hourly WHERE {where}
        GROUP BY 1, 2 ORDER BY 1, 2""").df()
    return {"zone_night_shoulder_year": year, "zone_night_monthly": month}


def congestion_monthly(con):
    """Monthly congestion gaps, built exactly as the Mission 3 placebo test builds them."""
    daily = con.execute(f"SELECT zone, local_date, congestion FROM c_da_lmp_daily "
                        f"WHERE zone NOT IN {NOT_LOAD_ZONES}").df()
    wide = daily.pivot(index="local_date", columns="zone", values="congestion").dropna()
    assert wide.shape[1] == 20
    monthly = wide.groupby(wide.index.to_period("M")).mean()
    days = wide.groupby(wide.index.to_period("M")).size()
    gaps = pd.DataFrame({z: monthly[z] - monthly.drop(columns=z).mean(axis=1) for z in monthly.columns})
    t = np.arange(len(monthly)) / 12
    slopes = {z: np.polyfit(t, gaps[z].to_numpy(), 1)[0] for z in gaps.columns}
    ref = con.execute("SELECT zone, trend_usd_mwh_per_year FROM c_congestion_placebo_zones").df()
    assert np.allclose([slopes[z] for z in ref["zone"]], ref["trend_usd_mwh_per_year"], atol=1e-9)

    long = gaps.stack().rename("gap_vs_other_19").reset_index()
    long.columns = ["month", "zone", "gap_vs_other_19"]
    long["month_start"] = long["month"].dt.to_timestamp()
    spread = pd.DataFrame({
        "month_start": monthly.index.to_timestamp(), "complete_days": days.to_numpy(),
        "dom_congestion": monthly[ZONE].to_numpy(),
        "peers4_congestion": monthly[PEERS].mean(axis=1).to_numpy(),
        "other19_congestion": monthly.drop(columns=ZONE).mean(axis=1).to_numpy()})
    spread["dom_minus_peers4"] = spread["dom_congestion"] - spread["peers4_congestion"]
    spread["dom_minus_other19"] = spread["dom_congestion"] - spread["other19_congestion"]
    return {"congestion_gap_monthly": long[["month_start", "zone", "gap_vs_other_19"]],
            "congestion_spread_monthly": spread}


def dom_hourly(con):
    df = con.execute(f"""
        SELECT l.local_hour_end - INTERVAL 1 HOUR AS local_start, l.utc_hour_end,
               CAST(l.demand_mw AS INTEGER) AS demand_mw, CAST(w.temp_c AS FLOAT) AS temp_c
        FROM b_pjm_zone_load_hourly l
        LEFT JOIN b_zone_weather_hourly w
          ON w.zone = l.zone AND w.utc_hour_start = l.utc_hour_end - INTERVAL 1 HOUR
        WHERE l.zone = '{ZONE}' AND NOT l.is_suspect AND l.demand_mw IS NOT NULL
          AND year(l.local_hour_end - INTERVAL 1 HOUR) IN {SIM_YEARS}
        ORDER BY l.utc_hour_end""").df()
    df["year"] = df["local_start"].dt.year.astype("int16")
    first = df.groupby("year")["utc_hour_end"].transform("min")
    df["hour_index"] = ((df["utc_hour_end"] - first) / pd.Timedelta(hours=1)).round().astype("int32")
    assert df["demand_mw"].notna().all()
    return df[["year", "hour_index", "local_start", "demand_mw", "temp_c"]]


def bess_frontier(hourly, con):
    """Battery size on a grid of added load x curtailment hours, from the same solver the app uses."""
    prof = hourly[hourly["year"] == SIM_YEARS[0]]
    load, clock = prof["demand_mw"].to_numpy(float), prof["hour_index"].to_numpy()
    limit = load.max()
    rows = []
    for gw in FRONTIER_GW:
        g = gw * 1000
        base = fm.exceedance_summary(load, clock, g, limit)
        for k in FRONTIER_K:
            r = fm.solve(load, g, limit, k=k)
            assert r["feasible"]
            rows.append({"growth_gw": gw, "top_k_hours": k, "bess_mw": r["bess_mw"], "bess_gwh": r["bess_gwh"],
                         "discharge_hours": r["discharge_hours"], "shed_gwh": r["shed_gwh"],
                         "shed_hours": r["shed_hours"], **base})
        if round(gw * 10) % 5 == 0:
            print(f"  +{gw:.1f} GW: " + ", ".join(
                f"K={row['top_k_hours']}: {row['bess_gwh']:.1f} GWh" for row in rows[-len(FRONTIER_K):]))
    out = pd.DataFrame(rows)

    # the solver must reproduce the Mission 3 table (which used its own copy of the programme)
    ref = con.execute("""SELECT growth_mw, top_k_hours, bess_mw FROM c_peak_shaving_tradeoff
                         WHERE max_curtail_pct_of_block IN (0, 100)""").df()
    for _, row in ref.iterrows():
        got = fm.solve(load, row["growth_mw"], limit, k=int(row["top_k_hours"]))["bess_mw"]
        assert abs(got - row["bess_mw"]) < 1.0, (row.to_dict(), got)
    print(f"  solver reproduces all {len(ref)} comparable Mission 3 results within 1 MW")
    return out


def main():
    shutil.rmtree(BUILD, ignore_errors=True)
    BUILD.mkdir(parents=True)
    con = duckdb.connect(str(DB), read_only=True)
    manifest = []

    print("Copying pipeline tables ...")
    for name, sql in COPIES.items():
        manifest.append(write(name, con.execute(sql).df()))
    print("Facility and map tables ...")
    for name, df in facility_tables(con).items():
        manifest.append(write(name, df))
    print("Night baseload for all 20 zones ...")
    for name, df in night_tables(con).items():
        manifest.append(write(name, df))
    print("Monthly congestion gaps ...")
    for name, df in congestion_monthly(con).items():
        manifest.append(write(name, df))
    print("Dominion hourly load and temperature ...")
    hourly = dom_hourly(con)
    manifest.append(write("dom_hourly", hourly))
    print(hourly.groupby("year").agg(rows=("demand_mw", "size"), first=("local_start", "min"),
                                     last=("local_start", "max"), max_mw=("demand_mw", "max"),
                                     temp_rows=("temp_c", "count")).to_string())
    print("Battery frontier (linear programmes) ...")
    manifest.append(write("bess_frontier", bess_frontier(hourly, con)))
    con.close()

    m = pd.DataFrame(manifest).sort_values("bytes", ascending=False)
    total = m["bytes"].sum() / 1e6
    assert total < SIZE_BUDGET_MB, f"data/app would be {total:.1f} MB"
    # every check has passed: replace the previous export in one step
    APP.mkdir(parents=True, exist_ok=True)
    for old in APP.glob("*.parquet"):
        old.unlink()
    for f in BUILD.glob("*.parquet"):
        f.replace(APP / f.name)
    BUILD.rmdir()
    m.to_csv(APP / "MANIFEST.csv", index=False)
    print(f"\n{len(m)} Parquet files in {APP.relative_to(ROOT)}/, {total:.2f} MB in total "
          f"(budget {SIZE_BUDGET_MB} MB). Largest:")
    print(m.head(8).to_string(index=False))
    (APP / "MANIFEST.json").write_text(json.dumps(
        {"source": "data/voltshadow.duckdb (read-only)", "files": len(m), "total_bytes": int(m["bytes"].sum())},
        indent=2) + "\n")

    print("\nFile sizes in data/ (GitHub rejects files over 100 MB):")
    for f in sorted((ROOT / "data").glob("*"), key=lambda f: -f.stat().st_size if f.is_file() else 0)[:4]:
        if f.is_file():
            print(f"  {f.stat().st_size / 1e6:8.1f} MB  {f.relative_to(ROOT)}")
    raw_files = [f for f in (ROOT / "data" / "raw").rglob("*") if f.is_file()]
    raw = sum(f.stat().st_size for f in raw_files)
    print(f"  {raw / 1e6:8.1f} MB  data/raw/ in {len(raw_files)} files (not tracked), "
          f"largest {max(f.stat().st_size for f in raw_files) / 1e6:.1f} MB")
    big = [f for f in ROOT.rglob("*") if f.is_file() and ".venv" not in f.parts and f.stat().st_size >= 90e6]
    print(f"  files of 90 MB or more outside .venv: {[str(f.relative_to(ROOT)) for f in big] or 'none'}")


if __name__ == "__main__":
    sys.exit(main())
