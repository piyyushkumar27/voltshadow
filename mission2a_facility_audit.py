"""VoltShadow Mission 2A: bottom-up facility audit for Loudoun County, VA.

Cross-checks four independent registers of data centers:
  1. US EPA ECHO          - federal Clean Air Act permits (NAICS-coded)
  2. Virginia DEQ         - the state regulator's list of data centers with air permits
  3. Loudoun County GIS   - official land-use classification (parcels + structures)
  4. OpenStreetMap        - volunteer-mapped data center polygons and substations

Then tests substation siting and builds a footprint-derived MW envelope.
Every number printed comes from the cached raw downloads in data/raw/.
"""
import re
import sys
from difflib import SequenceMatcher

import duckdb
import geopandas as gpd
import numpy as np
import pandas as pd
from pyproj import Geod
from scipy.stats import mannwhitneyu
from shapely.geometry import LineString, Point, Polygon, shape
from shapely.ops import polygonize, unary_union

import sources as S

UTM = 32618                      # UTM zone 18N: metres, <0.1% distance error in Loudoun
GEOD = Geod(ellps="WGS84")
DB = S.OUT / "voltshadow.duckdb"

DC_NAICS = "518210"
IT_NAICS = re.compile(r"^(54151[1239]|517\d{3})$")
REAL_ESTATE_NAICS = {"531120", "531312"}
OPERATOR_RE = re.compile(
    r"\b(vadata|amazon|aws|microsoft|google|scout|equinix|digital realty|qts|aligned|"
    r"cologix|cloudhq|compass|vantage|cyrusone|ragingwire|ntt|stack|coresite|sabey|"
    r"iron mountain|quantum park|beaumeade|zayo|switch|yondr|chirisa)\b", re.I)
SAYS_DC_RE = re.compile(r"data\s?cent", re.I)

ON_SITE_M = 30                   # tolerance for "coordinate falls on this polygon"
TRANSMISSION_KV = 115

# Facility nameplate capacity per m2 of building area for 403 US hyperscale data
# centers: median and interquartile range. Guidi et al. 2026, Nat. Sustain.,
# arXiv:2606.05420, Table S.3.4. Their utilisation scenarios span 0.48-0.70.
# (The LBNL 2024 report has no per-area power density, so it is not used here.)
DENSITY_KW_M2 = {"p25": 1.11, "median": 1.56, "p75": 2.14}
UTILISATION = {"low": 0.48, "central": 0.58, "high": 0.70}


# ----------------------------------------------------------------- helpers
def geodesic_area_m2(geom):
    return abs(GEOD.geometry_area_perimeter(geom)[0])


def osm_to_gdf(elements):
    """Overpass 'out geom' elements -> GeoDataFrame (EPSG:4326) with tags as columns."""
    rows = []
    for el in elements:
        if el["type"] == "node":
            geom = Point(el["lon"], el["lat"])
        elif el["type"] == "way":
            pts = [(p["lon"], p["lat"]) for p in el["geometry"]]
            closed = len(pts) >= 4 and pts[0] == pts[-1]
            geom = Polygon(pts) if closed else LineString(pts)
        else:  # relation: stitch the outer member ways into polygons
            lines = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]])
                     for m in el.get("members", [])
                     if m.get("role") != "inner" and len(m.get("geometry", [])) >= 2]
            polys = list(polygonize(unary_union(lines)))
            geom = unary_union(polys) if polys else unary_union(lines)
        if not geom.is_valid:
            geom = geom.buffer(0)
        rows.append({"osm_id": f"{el['type']}/{el['id']}", **el.get("tags", {}),
                     "geometry": geom})
    return gpd.GeoDataFrame(rows, geometry="geometry", crs=4326)


def max_kv(v):
    """OSM voltage tags look like '230000;34500' -> 230.0 (kV)."""
    if not isinstance(v, str):
        return np.nan
    nums = [float(x) for x in re.split(r"[;,/]", v) if re.fullmatch(r"\s*\d+(\.\d+)?\s*", x)]
    return max(nums) / 1000 if nums else np.nan


