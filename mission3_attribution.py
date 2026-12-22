"""VoltShadow Mission 3, workstream 1: who is the extra load?

Part 1 uses EIA-861 (annual, all utilities) and EIA-861M (monthly, state totals)
to split retail sales growth by customer class for Dominion and NOVEC against
BGE, PEPCO and PPL.

Part 2 uses Loudoun County's own data center building list (gross floor area,
permit dates) to test for multi-storey buildings and to set the county build-out
curve beside the Dominion zone's night baseload from Mission 2B.
"""
import sys

import geopandas as gpd
import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats
from shapely import wkt

import sources as S
from util import connect, save, section, stars

YEARS = range(2018, 2026)
BASE_YEAR = 2019
# EIA utility numbers, checked against the utility names in the files (see assert below)
ENTITIES = {
    "Dominion (VA)": {"id": 19876, "states": ["VA"], "name": "Virginia Electric & Power"},
    "NOVEC": {"id": 13640, "states": ["VA"], "name": "Northern Virginia Elec"},
    "BGE": {"id": 1167, "states": ["MD"], "name": "Baltimore Gas & Electric"},
    "PEPCO": {"id": 15270, "states": ["DC", "MD"], "name": "Potomac Electric Power"},
    "PPL": {"id": 14715, "states": ["PA"], "name": "PPL Electric Utilities"},
}
SECTORS = {"res": "Residential", "com": "Commercial", "ind": "Industrial"}
WIRES_PARTS = ["A", "C"]          # bundled + delivery-only = energy delivered over the wires
TREND_STATES = {"VA": "target", "MD": "peer", "PA": "peer", "DC": "peer", "NJ": "peer"}
SQFT_PER_M2 = 10.7639


def cents_per_kwh(rev_k, mwh):
    return rev_k / mwh * 100


# --------------------------------------------------------------------------
# Part 1: customer-class audit
# --------------------------------------------------------------------------
def load_annual(refresh):
    frames = [S.eia861_sales(y, refresh) for y in YEARS]
    df = pd.concat(frames, ignore_index=True)
    df["year"] = df["year"].astype(int)
    df["utility_id"] = df["utility_id"].astype(int)
    for label, e in ENTITIES.items():
        names = df.loc[df["utility_id"] == e["id"], "utility_name"].unique()
        assert len(names) and all(e["name"].lower() in n.lower() for n in names), (label, names)
    return df


def entity_panel(annual):
    """One row per entity x year x sector: delivered MWh, customers, bundled price."""
    rows = []
    for label, e in ENTITIES.items():
        sub = annual[(annual["utility_id"] == e["id"]) & annual["state"].isin(e["states"])]
        for year, g in sub.groupby("year"):
            wires = g[g["part"].isin(WIRES_PARTS)]
            bundled = g[g["part"] == "A"]
            for s, sector in SECTORS.items():
                mwh, cust = wires[f"{s}_mwh"].sum(), wires[f"{s}_cust"].sum()
                rows.append({
                    "entity": label, "year": year, "sector": sector,
                    "delivered_mwh": mwh, "customers": cust,
                    "mwh_per_customer": mwh / cust if cust else np.nan,
                    "avg_mw": mwh / (8784 if year % 4 == 0 else 8760),
                    "bundled_share_of_mwh": bundled[f"{s}_mwh"].sum() / mwh if mwh else np.nan,
                    "bundled_price_cents_kwh": cents_per_kwh(bundled[f"{s}_rev_k"].sum(),
                                                             bundled[f"{s}_mwh"].sum())
                    if bundled[f"{s}_mwh"].sum() else np.nan,
                })
    return pd.DataFrame(rows)


