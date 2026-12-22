"""VoltShadow Mission 2B: top-down grid check in DuckDB.

Loads hourly metered demand for every PJM zone (EIA-930 sub-region files) and
hourly weather (Open-Meteo reanalysis) into data/voltshadow.duckdb, then
measures weather-neutral night-time baseload by year for the Dominion zone
(DOM) against neighbouring PJM zones.

"Weather-neutral night" = 02:00-05:00 Eastern, zone temperature 12-18 C, so
heating and cooling load are both near their minimum.
"""
import sys

import os

import duckdb
import pandas as pd
import requests

import sources as S

DB = S.OUT / "voltshadow.duckdb"

# EIA-930 sub-region codes -> PJM zone names
TARGET = "DOM"
PEERS = ["BC", "PEP", "PL", "AE"]
ZONE_NAMES = {"DOM": "Dominion (VA/NC)", "BC": "BGE (Baltimore)", "PEP": "PEPCO (DC/MD)",
              "PL": "PPL (PA)", "AE": "Atlantic City Electric (NJ)"}

# Weather points per zone. DOM spans most of Virginia, so three load centres are averaged.
STATIONS = {
    "DOM": {"ashburn_va": (39.04, -77.49), "richmond_va": (37.54, -77.44),
            "norfolk_va": (36.85, -76.29)},
    "BC": {"baltimore_md": (39.29, -76.61)},
    "PEP": {"washington_dc": (38.91, -77.04)},
    "PL": {"allentown_pa": (40.60, -75.47), "harrisburg_pa": (40.27, -76.88),
           "scranton_pa": (41.41, -75.66)},
    "AE": {"atlantic_city_nj": (39.36, -74.42)},
}
WEATHER_START = "2018-07-01"

NIGHT_HOURS_ENDING = (3, 4, 5)      # hour-ending 3,4,5 = 02:00-05:00 local
MILD_C = (12.0, 18.0)               # zone-average temperature band
STATION_C = (9.0, 21.0)             # every station in the zone must also be inside this
BASE_YEAR = 2019                    # first full year of EIA-930 sub-region data

PJM_API = "https://api.pjm.com/api/v1"
PJM_KEY_ENV = "PJM_API_KEY"         # same variable the gridstatus library reads


def section(title):
    print(f"\n{'=' * 78}\n{title}\n{'=' * 78}")


def ingest_load(con, refresh):
    """PJM rows of every EIA-930 sub-region file -> b_pjm_zone_load_hourly."""
    paths = S.eia930_subregion_files(refresh=refresh)
    con.execute("""
        CREATE OR REPLACE TABLE b_pjm_zone_load_hourly (
            zone VARCHAR, utc_hour_end TIMESTAMP, local_hour_end TIMESTAMP,
            demand_mw DOUBLE, source_file VARCHAR)""")
    for p in paths:
        con.execute("""
            INSERT INTO b_pjm_zone_load_hourly
            SELECT "Sub-Region",
                   strptime("UTC Time at End of Hour", '%m/%d/%Y %I:%M:%S %p'),
                   strptime("Local Time at End of Hour", '%m/%d/%Y %I:%M:%S %p'),
                   TRY_CAST(replace("Demand (MW)", ',', '') AS DOUBLE),
                   ?
            FROM read_csv(?, header=true, all_varchar=true)
            WHERE "Balancing Authority" = 'PJM'""", [p.name, str(p)])
    # Guard against date mis-parsing: every file's rows must fall inside the half-year
    # named in its file name, and nothing may be dated in the future.
    bad = con.execute("""
        SELECT source_file, min(local_hour_end), max(local_hour_end)
        FROM b_pjm_zone_load_hourly
        GROUP BY 1
        HAVING year(min(local_hour_end)) <> CAST(regexp_extract(source_file, '(\\d{4})', 1) AS INT)
            OR (source_file LIKE '%Jan_Jun%' AND max(local_hour_end) > make_timestamp(
                    CAST(regexp_extract(source_file, '(\\d{4})', 1) AS INT), 7, 1, 0, 0, 0))
            OR (source_file LIKE '%Jul_Dec%' AND month(min(local_hour_end)) < 7)
            OR max(utc_hour_end) > now()::TIMESTAMP + INTERVAL 1 DAY""").fetchall()
    assert not bad, f"EIA-930 dates outside the period named by the file: {bad}"
    # Flag non-physical values only: zero/negative, or >4x / <0.2x the zone's median that
    # year. Real peaks reach ~2.7x the median (JC, AE summer), so they are not touched.
    con.execute("""
        CREATE OR REPLACE TABLE b_pjm_zone_load_hourly AS
        WITH med AS (
            SELECT zone, year(local_hour_end) y, median(demand_mw) med
            FROM b_pjm_zone_load_hourly WHERE demand_mw > 0 GROUP BY 1, 2)
        SELECT l.*,
               (l.demand_mw IS NOT NULL
                AND (l.demand_mw <= 0 OR l.demand_mw < 0.2 * m.med
                     OR l.demand_mw > 4 * m.med)) AS is_suspect
        FROM b_pjm_zone_load_hourly l
        LEFT JOIN med m ON m.zone = l.zone AND m.y = year(l.local_hour_end)""")
    return len(paths)