def nearest_dist(points, targets):
    """Metres from each point to the nearest target geometry (0 if inside a polygon)."""
    if len(targets) == 0:
        return pd.Series(np.nan, index=points.index)
    j = gpd.sjoin_nearest(points[["geometry"]], targets[["geometry"]], distance_col="d")
    return j.groupby(level=0)["d"].min().reindex(points.index)


def norm_name(s):
    s = re.sub(r"[^a-z0-9 ]", " ", str(s).lower())
    s = re.sub(r"\b(inc|llc|incorporated|corp|corporation|co|the|and)\b", " ", s)
    return " ".join(s.split())


_ABBR = {"boulevard": "blvd", "drive": "dr", "circle": "cir", "court": "ct", "road": "rd",
         "street": "st", "lane": "ln", "parkway": "pkwy", "plaza": "plz", "avenue": "ave",
         "place": "pl", "terrace": "ter", "highway": "hwy", "square": "sq"}


def norm_addr(s):
    words = re.sub(r"[^a-z0-9 ]", " ", str(s).lower()).split()
    return " ".join(_ABBR.get(w, w) for w in words)


def match_deq_to_epa(deq, epa):
    """One-to-one match of DEQ sites to EPA permits on facility name and street address.

    Coordinates are deliberately NOT used: the two registers disagree on location
    by kilometres for many facilities (see the coordinate audit).
    """
    e_name, e_addr = epa["AIRName"].map(norm_name), epa["AIRStreet"].map(norm_addr)
    pairs = []
    for di, d in deq.iterrows():
        dn, da = norm_name(d["Site_Name"]), norm_addr(d["Physical_Address_1"])
        for ei in epa.index:
            sim = SequenceMatcher(None, dn, e_name[ei]).ratio()
            same_addr = bool(da) and da == e_addr[ei]
            if same_addr or sim >= 0.85:
                pairs.append((sim + 0.5 * same_addr, di, ei, round(sim, 2), same_addr))
    used_d, used_e, out = set(), set(), {}
    for score, di, ei, sim, same_addr in sorted(pairs, reverse=True):
        if di in used_d or ei in used_e:
            continue
        used_d.add(di)
        used_e.add(ei)
        basis = ("name+address" if sim >= 0.85 and same_addr
                 else "name" if sim >= 0.85 else "address")
        out[di] = (ei, sim, basis)
    return out


def siting_test(label, a, b, a_name, b_name):
    """Compare two distance samples (metres); one-sided Mann-Whitney: a closer than b."""
    a, b = a.dropna(), b.dropna()
    u, p = mannwhitneyu(a, b, alternative="less")
    return {
        "distance_to": label,
        f"{a_name}_n": len(a), f"{a_name}_median_m": round(a.median()),
        f"{a_name}_within_500m": round((a <= 500).mean(), 2),
        f"{b_name}_n": len(b), f"{b_name}_median_m": round(b.median()),
        f"{b_name}_within_500m": round((b <= 500).mean(), 2),
        # P(random a is closer than random b); 0.5 = no difference
        "prob_a_closer": round(1 - u / (len(a) * len(b)), 2),
        "p_value": f"{p:.1e}",
    }


def save_table(con, name, df):
    """Store a (Geo)DataFrame in DuckDB, geometry as WKT in EPSG:4326."""
    df = pd.DataFrame(df).copy()
    for col in df.columns:
        if isinstance(df[col].dtype, gpd.array.GeometryDtype):
            df[col] = gpd.GeoSeries(df[col], crs=UTM).to_crs(4326).to_wkt()
    con.register("_tmp", df)
    con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM _tmp")
    con.unregister("_tmp")


def section(title):
    print(f"\n{'=' * 78}\n{title}\n{'=' * 78}")