def growth_table(panel, last_year):
    """Change base year -> last year, split into customer-count and per-customer effects."""
    rows = []
    for (entity, sector), g in panel.groupby(["entity", "sector"]):
        g = g.set_index("year")
        a, b = g.loc[BASE_YEAR], g.loc[last_year]
        d_n, d_s = b["customers"] - a["customers"], b["mwh_per_customer"] - a["mwh_per_customer"]
        n_mid = (a["customers"] + b["customers"]) / 2
        s_mid = (a["mwh_per_customer"] + b["mwh_per_customer"]) / 2
        rows.append({
            "entity": entity, "sector": sector,
            f"twh_{BASE_YEAR}": a["delivered_mwh"] / 1e6, f"twh_{last_year}": b["delivered_mwh"] / 1e6,
            "change_twh": (b["delivered_mwh"] - a["delivered_mwh"]) / 1e6,
            "change_pct": (b["delivered_mwh"] / a["delivered_mwh"] - 1) * 100,
            "change_avg_mw": b["avg_mw"] - a["avg_mw"],
            f"customers_{BASE_YEAR}": a["customers"], f"customers_{last_year}": b["customers"],
            "customers_change_pct": (b["customers"] / a["customers"] - 1) * 100,
            f"mwh_per_cust_{BASE_YEAR}": a["mwh_per_customer"],
            f"mwh_per_cust_{last_year}": b["mwh_per_customer"],
            "mwh_per_cust_change_pct": (b["mwh_per_customer"] / a["mwh_per_customer"] - 1) * 100,
            # exact midpoint split: change = customers effect + intensity effect
            "twh_from_more_customers": d_n * s_mid / 1e6,
            "twh_from_use_per_customer": d_s * n_mid / 1e6,
            f"bundled_price_{BASE_YEAR}": a["bundled_price_cents_kwh"],
            f"bundled_price_{last_year}": b["bundled_price_cents_kwh"],
            f"bundled_share_{last_year}": b["bundled_share_of_mwh"],
        })
    out = pd.DataFrame(rows)
    total = out.groupby("entity")["change_twh"].transform("sum")
    out["share_of_entity_growth_pct"] = out["change_twh"] / total * 100
    return out


def virginia_by_utility(annual, last_year):
    """Every utility delivering power in Virginia: commercial growth since the base year."""
    va = annual[(annual["state"] == "VA") & annual["part"].isin(WIRES_PARTS)]
    g = va.groupby(["utility_id", "year"])[["res_mwh", "com_mwh", "ind_mwh", "com_cust"]].sum()
    names = va.sort_values("year").groupby("utility_id")["utility_name"].last()
    a = g.xs(BASE_YEAR, level="year").reindex(names.index).fillna(0)
    b = g.xs(last_year, level="year").reindex(names.index).fillna(0)
    out = pd.DataFrame({
        "utility_name": names,
        f"com_twh_{BASE_YEAR}": a["com_mwh"] / 1e6, f"com_twh_{last_year}": b["com_mwh"] / 1e6,
        "com_change_twh": (b["com_mwh"] - a["com_mwh"]) / 1e6,
        "res_change_twh": (b["res_mwh"] - a["res_mwh"]) / 1e6,
        "ind_change_twh": (b["ind_mwh"] - a["ind_mwh"]) / 1e6,
        f"com_customers_{last_year}": b["com_cust"],
    }).reset_index()
    out["com_change_avg_mw"] = out["com_change_twh"] * 1e6 / 8760
    return out.sort_values("com_change_twh", ascending=False)


def load_monthly(refresh):
    first, last = 2018, pd.Timestamp.today().year
    df = pd.concat([S.eia861m_sales(y, refresh) for y in range(first, last + 1)],
                   ignore_index=True)
    totals = df[(df["utility_id"] == 88888) & df["state"].isin(TREND_STATES)].copy()
    totals["month_start"] = pd.to_datetime(dict(year=totals["year"].astype(int),
                                                month=totals["month"].astype(int), day=1))
    n = totals.groupby(["state", "month_start"]).size()
    assert (n == 1).all(), "expected one state-total row per state-month"
    return totals.sort_values(["state", "month_start"]).reset_index(drop=True)


