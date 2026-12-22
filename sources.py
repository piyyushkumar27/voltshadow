"""Cached fetchers for every external source VoltShadow uses.

Each fetcher writes the raw response under data/raw/ and reuses it on later
runs. Pass refresh=True to force a new download. Nothing here fabricates data:
if a source is unreachable the fetcher raises.
"""
import json
import time
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).parent
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data"

HEADERS = {"User-Agent": "VoltShadow-GridResearch/1.0 (Portfolio Data Project)"}

LOUDOUN_FIPS = "51107"
LOUDOUN_BBOX = (38.84, -77.96, 39.32, -77.32)  # south, west, north, east

ECHO = "https://echodata.epa.gov/echo/air_rest_services"
OVERPASS_MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
LOGIS = "https://logis.loudoun.gov/gis/rest/services"
DEQ_DC = ("https://services2.arcgis.com/SbxFMy5nFd6wmwCw/arcgis/rest/services/"
          "Data_Center_Project/FeatureServer")
EIA930 = "https://www.eia.gov/electricity/gridmonitor/sixMonthFiles"
OPEN_METEO = "https://archive-api.open-meteo.com/v1/archive"


def get_json(method, url, retries=4, timeout=120, **kwargs):
    """HTTP call with exponential backoff; returns parsed JSON."""
    for attempt in range(retries):
        try:
            r = requests.request(method, url, headers=HEADERS, timeout=timeout, **kwargs)
            r.raise_for_status()
            data = r.json()
            if isinstance(data, dict) and "error" in data and "features" not in data:
                raise ValueError(f"API error from {url}: {data['error']}")
            return data
        except (requests.RequestException, ValueError) as e:
            if attempt == retries - 1:
                raise
            wait = 2 ** attempt * 3
            print(f"      ! {type(e).__name__}, retrying in {wait}s...")
            time.sleep(wait)


def cached(name, fetch, refresh=False):
    """Return JSON from data/raw/<name>, calling fetch() only when missing."""
    path = RAW / name
    if path.exists() and not refresh:
        return json.loads(path.read_text())
    data = fetch()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    return data


# --------------------------------------------------------------------------
# US EPA ECHO (federal Clean Air Act facilities)
# --------------------------------------------------------------------------
def epa_air_permits(fips=LOUDOUN_FIPS, refresh=False):
    """All Clean Air Act facilities in a county. Two-step API: QueryID then pages."""
    def fetch():
        meta = get_json("GET", f"{ECHO}.get_facilities",
                        params={"output": "JSON", "p_fips": fips})["Results"]
        qid, expected = meta["QueryID"], int(meta["QueryRows"])
        rows, page = [], 1
        while len(rows) < expected:
            res = get_json("GET", f"{ECHO}.get_qid",
                           params={"output": "JSON", "qid": qid,
                                   "pageno": page, "responseset": 1000})["Results"]
            batch = res.get("Facilities", [])
            if not batch:
                break
            rows.extend(batch)
            page += 1
        if len(rows) != expected:
            raise ValueError(f"EPA said {expected} rows but returned {len(rows)}")
        return rows

    df = pd.DataFrame(cached(f"epa_air_{fips}.json", fetch, refresh))
    df["lat"] = pd.to_numeric(df["FacLat"], errors="coerce")
    df["lon"] = pd.to_numeric(df["FacLong"], errors="coerce")
    return df.dropna(subset=["lat", "lon"]).reset_index(drop=True)


# --------------------------------------------------------------------------
# OpenStreetMap via Overpass (full geometries)
# --------------------------------------------------------------------------
def _overpass(query):
    last_err = None
    for url in OVERPASS_MIRRORS:
        try:
            return get_json("POST", url, timeout=240, data={"data": query})["elements"]
        except (requests.RequestException, ValueError, KeyError) as err:
            last_err = err
            print(f"      ! {url} failed, trying next mirror")
    raise RuntimeError(f"All Overpass mirrors failed: {last_err}")


def osm_data_centers(bbox=LOUDOUN_BBOX, refresh=False):
    """OSM features tagged as data centers, with full polygon geometry."""
    s, w, n, e = bbox
    b = f"({s},{w},{n},{e})"
    query = f"""
    [out:json][timeout:180];
    (
      nwr["telecom"="data_center"]{b};
      nwr["building"="data_center"]{b};
      nwr["man_made"="data_center"]{b};
      nwr["industrial"~"data_cent"]{b};
    );
    out geom tags;
    """
    return cached("osm_datacenters_geom.json", lambda: _overpass(query), refresh)