def ingest_weather(con, end_date, refresh):
    """Hourly temperature/humidity for each station -> b_weather_hourly."""
    frames = []
    for zone, pts in STATIONS.items():
        for name, (lat, lon) in pts.items():
            df = S.open_meteo_hourly(name, lat, lon, WEATHER_START, end_date, refresh)
            df["zone"] = zone
            frames.append(df)
    weather = pd.concat(frames, ignore_index=True)
    con.register("_w", weather)
    con.execute("CREATE OR REPLACE TABLE b_weather_hourly AS SELECT * FROM _w")
    con.unregister("_w")
    con.execute("""
        CREATE OR REPLACE TABLE b_zone_weather_hourly AS
        SELECT zone, utc_hour_start,
               avg(temp_c) AS temp_c, min(temp_c) AS temp_min_c, max(temp_c) AS temp_max_c,
               avg(rh_pct) AS rh_pct, count(temp_c) AS n_stations
        FROM b_weather_hourly GROUP BY 1, 2""")
    return weather["station"].nunique()


def build_baseload(con):
    """Weather-neutral night hours and their yearly aggregates."""
    con.execute(f"""
        CREATE OR REPLACE TABLE b_night_mild_hours AS
        SELECT l.zone, l.local_hour_end, year(l.local_hour_end) AS year,
               month(l.local_hour_end) AS month, l.demand_mw, w.temp_c, w.rh_pct
        FROM b_pjm_zone_load_hourly l
        JOIN b_zone_weather_hourly w
          ON w.zone = l.zone AND w.utc_hour_start = l.utc_hour_end - INTERVAL 1 HOUR
        WHERE hour(l.local_hour_end) IN {NIGHT_HOURS_ENDING}
          AND l.demand_mw IS NOT NULL AND NOT l.is_suspect
          AND w.temp_c BETWEEN {MILD_C[0]} AND {MILD_C[1]}
          AND w.temp_min_c >= {STATION_C[0]} AND w.temp_max_c <= {STATION_C[1]}""")
    con.execute("""
        CREATE OR REPLACE TABLE b_night_mild_baseload_by_year AS
        SELECT zone, year,
               count(*) AS n_hours,
               count(DISTINCT CAST(local_hour_end AS DATE)) AS n_nights,
               round(avg(demand_mw)) AS mean_mw,
               round(median(demand_mw)) AS median_mw,
               round(avg(temp_c), 1) AS mean_temp_c,
               -- robustness: shoulder months only, so summer nights cannot drive the result
               round(avg(demand_mw) FILTER (month IN (4, 5, 10))) AS shoulder_mean_mw,
               count(*) FILTER (month IN (4, 5, 10)) AS shoulder_n_hours
        FROM b_night_mild_hours GROUP BY 1, 2""")