# ------------------------------------------------------------------- main
if __name__ == "__main__":
    refresh = "--refresh" in sys.argv
    pd.set_option("display.width", 200)
    pd.set_option("display.max_colwidth", 46)
    pd.set_option("display.max_columns", 30)

    print("Loading sources (cached under data/raw/)...")
    epa = S.epa_air_permits(refresh=refresh)
    deq_all = S.deq_data_centers(refresh=refresh)
    deq = deq_all[deq_all["Geographic_City_County"] == "Loudoun"].reset_index(drop=True)
    parcels_fc = S.loudoun_dc_parcels(refresh=refresh)

    def gdf(fc):
        return gpd.GeoDataFrame.from_features(fc["features"], crs=4326)

    parcels = gdf(parcels_fc).to_crs(UTM)
    structures = gdf(S.loudoun_dc_structures(refresh=refresh)).to_crs(UTM)
    control = gdf(S.loudoun_control_structures(refresh=refresh)).to_crs(UTM)
    buildings = gdf(S.loudoun_buildings_on(parcels_fc, refresh=refresh))
    boundary = gdf(S.loudoun_boundary(refresh=refresh)).to_crs(UTM).geometry.union_all()
    osm_dc = osm_to_gdf(S.osm_data_centers(refresh=refresh))
    subs = osm_to_gdf(S.osm_substations(refresh=refresh))

    # ---------------------------------------------------------------- A1
    section("A1. FEDERAL PERMITS vs THE STATE REGULATOR'S DATA CENTER LIST")
    codes = epa["AIRNAICS"].fillna("").str.split()
    epa["has_518210"] = codes.apply(lambda c: DC_NAICS in c)
    epa["has_it_telecom_naics"] = codes.apply(lambda c: any(IT_NAICS.match(x) for x in c))
    epa["has_real_estate_naics"] = codes.apply(lambda c: bool(REAL_ESTATE_NAICS & set(c)))
    epa["naics_blank"] = codes.str.len() == 0
    epa["operator_hit"] = epa["AIRName"].str.extract(OPERATOR_RE, expand=False).str.lower()
    epa["name_says_dc"] = epa["AIRName"].str.contains(SAYS_DC_RE)
    epa["operating"] = epa["AIRStatus"] == "Operating"

    matches = match_deq_to_epa(deq, epa)
    deq["epa_idx"] = deq.index.map(lambda i: matches.get(i, (None,))[0])
    deq["match_basis"] = deq.index.map(lambda i: matches.get(i, (None, None, None))[2])
    epa["deq_registration_no"] = pd.Series(
        {ei: deq.loc[di, "Registration_No"] for di, (ei, _, _) in matches.items()})
    epa["on_deq_dc_list"] = epa["deq_registration_no"].notna()

    print(f"EPA ECHO air permits in Loudoun:           {len(epa)} "
          f"({epa['operating'].sum()} operating)")
    print(f"DEQ layer: '{deq['deq_layer'].iat[0]}'")
    print(f"DEQ data centers with air permits:          {len(deq)} "
          f"(all flagged operating)")
    print(f"  ...found in EPA ECHO by name/address:     {deq['epa_idx'].notna().sum()}  "
          f"{deq['match_basis'].value_counts().to_dict()}")
    missing = deq[deq["epa_idx"].isna()]
    if len(missing):
        print(f"  ...NOT found in EPA ECHO ({len(missing)}):")
        print(missing[["Site_Name", "Registration_No", "Physical_Address_1"]]
              .to_string(index=False))

    confirmed = epa[epa["on_deq_dc_list"]]
    n_conf = len(confirmed)
    print(f"\nOf the {n_conf} state-confirmed data center permits present in EPA ECHO:")
    print(f"  carry NAICS 518210:                        {confirmed['has_518210'].sum()} "
          f"({confirmed['has_518210'].mean():.0%})")
    miss = confirmed[~confirmed["has_518210"]]
    print(f"  missed by a 518210-only filter:            {len(miss)} "
          f"({len(miss) / n_conf:.0%})")
    print("  NAICS codes used by the missed permits:")
    print(miss["AIRNAICS"].value_counts().rename("permits").to_string())
    print("\n  Missed permits:")
    print(miss[["AIRName", "AIRNAICS", "AIRClassification"]]
          .sort_values("AIRName").to_string(index=False))
    fp = epa[epa["has_518210"] & ~epa["on_deq_dc_list"]]
    print(f"\n  518210 permits NOT on the DEQ list:        {len(fp)} "
          f"({fp['operating'].sum()} operating)")
    print(fp[["AIRName", "AIRStatus", "AIRNAICS"]].sort_values("AIRStatus")
          .to_string(index=False))

    # ---------------------------------------------------------------- A2
    section("A2. COORDINATE AUDIT: EPA vs DEQ LOCATION FOR THE SAME FACILITY")
    epa_g = gpd.GeoDataFrame(epa, geometry=gpd.points_from_xy(epa["lon"], epa["lat"]),
                             crs=4326).to_crs(UTM)
    deq_g = gpd.GeoDataFrame(deq, geometry=gpd.points_from_xy(deq["Longitude"],
                                                              deq["Latitude"]),
                             crs=4326).to_crs(UTM)
    m = deq_g[deq_g["epa_idx"].notna()].copy()
    m["epa_geom"] = epa_g.geometry.loc[m["epa_idx"].astype(int)].values
    m["offset_m"] = m.geometry.distance(gpd.GeoSeries(m["epa_geom"], index=m.index, crs=UTM))
    deq_g["epa_deq_offset_m"] = m["offset_m"].round()
    q = m["offset_m"].quantile([.25, .5, .75, .9]).round().astype(int)
    print(f"Matched facilities: {len(m)}")
    print(f"Offset between the two registers (m): p25={q[.25]}  median={q[.5]}  "
          f"p75={q[.75]}  p90={q[.9]}  max={m['offset_m'].max():.0f}")
    print(f"  >500 m apart: {(m['offset_m'] > 500).sum()}   "
          f">2 km apart: {(m['offset_m'] > 2000).sum()}")
    m["deq_to_parcel_m"] = nearest_dist(m, parcels)
    epa_pts = gpd.GeoDataFrame(geometry=gpd.GeoSeries(m["epa_geom"], index=m.index, crs=UTM))
    m["epa_to_parcel_m"] = nearest_dist(epa_pts, parcels)
    print("Which register agrees with the county's data center parcels "
          f"(within {ON_SITE_M} m)?")
    print(f"  DEQ coordinate on a county DC parcel: {(m['deq_to_parcel_m'] <= ON_SITE_M).sum()}"
          f"/{len(m)}")
    print(f"  EPA coordinate on a county DC parcel: {(m['epa_to_parcel_m'] <= ON_SITE_M).sum()}"
          f"/{len(m)}")

    # Best available location: DEQ's where the permit is on the DEQ list, else EPA's
    best = epa_g.geometry.copy()
    best.loc[m["epa_idx"].astype(int).values] = m.geometry.values
    epa_g["coord_source"] = np.where(epa_g["on_deq_dc_list"], "DEQ", "EPA")
    epa_g = epa_g.set_geometry(best)

    # ---------------------------------------------------------------- A3
    section("A3. SWEEP OF ALL EPA PERMITS FOR DATA CENTER SIGNALS")
    osm_dc_u = osm_dc.to_crs(UTM)
    epa_g["dist_county_dc_parcel_m"] = nearest_dist(epa_g, parcels).round()
    epa_g["dist_osm_dc_polygon_m"] = nearest_dist(epa_g, osm_dc_u).round()
    on_site = ((epa_g["dist_county_dc_parcel_m"] <= ON_SITE_M)
               | (epa_g["dist_osm_dc_polygon_m"] <= ON_SITE_M))
    declared = epa_g["has_518210"] | epa_g["name_says_dc"]
    soft = (epa_g["has_it_telecom_naics"] | epa_g["has_real_estate_naics"]
            | epa_g["naics_blank"] | epa_g["operator_hit"].notna())
    epa_g["dc_tier"] = np.select(
        [epa_g["on_deq_dc_list"],
         on_site & (declared | soft),
         declared,
         soft | on_site],
        ["1_STATE_CONFIRMED",         # on Virginia DEQ's data center list
         "2_ON_DC_SITE_WITH_SIGNAL",  # sits on a county/OSM data center site + NAICS/name signal
         "3_SELF_DECLARED_ONLY",      # 518210 or 'data center' in name, no site confirmation
         "4_WEAK_SIGNAL"],            # one soft signal only
        default="5_NO_SIGNAL")
    tiers = pd.DataFrame({
        "all": epa_g["dc_tier"].value_counts(),
        "operating": epa_g.loc[epa_g["operating"], "dc_tier"].value_counts(),
    }).fillna(0).astype(int).sort_index()
    print(tiers.to_string())
    print("\nEvidence counts across all permits:")
    print(pd.Series({
        "NAICS 518210": epa_g["has_518210"].sum(),
        "IT/telecom NAICS (541511/2/3/9, 517xxx)": epa_g["has_it_telecom_naics"].sum(),
        "Real-estate NAICS (531120/531312)": epa_g["has_real_estate_naics"].sum(),
        "Blank NAICS": epa_g["naics_blank"].sum(),
        "Operator/shell name regex hit": epa_g["operator_hit"].notna().sum(),
        "'Data center' in name": epa_g["name_says_dc"].sum(),
    }).to_string())
    cols = ["AIRName", "AIRNAICS", "AIRStatus", "operator_hit",
            "dist_county_dc_parcel_m", "dist_osm_dc_polygon_m"]
    for tier in ["2_ON_DC_SITE_WITH_SIGNAL", "3_SELF_DECLARED_ONLY", "4_WEAK_SIGNAL"]:
        sub = epa_g[(epa_g["dc_tier"] == tier) & epa_g["operating"]]
        print(f"\n-- {tier}: {len(sub)} operating --")
        print(sub[cols].sort_values("AIRName").to_string(index=False))

    # ---------------------------------------------------------------- A4
    section("A4. COUNTY DATA CENTER LAND USE vs PERMITS AND OPENSTREETMAP")
    structures["year_built"] = structures["LU_DEMOG_YEAR_BUILT"].where(
        structures["LU_DEMOG_YEAR_BUILT"] > 1900)
    parcels["acres"] = parcels["LU_GIS_ACRE"]
    s_on = gpd.sjoin(structures[["geometry", "year_built"]], parcels[["geometry"]],
                     predicate="within")
    parcels["n_structures"] = s_on.groupby("index_right").size().reindex(parcels.index).fillna(0)
    parcels["first_year_built"] = s_on.groupby("index_right")["year_built"].min()
    parcels["last_year_built"] = s_on.groupby("index_right")["year_built"].max()

    dc_permit_pts = pd.concat([
        deq_g[["geometry"]],
        epa_g.loc[epa_g["dc_tier"].isin(["2_ON_DC_SITE_WITH_SIGNAL"]), ["geometry"]],
    ], ignore_index=True)
    dc_permit_pts = gpd.GeoDataFrame(dc_permit_pts, geometry="geometry", crs=UTM)
    parcels["dist_nearest_dc_permit_m"] = nearest_dist(parcels, dc_permit_pts).round()
    as_of = parcels["LU_AS_OF_DATE"].iat[0]
    print(f"County data center parcels (as of {as_of}): {len(parcels)}, "
          f"{parcels['acres'].sum():,.0f} acres")
    print(f"County data center structures: {len(structures)} "
          f"({structures['year_built'].isna().sum()} with unknown year built)")
    for r in (100, 500, 1000):
        far = parcels[parcels["dist_nearest_dc_permit_m"] > r]
        print(f"  parcels with no data center air permit within {r:>4} m: {len(far):>3} "
              f"({far['acres'].sum():,.0f} acres, "
              f"{(far['n_structures'] > 0).sum()} with built structures)")
    far = parcels[(parcels["dist_nearest_dc_permit_m"] > 500) & (parcels["n_structures"] > 0)]
    print("\n  Largest built data center parcels >500 m from any data center air permit:")
    print(far.sort_values("acres", ascending=False)
          [["LU_PIN", "acres", "n_structures", "first_year_built", "last_year_built",
            "dist_nearest_dc_permit_m"]].head(12).round(1).to_string(index=False))

    # OSM coverage, clipped to the county
    osm_dc_u["in_loudoun"] = osm_dc_u.representative_point().within(boundary)
    osm_lo = osm_dc_u[osm_dc_u["in_loudoun"]].copy()
    osm_lo["is_polygon"] = osm_lo.geom_type.isin(["Polygon", "MultiPolygon"])
    osm_bld = osm_lo[osm_lo["is_polygon"] & (osm_lo["building"] == "data_center")].copy()
    osm_bld["area_m2"] = osm_bld.to_crs(4326).geometry.apply(geodesic_area_m2)
    osm_bld["on_county_dc_parcel"] = (
        nearest_dist(gpd.GeoDataFrame(geometry=osm_bld.representative_point()), parcels)
        <= ON_SITE_M).values
    structures["dist_osm_dc_m"] = nearest_dist(structures, osm_lo)
    print(f"\nOSM data center features in Loudoun: {len(osm_lo)} "
          f"({len(osm_bld)} tagged building=data_center, "
          f"{(osm_lo['building'] == 'construction').sum()} under construction)")
    print(f"  OSM data center buildings on a county DC parcel:  "
          f"{osm_bld['on_county_dc_parcel'].sum()}/{len(osm_bld)}")
    print(f"  County DC structures within {ON_SITE_M} m of an OSM DC feature: "
          f"{(structures['dist_osm_dc_m'] <= ON_SITE_M).sum()}/{len(structures)}")

    by_year = (structures.dropna(subset=["year_built"]).groupby("year_built").size()
               .rename("structures_built").reset_index())
    by_year["year_built"] = by_year["year_built"].astype(int)
    by_year["cumulative"] = by_year["structures_built"].cumsum()
    print("\nCounty data center structures by year built (unknown year excluded):")
    print(by_year[by_year["year_built"] >= 2014].to_string(index=False))

    # ---------------------------------------------------------------- A5
    section("A5. DO DATA CENTERS CLUSTER AT TRANSMISSION SUBSTATIONS?")
    subs_u = subs.to_crs(UTM)
    subs_u["max_kv"] = subs_u["voltage"].apply(max_kv) if "voltage" in subs_u else np.nan
    subs_u["voltage_class"] = np.select(
        [subs_u["max_kv"] >= TRANSMISSION_KV, subs_u["max_kv"].notna()],
        ["transmission", "lower"], default="unknown")
    print("OSM substations in bbox by parsed voltage tag:")
    print(subs_u.groupby("voltage_class")["max_kv"]
          .agg(n="size", kv_values=lambda s: sorted(s.dropna().unique().tolist()))
          .to_string())

    # one point per parcel so multi-building campuses are not counted repeatedly
    def per_parcel(g):
        xy = pd.DataFrame({"pin": g["LU_MCPI"], "x": g.geometry.x, "y": g.geometry.y})
        c = xy.groupby("pin")[["x", "y"]].mean()
        return gpd.GeoDataFrame(c, geometry=gpd.points_from_xy(c["x"], c["y"]), crs=UTM)

    dc_p, ctl_p = per_parcel(structures), per_parcel(control)
    targets = {
        f"substation >= {TRANSMISSION_KV} kV": subs_u[subs_u["voltage_class"] == "transmission"],
        f"substation < {TRANSMISSION_KV} kV or untagged": subs_u[subs_u["voltage_class"] != "transmission"],
        "any substation": subs_u,
    }
    tests = []
    for label, tg in targets.items():
        tests.append({"sample": "county parcels", **siting_test(
            label, nearest_dist(dc_p, tg), nearest_dist(ctl_p, tg), "dc", "ctl")})
    siting = pd.DataFrame(tests)
    print("\nData center parcels (dc) vs industrial/office parcels (ctl), county structures "
          "layer, one point per parcel:")
    print(siting.drop(columns="sample").to_string(index=False))
    structures["dist_substation_115kv_plus_m"] = nearest_dist(
        structures, targets[f"substation >= {TRANSMISSION_KV} kV"]).round()

    # ---------------------------------------------------------------- A6
    section("A6. FOOTPRINT-DERIVED MW ENVELOPE (NOT PERMITTED CAPACITY)")
    buildings["area_m2"] = buildings.geometry.apply(geodesic_area_m2)
    b_u = buildings.to_crs(UTM)
    cent = gpd.GeoDataFrame(b_u[["OBJECTID"]], geometry=b_u.centroid, crs=UTM)
    hit = gpd.sjoin(cent, parcels[["LU_PIN", "geometry"]], predicate="within")
    b_u["parcel_pin"] = hit.groupby(level=0)["LU_PIN"].first().reindex(b_u.index)
    dc_bld = b_u[b_u["parcel_pin"].notna()].copy()
    big = dc_bld[dc_bld["area_m2"] >= 1000]
    county_m2, osm_m2 = big["area_m2"].sum(), osm_bld["area_m2"].sum()
    print("Permitted/reported capacity: NOT AVAILABLE from any public source probed "
          "(see README, dead ends).")
    print(f"County building footprints on DC parcels: {len(dc_bld)} buildings, "
          f"{dc_bld['area_m2'].sum() / 1e6:.2f} km2 total")
    print(f"  of which >= 1,000 m2 (data halls, not sheds): {len(big)} buildings, "
          f"{county_m2 / 1e6:.2f} km2 ({county_m2 * 10.7639 / 1e6:.1f} M sq ft)")
    print(f"OSM building=data_center footprints in Loudoun: {len(osm_bld)} buildings, "
          f"{osm_m2 / 1e6:.2f} km2 ({osm_m2 * 10.7639 / 1e6:.1f} M sq ft)")
    levels = pd.to_numeric(osm_bld.get("building:levels"), errors="coerce")
    print(f"  OSM buildings with a levels tag: {levels.notna().sum()}/{len(osm_bld)} "
          f"(median {levels.median():.0f} levels where tagged)")

    env = []
    for src, m2 in (("county_footprints_ge_1000m2", county_m2), ("osm_dc_buildings", osm_m2)):
        for dk, d in DENSITY_KW_M2.items():
            row = {"footprint_source": src, "footprint_m2": round(m2),
                   "density": dk, "kw_per_m2": d, "nameplate_mw": round(m2 * d / 1000)}
            for uk, u in UTILISATION.items():
                row[f"avg_draw_mw_{uk}"] = round(m2 * d / 1000 * u)
            env.append(row)
    envelope = pd.DataFrame(env)
    print("\nEnvelope = footprint x published hyperscale density (Guidi et al. 2026: "
          "1.56 kW/m2 median, IQR 1.11-2.14)\n           x utilisation 0.48-0.70. "
          "Single-storey assumption; multi-storey halls would raise it.")
    print(envelope.drop(columns="kw_per_m2").to_string(index=False))

    # ------------------------------------------------------------ outputs
    S.OUT.mkdir(exist_ok=True)
    epa_out = epa_g.drop(columns=["FacLat", "FacLong"])
    epa_out["best_lon"] = epa_g.to_crs(4326).geometry.x.round(6)
    epa_out["best_lat"] = epa_g.to_crs(4326).geometry.y.round(6)
    pd.DataFrame(epa_out.drop(columns="geometry")).to_csv(
        S.OUT / "a_epa_permits_audited.csv", index=False)
    pd.DataFrame(deq_g.drop(columns="geometry")).to_csv(
        S.OUT / "a_deq_data_centers.csv", index=False)
    pd.DataFrame(parcels.drop(columns="geometry")).to_csv(
        S.OUT / "a_county_dc_parcels.csv", index=False)
    by_year.to_csv(S.OUT / "a_dc_structures_by_year.csv", index=False)
    siting.to_csv(S.OUT / "a_substation_siting_test.csv", index=False)
    envelope.to_csv(S.OUT / "a_mw_envelope.csv", index=False)

    con = duckdb.connect(str(DB))
    save_table(con, "a_epa_permits", epa_out)
    save_table(con, "a_deq_data_centers", deq_g)
    save_table(con, "a_county_dc_parcels", parcels)
    save_table(con, "a_county_dc_structures", structures)
    save_table(con, "a_county_dc_buildings", dc_bld)
    save_table(con, "a_osm_dc_features", osm_lo)
    save_table(con, "a_osm_substations",
               subs_u[["osm_id", "name", "operator", "voltage", "max_kv",
                       "voltage_class", "geometry"]]
               if "operator" in subs_u else subs_u[["osm_id", "max_kv", "voltage_class", "geometry"]])
    save_table(con, "a_dc_structures_by_year", by_year)
    save_table(con, "a_substation_siting_test", siting)
    save_table(con, "a_mw_envelope", envelope)
    con.close()
    print(f"\nSaved tables to {DB} and CSVs to {S.OUT}/a_*.csv")