def relative_trend_test(monthly):
    """Is Virginia's sector load trending away from the pooled peer states?

    y = log(VA MWh) - log(sum of peer MWh), monthly. Regressed on a linear trend (per
    year) plus month-of-year dummies, with Newey-West (12 lag) standard errors.
    """
    peers = [s for s, role in TREND_STATES.items() if role == "peer"]
    rows = []
    for s, sector in SECTORS.items():
        wide = monthly.pivot(index="month_start", columns="state", values=f"{s}_mwh").dropna()
        y = np.log(wide["VA"]) - np.log(wide[peers].sum(axis=1))
        t = (wide.index - wide.index[0]).days / 365.25
        X = pd.get_dummies(wide.index.month, prefix="m", drop_first=True).astype(float)
        X.index = wide.index
        X.insert(0, "trend_per_year", t)
        fit = sm.OLS(y, sm.add_constant(X)).fit(cov_type="HAC", cov_kwds={"maxlags": 12})
        lo, hi = fit.conf_int().loc["trend_per_year"]
        rows.append({
            "sector": sector, "n_months": len(y),
            "first_month": wide.index[0].date(), "last_month": wide.index[-1].date(),
            "va_minus_peers_pct_per_year": (np.exp(fit.params["trend_per_year"]) - 1) * 100,
            "ci95_low": (np.exp(lo) - 1) * 100, "ci95_high": (np.exp(hi) - 1) * 100,
            "p_value": fit.pvalues["trend_per_year"],
        })
    return pd.DataFrame(rows)


def state_prices(monthly):
    """All-in average retail price by state, sector and year (state totals)."""
    rows = []
    for (state, year), g in monthly.groupby(["state", "year"]):
        row = {"state": state, "year": int(year), "n_months": len(g)}
        for s, sector in SECTORS.items():
            row[f"{sector.lower()}_cents_kwh"] = cents_per_kwh(g[f"{s}_rev_k"].sum(),
                                                               g[f"{s}_mwh"].sum())
        rows.append(row)
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------
# Part 2: county floor area, storeys and build-out
# --------------------------------------------------------------------------
def county_buildings(refresh):
    fc = S.loudoun_dashboard_buildings(refresh)
    g = gpd.GeoDataFrame.from_features(fc["features"], crs=4326)
    for col in ("BP_ISSUE_DT", "BP_FINAL_DT"):
        g[col] = pd.to_datetime(g[col], unit="ms")
    g["year_built"] = g["YEAR_BUILT"].where(g["YEAR_BUILT"] >= 1900)
    g["gfa_m2"] = g["SQUARE_FEET"].where(g["SQUARE_FEET"] > 0) / SQFT_PER_M2
    return g


def floor_area_ratio(buildings, footprints):
    """Gross floor area / footprint area for each footprint polygon holding built buildings."""
    built = buildings[(buildings["BUILT_STATUS"] == "BUILT") & buildings["gfa_m2"].notna()]
    pts = built.to_crs(32618)
    polys = footprints.to_crs(32618).reset_index(names="footprint_id")
    j = gpd.sjoin_nearest(pts, polys[["footprint_id", "area_m2", "geometry"]],
                          max_distance=5, distance_col="d")
    per = j.groupby("footprint_id").agg(gfa_m2=("gfa_m2", "sum"), n_buildings=("gfa_m2", "size"),
                                        footprint_m2=("area_m2", "first"),
                                        year_built=("year_built", "max")).reset_index()
    per["floor_area_ratio"] = per["gfa_m2"] / per["footprint_m2"]
    return per, len(built), len(j)


def parse_mw(text):
    try:
        return float(str(text).upper().replace("MW", "").strip())
    except ValueError:
        return np.nan