def osm_substations(bbox=LOUDOUN_BBOX, refresh=False):
    """OSM power substations, with full polygon geometry."""
    s, w, n, e = bbox
    query = f"""
    [out:json][timeout:180];
    nwr["power"="substation"]({s},{w},{n},{e});
    out geom tags;
    """
    return cached("osm_substations_geom.json", lambda: _overpass(query), refresh)


# --------------------------------------------------------------------------
# Loudoun County GIS (LOGIS) - official land use and building footprints
# --------------------------------------------------------------------------
_DC_WHERE = ("LU_USE='COM_DATA_CENTER' OR LU_MULTI_USE_SUBCD1='COM_DATA_CENTER' "
             "OR LU_MULTI_USE_SUBCD2='COM_DATA_CENTER'")


def _arcgis_geojson(layer_url, params):
    """Page through an ArcGIS layer query and return a GeoJSON FeatureCollection."""
    feats, offset = [], 0
    while True:
        page = get_json("GET", f"{layer_url}/query", params={
            "outFields": "*", "outSR": 4326, "f": "geojson",
            "resultOffset": offset, **params})
        batch = page.get("features", [])
        feats.extend(batch)
        if not batch or not page.get("exceededTransferLimit",
                                     page.get("properties", {}).get("exceededTransferLimit")):
            break
        offset += len(batch)
    return {"type": "FeatureCollection", "features": feats}


def loudoun_dc_parcels(refresh=False):
    """Parcels the county classifies as data center land use (polygons)."""
    url = f"{LOGIS}/Projects/BuildOut_LandUse/MapServer/1"
    return cached("loudoun_dc_parcels.geojson",
                  lambda: _arcgis_geojson(url, {"where": _DC_WHERE}), refresh)


def loudoun_dc_structures(refresh=False):
    """Structures the county classifies as data centers (points, with year built)."""
    url = f"{LOGIS}/Projects/BuildOut_LandUse/MapServer/0"
    return cached("loudoun_dc_structures.geojson",
                  lambda: _arcgis_geojson(url, {"where": _DC_WHERE}), refresh)


def loudoun_buildings_on(parcels_fc, refresh=False):
    """County building footprints whose envelope intersects any data center parcel."""
    url = f"{LOGIS}/COL/BaseMapLayers/MapServer/1"

    def fetch():
        from shapely.geometry import shape
        seen, feats = set(), []
        for i, f in enumerate(parcels_fc["features"]):
            w, s, e, n = shape(f["geometry"]).bounds
            fc = _arcgis_geojson(url, {
                "where": "1=1", "geometry": f"{w},{s},{e},{n}",
                "geometryType": "esriGeometryEnvelope", "inSR": 4326,
                "spatialRel": "esriSpatialRelIntersects"})
            for b in fc["features"]:
                oid = b["properties"]["OBJECTID"]
                if oid not in seen:
                    seen.add(oid)
                    feats.append(b)
            if (i + 1) % 25 == 0:
                print(f"      ... buildings for {i + 1}/{len(parcels_fc['features'])} parcels")
        return {"type": "FeatureCollection", "features": feats}

    return cached("loudoun_buildings_near_dc_parcels.geojson", fetch, refresh)


def loudoun_control_structures(refresh=False):
    """County industrial/office structures (points) - comparison group for siting tests."""
    url = f"{LOGIS}/Projects/BuildOut_LandUse/MapServer/0"
    where = "LU_USE IN ('COM_LIGHT_IND_FLEX','COM_OFFICE_GENERAL','COM_HEAVY_IND')"
    return cached("loudoun_control_structures.geojson",
                  lambda: _arcgis_geojson(url, {"where": where}), refresh)


def loudoun_boundary(refresh=False):
    """Loudoun County boundary polygon."""
    url = f"{LOGIS}/COL/CountyBoundary/MapServer/0"
    return cached("loudoun_boundary.geojson",
                  lambda: _arcgis_geojson(url, {"where": "1=1"}), refresh)


def loudoun_power_lines(refresh=False):
    """County 'Major Power Lines' layer (transmission lines with voltage)."""
    url = f"{LOGIS}/COL/Utilities/MapServer/1"
    return cached("loudoun_major_power_lines.geojson",
                  lambda: _arcgis_geojson(url, {"where": "1=1"}), refresh)