if __name__ == "__main__":
    refresh = "--refresh" in sys.argv
    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", 30)
    S.OUT.mkdir(exist_ok=True)
    con = duckdb.connect(str(DB))

    section("B1. INGEST")
    n_files = ingest_load(con, refresh)
    span = con.execute("""
        SELECT count(*), count(demand_mw), count(DISTINCT zone),
               min(local_hour_end) FILTER (demand_mw IS NOT NULL),
               max(local_hour_end) FILTER (demand_mw IS NOT NULL),
               sum(is_suspect::INT)
        FROM b_pjm_zone_load_hourly""").fetchall()[0]
    print(f"EIA-930 sub-region files: {n_files}")
    print(f"b_pjm_zone_load_hourly: {span[0]:,} rows, {span[1]:,} with demand, "
          f"{span[2]} PJM zones, {span[3]} -> {span[4]}")
    print(f"  flagged as non-physical and excluded: {span[5]:,}")
    last_day = (span[4] - pd.Timedelta(days=6)).strftime("%Y-%m-%d")  # reanalysis lags ~5 days
    n_st = ingest_weather(con, last_day, refresh)
    wspan = con.execute("SELECT count(*), min(utc_hour_start), max(utc_hour_start), "
                        "sum((temp_c IS NULL)::INT) FROM b_weather_hourly").fetchall()[0]
    print(f"b_weather_hourly: {wspan[0]:,} rows, {n_st} stations, {wspan[1]} -> {wspan[2]}, "
          f"{wspan[3]} missing temperatures")

    section("B2. DATA QUALITY (target + peer zones)")
    zones = [TARGET] + PEERS
    qa = con.execute(f"""
        SELECT zone, year(local_hour_end) AS year, count(*) AS hours,
               count(demand_mw) AS with_demand, sum(is_suspect::INT) AS suspect,
               round(avg(demand_mw) FILTER (NOT is_suspect)) AS mean_mw
        FROM b_pjm_zone_load_hourly WHERE zone IN {tuple(zones)}
        GROUP BY 1, 2 ORDER BY 1, 2""").df()
    cov = qa.pivot(index="year", columns="zone", values="with_demand")[zones]
    print("Hours with demand per year (8,760 = complete):")
    print(cov.to_string())
    print("\nSuspect hours excluded per year:")
    print(qa.pivot(index="year", columns="zone", values="suspect")[zones].to_string())

    section("B3. WEATHER-NEUTRAL NIGHT BASELOAD BY YEAR")
    build_baseload(con)
    base = con.execute("SELECT * FROM b_night_mild_baseload_by_year ORDER BY zone, year").df()
    full = base[base["year"] >= BASE_YEAR]
    print(f"Filter: hour ending {NIGHT_HOURS_ENDING} local, zone temp {MILD_C[0]:.0f}-"
          f"{MILD_C[1]:.0f} C, every station {STATION_C[0]:.0f}-{STATION_C[1]:.0f} C")
    print("\nQualifying hours per zone-year:")
    print(full.pivot(index="year", columns="zone", values="n_hours")[zones].to_string())
    mw = full.pivot(index="year", columns="zone", values="mean_mw")[zones]
    print("\nMean night baseload (MW):")
    print(mw.astype(int).to_string())
    idx = (mw / mw.loc[BASE_YEAR] * 100).round(1)
    print(f"\nIndex ({BASE_YEAR} = 100):")
    print(idx.to_string())

    section(f"B4. HOW MUCH CONTINUOUS LOAD DID {TARGET} ADD RELATIVE TO ITS PEERS?")
    peer_idx = mw[PEERS].sum(axis=1) / mw.loc[BASE_YEAR, PEERS].sum()
    med = full.pivot(index="year", columns="zone", values="median_mw")[zones]
    sh = full.pivot(index="year", columns="zone", values="shoulder_mean_mw")[zones]
    result = pd.DataFrame({
        "dom_mw": mw[TARGET],
        "dom_change_vs_base_mw": mw[TARGET] - mw.loc[BASE_YEAR, TARGET],
        "peers_pooled_index": (peer_idx * 100).round(1),
        # what DOM would be had it tracked the pooled peer zones since the base year
        "dom_if_tracked_peers_mw": (mw.loc[BASE_YEAR, TARGET] * peer_idx).round(),
    })
    result["dom_excess_vs_peers_mw"] = result["dom_mw"] - result["dom_if_tracked_peers_mw"]
    result["excess_yoy_mw"] = result["dom_excess_vs_peers_mw"].diff()
    # the same excess under two alternative specifications
    result["excess_median_spec_mw"] = (
        med[TARGET] - med.loc[BASE_YEAR, TARGET]
        * med[PEERS].sum(axis=1) / med.loc[BASE_YEAR, PEERS].sum()).round()
    result["excess_shoulder_months_mw"] = (
        sh[TARGET] - sh.loc[BASE_YEAR, TARGET]
        * sh[PEERS].sum(axis=1) / sh.loc[BASE_YEAR, PEERS].sum()).round()
    print(result.astype({"dom_mw": int, "dom_change_vs_base_mw": int,
                         "dom_if_tracked_peers_mw": int,
                         "dom_excess_vs_peers_mw": int}).to_string())
    last_full = int(con.execute("""
        SELECT max(y) FROM (SELECT year(local_hour_end) y, count(demand_mw) n
                            FROM b_pjm_zone_load_hourly WHERE zone = ? GROUP BY 1)
        WHERE n >= 8700""", [TARGET]).fetchall()[0][0])
    print(f"\nLast complete calendar year in the data: {last_full} "
          f"(later years are partial)")

    section("B5. CONTEXT: THE SAME METRIC FOR EVERY PJM ZONE")
    allz = con.execute("SELECT zone, year, mean_mw, n_hours FROM "
                       "(SELECT l.zone, year(l.local_hour_end) AS year, "
                       "        round(avg(l.demand_mw)) AS mean_mw, count(*) AS n_hours "
                       " FROM b_pjm_zone_load_hourly l "
                       f" WHERE hour(l.local_hour_end) IN {NIGHT_HOURS_ENDING} "
                       "   AND month(l.local_hour_end) IN (4, 5, 10) "
                       "   AND l.demand_mw IS NOT NULL AND NOT l.is_suspect GROUP BY 1, 2)").df()
    p = allz.pivot(index="zone", columns="year", values="mean_mw")
    rank = pd.DataFrame({
        f"mw_{BASE_YEAR}": p[BASE_YEAR], f"mw_{last_full}": p[last_full],
        "change_mw": p[last_full] - p[BASE_YEAR],
        "change_pct": ((p[last_full] / p[BASE_YEAR] - 1) * 100).round(1),
    }).sort_values("change_mw", ascending=False)
    print("Night load (02:00-05:00) in Apr/May/Oct, no weather join (all 20 zones), "
          f"{BASE_YEAR} -> {last_full}:")
    print(rank.astype({f"mw_{BASE_YEAR}": int, f"mw_{last_full}": int,
                       "change_mw": int}).to_string())

    section("B6. PJM ZONAL LMP / CONGESTION")
    key = os.environ.get(PJM_KEY_ENV)
    probe = requests.get(f"{PJM_API}/da_hrl_lmps", params={"rowCount": 1, "startRow": 1},
                         headers={"Ocp-Apim-Subscription-Key": key} if key else {},
                         timeout=60)
    print(f"GET {PJM_API}/da_hrl_lmps -> HTTP {probe.status_code} "
          f"({'key supplied' if key else 'no key'})")
    if probe.status_code != 200:
        print("Not ingested. PJM Data Miner 2 needs a free subscription key:\n"
              "  1. register at https://apiportal.pjm.com and subscribe to the Data Miner 2 API\n"
              f"  2. export {PJM_KEY_ENV}=<primary key>\n"
              "No price or congestion table was created.")
    else:
        print("Key accepted. LMP ingestion is not written yet; no price table was created.")

    con.register("_r", result.reset_index())
    con.execute("CREATE OR REPLACE TABLE b_dom_excess_vs_peers AS SELECT * FROM _r")
    con.register("_k", rank.reset_index())
    con.execute("CREATE OR REPLACE TABLE b_pjm_zone_night_growth AS SELECT * FROM _k")
    base.to_csv(S.OUT / "b_night_mild_baseload_by_year.csv", index=False)
    result.to_csv(S.OUT / "b_dom_excess_vs_peers.csv")
    rank.to_csv(S.OUT / "b_pjm_zone_night_growth.csv")
    qa.to_csv(S.OUT / "b_load_data_quality.csv", index=False)
    tables = con.execute("SELECT table_name, estimated_size FROM duckdb_tables() "
                         "ORDER BY 1").df()
    con.close()
    print(f"\nTables in {DB}:")
    print(tables.to_string(index=False))