if __name__ == "__main__":
    refresh = "--refresh" in sys.argv
    pd.set_option("display.width", 220)
    pd.set_option("display.max_columns", 40)
    pd.set_option("display.float_format", lambda v: f"{v:,.2f}")
    con = connect()

    section("1A. EIA-861 ANNUAL: DELIVERED MWh BY CUSTOMER CLASS")
    annual = load_annual(refresh)
    last_year = int(annual["year"].max())
    print(f"Years {annual['year'].min()}-{last_year}; {len(annual):,} utility-state-part rows")
    print("Utility numbers confirmed by name:",
          {k: v["id"] for k, v in ENTITIES.items()})
    print("NOTE: EIA utility 13781 is", annual.loc[annual.utility_id == 13781,
                                                   "utility_name"].iloc[0],
          "- NOVEC is 13640.")
    panel = entity_panel(annual)
    growth = growth_table(panel, last_year)
    cols = ["entity", "sector", f"twh_{BASE_YEAR}", f"twh_{last_year}", "change_twh",
            "change_pct", "change_avg_mw", "share_of_entity_growth_pct"]
    print(f"\nDelivered energy (bundled + delivery-only), {BASE_YEAR} -> {last_year}:")
    print(growth[cols].to_string(index=False))
    cols = ["entity", "sector", f"customers_{BASE_YEAR}", f"customers_{last_year}",
            "customers_change_pct", f"mwh_per_cust_{BASE_YEAR}", f"mwh_per_cust_{last_year}",
            "mwh_per_cust_change_pct", "twh_from_more_customers", "twh_from_use_per_customer"]
    print("\nCustomers and use per customer:")
    print(growth[cols].to_string(index=False))
    cols = ["entity", "sector", f"bundled_price_{BASE_YEAR}", f"bundled_price_{last_year}",
            f"bundled_share_{last_year}"]
    print("\nAverage bundled price, cents/kWh (bundled share shows how much of the class it covers):")
    print(growth[cols].to_string(index=False))

    com = panel[panel["sector"] == "Commercial"].pivot(index="year", columns="entity",
                                                       values="avg_mw")[list(ENTITIES)]
    print("\nCommercial deliveries as average MW, by year:")
    print(com.round(0).to_string())

    section("1A-bis. RECLASSIFICATION CHECK AND NON-RESIDENTIAL TOTALS")
    wide = panel.pivot_table(index=["entity", "year"], columns="sector",
                             values=["delivered_mwh", "customers"])
    for entity in ("NOVEC", "Dominion (VA)"):
        w = wide.loc[entity]
        print(f"{entity}: TWh and customers by class")
        print(pd.DataFrame({
            "com_twh": w[("delivered_mwh", "Commercial")] / 1e6,
            "ind_twh": w[("delivered_mwh", "Industrial")] / 1e6,
            "com_customers": w[("customers", "Commercial")],
            "ind_customers": w[("customers", "Industrial")]}).to_string())
    nonres = (panel[panel["sector"] != "Residential"]
              .groupby(["entity", "year"])[["delivered_mwh", "customers", "avg_mw"]].sum()
              .reset_index())
    nonres["mwh_per_customer"] = nonres["delivered_mwh"] / nonres["customers"]
    a = nonres[nonres["year"] == BASE_YEAR].set_index("entity")
    z = nonres[nonres["year"] == last_year].set_index("entity")
    nonres_growth = pd.DataFrame({
        f"twh_{BASE_YEAR}": a["delivered_mwh"] / 1e6, f"twh_{last_year}": z["delivered_mwh"] / 1e6,
        "change_twh": (z["delivered_mwh"] - a["delivered_mwh"]) / 1e6,
        "change_pct": (z["delivered_mwh"] / a["delivered_mwh"] - 1) * 100,
        "change_avg_mw": z["avg_mw"] - a["avg_mw"],
        "customers_change_pct": (z["customers"] / a["customers"] - 1) * 100,
        "mwh_per_cust_change_pct": (z["mwh_per_customer"] / a["mwh_per_customer"] - 1) * 100,
    }).loc[list(ENTITIES)].reset_index(names="entity")
    print(f"\nCommercial + industrial combined (immune to moves between the two classes), "
          f"{BASE_YEAR} -> {last_year}:")
    print(nonres_growth.to_string(index=False))

    zone = con.execute("""
        SELECT year(local_hour_end - INTERVAL 1 HOUR) AS year, avg(demand_mw) AS mean_mw,
               count(*) AS hours
        FROM b_pjm_zone_load_hourly WHERE zone = 'DOM' AND NOT is_suspect
        GROUP BY 1 ORDER BY 1""").df().set_index("year")
    night = con.execute("SELECT year, dom_mw FROM b_dom_excess_vs_peers").df().set_index("year")
    two = nonres_growth.set_index("entity").loc[["Dominion (VA)", "NOVEC"], "change_avg_mw"].sum()
    d_zone = zone.loc[last_year, "mean_mw"] - zone.loc[BASE_YEAR, "mean_mw"]
    d_night = night.loc[last_year, "dom_mw"] - night.loc[BASE_YEAR, "dom_mw"]
    print(f"\nDominion (VA) + NOVEC commercial+industrial retail sales, {BASE_YEAR} -> {last_year}: "
          f"{two:+,.0f} average MW (at the meter)")
    print(f"DOM zone all-hours mean load (EIA-930, at the grid):             {d_zone:+,.0f} MW")
    print(f"DOM zone weather-neutral night baseload (Mission 2B):            {d_night:+,.0f} MW")
    print(f"  retail non-residential growth of the two utilities = {two / d_zone:.0%} of the "
          f"zone mean-load growth and {two / d_night:.0%} of the night-baseload growth")
    recon = pd.DataFrame([
        {"measure": "Dominion (VA) + NOVEC commercial+industrial retail sales (meter)",
         "change_mw": two},
        {"measure": "DOM zone all-hours mean load (EIA-930)", "change_mw": d_zone},
        {"measure": "DOM zone weather-neutral night baseload (Mission 2B)", "change_mw": d_night},
    ])
    recon["from_year"], recon["to_year"] = BASE_YEAR, last_year

    section("1B. ALL VIRGINIA UTILITIES: WHERE DID COMMERCIAL GROWTH LAND?")
    va = virginia_by_utility(annual, last_year)
    va_tot = va[["com_change_twh", "res_change_twh", "ind_change_twh"]].sum()
    print(f"Virginia, all utilities, {BASE_YEAR} -> {last_year}: commercial "
          f"{va_tot['com_change_twh']:+.1f} TWh, residential {va_tot['res_change_twh']:+.1f} TWh, "
          f"industrial {va_tot['ind_change_twh']:+.1f} TWh")
    print(f"  commercial share of the net change: "
          f"{va_tot['com_change_twh'] / va_tot.sum() * 100:.0f}%")
    print(va.head(8)[["utility_id", "utility_name", f"com_twh_{BASE_YEAR}",
                      f"com_twh_{last_year}", "com_change_twh", "com_change_avg_mw",
                      f"com_customers_{last_year}"]].to_string(index=False))

    section("1C. EIA-861M MONTHLY STATE TOTALS: VIRGINIA VS PEER STATES")
    monthly = load_monthly(refresh)
    print(f"State-total rows: {len(monthly)}, {monthly['month_start'].min().date()} -> "
          f"{monthly['month_start'].max().date()}; status of latest month: "
          f"{monthly.sort_values('month_start')['data_status'].iloc[-1]}")
    trend = relative_trend_test(monthly)
    print("Trend of log(VA) - log(MD+PA+DC+NJ), month-of-year dummies, Newey-West SE:")
    print(trend.to_string(index=False))
    prices = state_prices(monthly)
    pr = prices[prices["year"].isin([BASE_YEAR, prices["year"].max()])]
    print("\nAll-in average retail price, cents/kWh (latest year may be partial):")
    print(pr.to_string(index=False))

    section("2A. COUNTY BUILDING LIST: FLOOR AREA AND STOREYS")
    b = county_buildings(refresh)
    by_status = b.groupby("BUILT_STATUS").agg(buildings=("OBJECTID", "size"),
                                              gfa_msqft=("SQUARE_FEET", lambda s: s.sum() / 1e6),
                                              missing_gfa=("gfa_m2", lambda s: s.isna().sum()))
    print("Loudoun County data center buildings (county dashboard layer):")
    print(by_status.to_string())
    footprints = con.execute("SELECT * FROM a_county_dc_buildings").df()
    footprints = gpd.GeoDataFrame(footprints, geometry=footprints["geometry"].apply(wkt.loads),
                                  crs=4326)
    far, n_built, n_matched = floor_area_ratio(b, footprints)
    far = far[far["footprint_m2"] >= 1000]
    q = far["floor_area_ratio"].quantile([0.1, 0.25, 0.5, 0.75, 0.9])
    print(f"\nBuilt buildings with floor area: {n_built}; matched to a county footprint "
          f"polygon: {n_matched}; footprint polygons >= 1,000 m2 used: {len(far)}")
    print(f"Gross floor area / footprint: p10 {q[0.1]:.2f}, p25 {q[0.25]:.2f}, "
          f"median {q[0.5]:.2f}, p75 {q[0.75]:.2f}, p90 {q[0.9]:.2f}")
    print(f"  aggregate ratio: {far['gfa_m2'].sum() / far['footprint_m2'].sum():.2f} "
          f"({far['gfa_m2'].sum() / 1e6:.2f} km2 floor area on "
          f"{far['footprint_m2'].sum() / 1e6:.2f} km2 footprint)")
    for lo, hi, label in [(0, 1.3, "about 1 storey (ratio < 1.3)"),
                          (1.3, 2.5, "about 2 storeys (1.3-2.5)"),
                          (2.5, 99, "3 or more storeys (>= 2.5)")]:
        m = far["floor_area_ratio"].between(lo, hi, inclusive="left")
        print(f"  {label}: {m.sum()} footprints, {far.loc[m, 'gfa_m2'].sum() / far['gfa_m2'].sum():.0%} of floor area")
    recent = far[far["year_built"] >= 2020]["floor_area_ratio"].median()
    older = far[far["year_built"] < 2020]["floor_area_ratio"].median()
    print(f"  median ratio, built before 2020: {older:.2f}; built 2020 or later: {recent:.2f}")

    section("2B. OSM it_power TAGS: VOLUNTEERED CAPACITY (UNVERIFIED)")
    osm = con.execute("""SELECT osm_id, name, operator, it_power, geometry, is_polygon
                         FROM a_osm_dc_features WHERE in_loudoun AND it_power IS NOT NULL""").df()
    osm["it_mw"] = osm["it_power"].apply(parse_mw)
    osm = gpd.GeoDataFrame(osm, geometry=osm["geometry"].apply(wkt.loads), crs=4326)
    print(f"OSM features in Loudoun with an it_power tag: {len(osm)} "
          f"({osm['is_polygon'].sum()} polygons), sum {osm['it_mw'].sum():,.0f} MW IT")
    # county floor area of built buildings standing inside each tagged OSM polygon
    polys = osm[osm["is_polygon"]].to_crs(32618)
    polys["osm_footprint_m2"] = polys.area
    pts = b[b["gfa_m2"].notna()].to_crs(32618)
    hit = gpd.sjoin(pts[["gfa_m2", "BUILT_STATUS", "geometry"]],
                    polys[["osm_id", "geometry"]], predicate="within")
    gfa = hit.groupby("osm_id")["gfa_m2"].sum().rename("county_gfa_m2")
    dens = polys.merge(gfa, on="osm_id", how="left")
    dens["it_kw_per_footprint_m2"] = dens["it_mw"] * 1000 / dens["osm_footprint_m2"]
    dens["it_kw_per_gfa_m2"] = dens["it_mw"] * 1000 / dens["county_gfa_m2"]
    qf = dens["it_kw_per_footprint_m2"].quantile([0.25, 0.5, 0.75])
    qg = dens["it_kw_per_gfa_m2"].dropna().quantile([0.25, 0.5, 0.75])
    print(f"IT kW per m2 of OSM footprint (n={len(dens)}): p25 {qf[0.25]:.2f}, "
          f"median {qf[0.5]:.2f}, p75 {qf[0.75]:.2f}")
    print(f"IT kW per m2 of county gross floor area (n={dens['county_gfa_m2'].notna().sum()}): "
          f"p25 {qg[0.25]:.2f}, median {qg[0.5]:.2f}, p75 {qg[0.75]:.2f}")
    status = hit.groupby("osm_id")["BUILT_STATUS"].agg(lambda v: "BUILT" if (v == "BUILT").all()
                                                       else "UNDER CONSTRUCTION / MIXED")
    dens = dens.merge(status.rename("county_status"), on="osm_id", how="left")
    dens["county_status"] = dens["county_status"].fillna("no county building inside")
    agg = dens.groupby("county_status").agg(tagged_polygons=("it_mw", "size"),
                                            it_mw=("it_mw", "sum"),
                                            county_gfa_km2=("county_gfa_m2", lambda v: v.sum() / 1e6))
    agg["aggregate_kw_per_gfa_m2"] = agg["it_mw"] / agg["county_gfa_km2"] / 1000
    print("Tagged polygons by the county status of the buildings inside them:")
    print(agg.to_string())
    tagged_built_gfa = dens.loc[dens["county_status"] == "BUILT", "county_gfa_m2"].sum()
    built_gfa = b.loc[b["BUILT_STATUS"] == "BUILT", "gfa_m2"].sum()
    print(f"Tagged built polygons cover {tagged_built_gfa / built_gfa:.0%} of the county's "
          "built data center floor area")
    all_gfa = b["gfa_m2"].sum()
    cal = pd.DataFrame([{
        "basis": "county gross floor area x OSM-tag IT density",
        "density_quantile": k, "it_kw_per_gfa_m2": v,
        "built_gfa_km2": built_gfa / 1e6, "it_mw_built": built_gfa * v / 1000,
        "built_plus_construction_gfa_km2": all_gfa / 1e6,
        "it_mw_built_plus_construction": all_gfa * v / 1000,
    } for k, v in (("p25", qg[0.25]), ("median", qg[0.5]), ("p75", qg[0.75]))])
    print("\nLocally calibrated IT-capacity envelope (modeled, not measured):")
    print(cal.to_string(index=False))

    section("2C. COUNTY BUILD-OUT VS DOMINION ZONE NIGHT BASELOAD")
    built = b[(b["BUILT_STATUS"] == "BUILT") & b["year_built"].notna()]
    print(f"Built buildings with a year built: {len(built)} of "
          f"{(b['BUILT_STATUS'] == 'BUILT').sum()}")
    yearly = built.groupby(built["year_built"].astype(int)).agg(
        buildings=("OBJECTID", "size"), gfa_msqft=("SQUARE_FEET", lambda s: s.sum() / 1e6))
    yearly = yearly.reindex(range(int(yearly.index.min()), int(yearly.index.max()) + 1),
                            fill_value=0)
    yearly["cum_buildings"] = yearly["buildings"].cumsum()
    yearly["cum_gfa_msqft"] = yearly["gfa_msqft"].cumsum()
    dom = con.execute("""SELECT year, dom_mw, dom_excess_vs_peers_mw
                         FROM b_dom_excess_vs_peers""").df().set_index("year")
    curve = yearly.join(dom, how="inner")
    curve["gfa_added_msqft"] = curve["gfa_msqft"]
    curve["dom_night_added_mw"] = curve["dom_mw"].diff()
    print(curve[["buildings", "gfa_added_msqft", "cum_buildings", "cum_gfa_msqft", "dom_mw",
                 "dom_night_added_mw", "dom_excess_vs_peers_mw"]].to_string())
    r_lvl, p_lvl = stats.pearsonr(curve["cum_gfa_msqft"], curve["dom_mw"])
    d = curve.dropna(subset=["dom_night_added_mw"])
    r_dif, p_dif = stats.pearsonr(d["gfa_added_msqft"], d["dom_night_added_mw"])
    print(f"\nLevels (n={len(curve)}): r = {r_lvl:.3f}, p = {p_lvl:.4f}  "
          "(two trending series; a high r is expected and proves little)")
    print(f"Year-on-year changes (n={len(d)}): r = {r_dif:.3f}, p = {p_dif:.3f}")
    span = curve.loc[[BASE_YEAR, 2025]]
    d_gfa = span["cum_gfa_msqft"].diff().iloc[-1]
    d_mw = span["dom_mw"].diff().iloc[-1]
    print(f"{BASE_YEAR} -> 2025: county floor area {d_gfa:+.1f} M sq ft "
          f"({span['cum_gfa_msqft'].iloc[-1] / span['cum_gfa_msqft'].iloc[0] - 1:+.0%}); "
          f"DOM night baseload {d_mw:+,.0f} MW "
          f"({span['dom_mw'].iloc[-1] / span['dom_mw'].iloc[0] - 1:+.0%})")

    save(con, "c_utility_sector_year", panel)
    save(con, "c_utility_sector_growth", growth)
    save(con, "c_utility_nonresidential_growth", nonres_growth)
    save(con, "c_retail_vs_zone_load_reconciliation", recon)
    save(con, "c_virginia_utilities_commercial_growth", va)
    save(con, "c_state_sector_monthly",
         monthly.drop(columns=["utility_id", "utility_name", "ownership"]), csv=False)
    save(con, "c_state_sector_trend_test", trend)
    save(con, "c_state_retail_prices", prices)
    save(con, "c_county_dc_buildings", pd.DataFrame(b.drop(columns=["POINT_X", "POINT_Y"])))
    save(con, "c_floor_area_ratio", far)
    save(con, "c_osm_it_power", pd.DataFrame(dens.drop(columns="geometry")))
    save(con, "c_it_capacity_envelope_local", cal)
    save(con, "c_buildout_vs_baseload", curve.reset_index(names="year"))
    con.close()
    print("\nSaved c_* tables to DuckDB and data/c_*.csv")