# --------------------------------------------------------------------------
# Virginia DEQ - the state regulator's own list of data centers with air permits
# --------------------------------------------------------------------------
def deq_data_centers(refresh=False):
    """DEQ 'Data Center Project' layers 7 (Loudoun) and 8 (Prince William)."""
    def fetch():
        out = {}
        for county, layer in (("Loudoun", 7), ("Prince William", 8)):
            meta = get_json("GET", f"{DEQ_DC}/{layer}", params={"f": "json"})
            q = get_json("GET", f"{DEQ_DC}/{layer}/query",
                         params={"where": "1=1", "outFields": "*",
                                 "returnGeometry": "false", "f": "json"})
            out[county] = {"layer_name": meta["name"],
                           "rows": [f["attributes"] for f in q["features"]]}
        return out

    raw = cached("deq_data_centers.json", fetch, refresh)
    frames = []
    for county, d in raw.items():
        df = pd.DataFrame(d["rows"])
        df["deq_layer"] = d["layer_name"]
        frames.append(df)
    return pd.concat(frames, ignore_index=True)


# --------------------------------------------------------------------------
# EIA-930 sub-region hourly demand (bulk CSV, no key)
# --------------------------------------------------------------------------
def eia930_subregion_files(first=(2018, 2), last=None, refresh=False):
    """Download EIA-930 six-month sub-region files; returns local paths.

    Sub-region reporting starts in the second half of 2018.
    """
    if last is None:
        today = pd.Timestamp.today()
        last = (today.year, 1 if today.month <= 6 else 2)
    folder = RAW / "eia930"
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    year, half = first
    while (year, half) <= last:
        name = f"EIA930_SUBREGION_{year}_{'Jan_Jun' if half == 1 else 'Jul_Dec'}.csv"
        path = folder / name
        is_current = (year, half) == last
        if not path.exists() or (refresh and is_current):
            print(f"      downloading {name}")
            for attempt in range(4):
                try:
                    with requests.get(f"{EIA930}/{name}", headers=HEADERS,
                                      stream=True, timeout=300) as r:
                        r.raise_for_status()
                        if "html" in r.headers.get("content-type", ""):
                            raise ValueError(f"{name} is not published (got HTML)")
                        tmp = path.with_suffix(".part")
                        with open(tmp, "wb") as fh:
                            for chunk in r.iter_content(1 << 20):
                                fh.write(chunk)
                        tmp.rename(path)
                    break
                except requests.RequestException as e:
                    if attempt == 3:
                        raise
                    print(f"      ! {type(e).__name__}, retrying...")
                    time.sleep(2 ** attempt * 3)
        paths.append(path)
        year, half = (year, 2) if half == 1 else (year + 1, 1)
    return paths


# --------------------------------------------------------------------------
# Open-Meteo historical weather (ERA5-based reanalysis, no key)
# --------------------------------------------------------------------------
def open_meteo_hourly(name, lat, lon, start, end, refresh=False):
    """Hourly temperature and humidity in UTC for one point."""
    def fetch():
        time.sleep(1.5)  # stay well inside the free-tier rate limit
        return get_json("GET", OPEN_METEO, timeout=300, params={
            "latitude": lat, "longitude": lon, "start_date": start, "end_date": end,
            "hourly": "temperature_2m,relative_humidity_2m", "timezone": "UTC"})

    raw = cached(f"weather/{name}_{start}_{end}.json", fetch, refresh)
    h = raw["hourly"]
    return pd.DataFrame({
        "station": name,
        "utc_hour_start": pd.to_datetime(h["time"]),
        "temp_c": h["temperature_2m"],
        "rh_pct": h["relative_humidity_2m"],
    })


# --------------------------------------------------------------------------
# Generic file download (bulk spreadsheets and CSVs, no key)
# --------------------------------------------------------------------------
BROWSER_HEADERS = {"User-Agent": ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                                  "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")}


def download(urls, path, refresh=False, headers=HEADERS):
    """Save the first URL that returns a non-HTML body to path; returns path."""
    path = Path(path)
    if path.exists() and not refresh:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    urls = [urls] if isinstance(urls, str) else list(urls)
    last_error = None
    for url in urls:
        for attempt in range(3):
            try:
                time.sleep(1)
                r = requests.get(url, headers=headers, timeout=300)
                r.raise_for_status()
                if "html" in r.headers.get("content-type", ""):
                    raise ValueError(f"not published (got HTML): {url}")
                path.write_bytes(r.content)
                return path
            except ValueError as e:
                last_error = e
                break
            except requests.RequestException as e:
                last_error = e
                time.sleep(2 ** attempt * 3)
    raise RuntimeError(f"could not download {path.name}: {last_error}")


# --------------------------------------------------------------------------
# EIA-861 (annual) and EIA-861M (monthly) retail sales by utility and sector
# --------------------------------------------------------------------------
EIA861 = "https://www.eia.gov/electricity/data/eia861"
EIA861M = "https://www.eia.gov/electricity/data/eia861m"
_SECTOR_COLS = [f"{s}_{m}" for s in ("res", "com", "ind", "tra", "tot")
                for m in ("rev_k", "mwh", "cust")]


def _to_num(df, cols):
    for c in cols:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def eia861_sales(year, refresh=False):
    """Annual sales to ultimate customers, one row per utility x state x part.

    Part A = bundled, B = energy only, C = delivery only, D = bundled by another
    party. Delivered MWh for a wires utility = part A + part C.
    """
    import io
    import zipfile
    path = download([f"{EIA861}/zip/f861{year}.zip", f"{EIA861}/archive/zip/f861{year}.zip"],
                    RAW / "eia861" / f"f861{year}.zip", refresh)
    with zipfile.ZipFile(path) as z:
        raw = pd.read_excel(io.BytesIO(z.read(f"Sales_Ult_Cust_{year}.xlsx")),
                            sheet_name="States", header=None)
    header = raw.iloc[2].astype(str).str.strip().tolist()
    expected = ["Data Year", "Utility Number", "Utility Name", "Part", "Service Type"]
    assert header[:5] == expected and "State" in header[6] and header[8] == "BA Code", header[:9]
    # the 2019 file carries an extra "Short Form" column before the sector blocks
    c = list(raw.iloc[0]).index("RESIDENTIAL")
    assert c in (9, 10) and raw.iloc[0, c + 3] == "COMMERCIAL" \
        and raw.iloc[0, c + 6] == "INDUSTRIAL" and raw.iloc[0, c + 12] == "TOTAL" \
        and raw.iloc[1, c + 1] == "Sales" and raw.shape[1] == c + 15, "sector layout changed"
    df = pd.concat([raw.iloc[3:, :9], raw.iloc[3:, c:]], axis=1)
    df.columns = ["year", "utility_id", "utility_name", "part", "service_type", "data_type",
                  "state", "ownership", "ba_code"] + _SECTOR_COLS
    df = _to_num(df, ["year", "utility_id"] + _SECTOR_COLS)
    return df.dropna(subset=["utility_id", "year"]).reset_index(drop=True)


def eia861m_sales(year, refresh=False):
    """Monthly sales to ultimate customers (bundled service only at utility level).

    Rows with utility_id 88888 are EIA's state totals; 0 is the state adjustment.
    """
    names = ([f"sales_ult_cust_{year}.xlsx"] if year >= 2021 else [f"retail_sales_{year}.xlsx"])
    urls = [f"{EIA861M}/xls/{n}" for n in names] + [f"{EIA861M}/archive/xls/{n}" for n in names]
    is_current = year >= pd.Timestamp.today().year
    path = download(urls, RAW / "eia861m" / names[0], refresh and is_current)
    raw = pd.read_excel(path, sheet_name=0, header=None)
    header = raw.iloc[2].astype(str).str.strip().tolist()
    assert header[:7] == ["Year", "Month", "Utility Number", "Utility Name", "State",
                          "Ownership", "Data Status"], header[:7]
    assert raw.iloc[0, 7] == "RESIDENTIAL" and raw.iloc[0, 10] == "COMMERCIAL" \
        and raw.iloc[0, 13] == "INDUSTRIAL" and raw.iloc[1, 8] == "Sales", "sector layout changed"
    df = raw.iloc[3:].copy()
    df.columns = ["year", "month", "utility_id", "utility_name", "state", "ownership",
                  "data_status"] + _SECTOR_COLS
    df = _to_num(df, ["year", "month", "utility_id"] + _SECTOR_COLS)
    return df.dropna(subset=["utility_id", "year", "month"]).reset_index(drop=True)


# --------------------------------------------------------------------------
# Loudoun County data center dashboard layers (ArcGIS Online, county-maintained)
# --------------------------------------------------------------------------
LOUDOUN_AGOL = "https://services1.arcgis.com/MxjRokvPm7bjslyR/arcgis/rest/services"


def loudoun_dashboard_buildings(refresh=False):
    """County list of data center buildings with gross floor area, permit dates, year built."""
    url = f"{LOUDOUN_AGOL}/Existing_Permitted_Data_Center_Buildings/FeatureServer/0"
    return cached("loudoun_dashboard_buildings.geojson",
                  lambda: _arcgis_geojson(url, {"where": "1=1"}), refresh)


def loudoun_dashboard_parcels(refresh=False):
    """County data center parcels by pipeline status, with existing/proposed square feet."""
    url = f"{LOUDOUN_AGOL}/Data_Center_Parcels/FeatureServer/0"
    return cached("loudoun_dashboard_parcels.geojson",
                  lambda: _arcgis_geojson(url, {"where": "1=1"}), refresh)


def loudoun_county_substations(refresh=False):
    """County substation parcels: approved/existing and proposed."""
    def fetch():
        out = {}
        for key, svc in (("existing", "Substations_Existing/FeatureServer/1"),
                         ("proposed", "Substations_Pipeline_July2/FeatureServer/1")):
            out[key] = _arcgis_geojson(f"{LOUDOUN_AGOL}/{svc}", {"where": "1=1"})
        return out
    return cached("loudoun_county_substations.json", fetch, refresh)


def loudoun_vacant_industrial(refresh=False):
    """Vacant industrial parcels. Owner names are not requested."""
    url = f"{LOUDOUN_AGOL}/Industrial_and_Substations/FeatureServer/0"
    fields = "OBJECTID,LU_PIN,LU_GIS_ACRE,LU_LEGAL_ACRE,LU_DISPLAY,OWNERSHIP"
    return cached("loudoun_vacant_industrial.geojson",
                  lambda: _arcgis_geojson(url, {"where": "1=1", "outFields": fields}), refresh)


# --------------------------------------------------------------------------
# Wholesale prices: EIA wholesale-market files, PJM capacity auctions, Henry Hub
# --------------------------------------------------------------------------
EIA_WHOLESALE = "https://www.eia.gov/electricity/wholesalemarkets/csv"
PJM_RPM = "https://www.pjm.com/-/media/DotCom/markets-ops/rpm/rpm-auction-info"
HENRY_HUB_DAILY = "https://www.eia.gov/dnav/ng/hist_xls/RNGWHHDd.xls"
PJM_DATAMINER = "https://api.pjm.com/api/v1"


def eia_pjm_da_zone_lmp(year, refresh=False):
    """Path of EIA's hourly PJM day-ahead zonal LMP file for one year (LMP + components)."""
    return download(f"{EIA_WHOLESALE}/pjm_lmp_da_hr_zones_{year}.csv",
                    RAW / "eia_wholesale" / f"pjm_lmp_da_hr_zones_{year}.csv", refresh)


def pjm_bra_workbook(delivery_year, refresh=False):
    """Path of PJM's Base Residual Auction results workbook, e.g. delivery_year='2025-2026'."""
    start = int(delivery_year[:4])
    if start == 2019:
        urls, ext = [f"{PJM_RPM}/{delivery_year}-base-residual-auction-results-xls.xls"], "xls"
    elif start == 2020:
        urls, ext = [f"{PJM_RPM}/{delivery_year}-base-residual-auction-results.xlsx"], "xlsx"
    else:
        urls = [f"{PJM_RPM}/{delivery_year}/{delivery_year}-base-residual-auction-results.xlsx",
                f"{PJM_RPM}/{delivery_year}/{delivery_year}-bra-results.xlsx"]
        ext = "xlsx"
    return download(urls, RAW / "pjm_rpm" / f"{delivery_year}.{ext}", refresh,
                    headers=BROWSER_HEADERS)


def henry_hub_daily(refresh=False):
    """Henry Hub natural gas spot price, daily, $/MMBtu (EIA series RNGWHHD)."""
    path = download(HENRY_HUB_DAILY, RAW / "henry_hub_daily.xls", refresh)
    raw = pd.read_excel(path, sheet_name="Data 1", header=None)
    assert "Henry Hub" in str(raw.iloc[2, 1]), raw.iloc[2].tolist()
    df = raw.iloc[3:, :2].copy()
    df.columns = ["date", "henry_hub_usd_mmbtu"]
    df["date"] = pd.to_datetime(df["date"])
    df["henry_hub_usd_mmbtu"] = pd.to_numeric(df["henry_hub_usd_mmbtu"], errors="coerce")
    return df.dropna().reset_index(drop=True)
