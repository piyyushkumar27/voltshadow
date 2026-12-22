"""VoltShadow Mission 1: cross-reference EPA air permits with grid substations.

Pulls live data (no API keys) from:
  - US EPA ECHO Clean Air Act facility search
  - OpenStreetMap Overpass (power substations + mapped data centers)

Raw responses are cached under data/raw/ so re-runs don't hit the APIs.
Pass --refresh to force a new download.
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

HEADERS = {"User-Agent": "VoltShadow-GridResearch/1.0 (Portfolio Data Project)"}
ECHO = "https://echodata.epa.gov/echo/air_rest_services"
OVERPASS_MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

RAW = Path(__file__).parent / "data" / "raw"
OUT = Path(__file__).parent / "data"

LOUDOUN_FIPS = "51107"
LOUDOUN_BBOX = (38.84, -77.96, 39.32, -77.32)  # south, west, north, east

DC_NAICS = "518210"          # Computing Infrastructure Providers / Data Processing
NEAR_SUBSTATION_KM = 1.5
NEAR_MAPPED_DC_KM = 0.3


def get_json(method, url, retries=4, **kwargs):
    """HTTP call with exponential backoff; returns parsed JSON."""
    for attempt in range(retries):
        try:
            r = requests.request(method, url, headers=HEADERS, timeout=90, **kwargs)
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as e:
            if attempt == retries - 1:
                raise
            wait = 2 ** attempt * 3
            print(f"      ! {type(e).__name__}, retrying in {wait}s...")
            time.sleep(wait)


def fetch_epa_air_permits(fips=LOUDOUN_FIPS, refresh=False):
    """All Clean Air Act facilities in a county (by FIPS) from EPA ECHO.

    ECHO is a two-step API: get_facilities returns a QueryID + row count,
    get_qid pages through the actual facility rows.
    """
    cache = RAW / f"epa_air_{fips}.json"
    if cache.exists() and not refresh:
        print(f"[1/3] EPA air permits: using cache {cache.name}")
        facilities = json.loads(cache.read_text())
    else:
        print(f"[1/3] Querying US EPA Clean Air Act facilities for FIPS {fips}...")
        meta = get_json("GET", f"{ECHO}.get_facilities",
                        params={"output": "JSON", "p_fips": fips})["Results"]
        qid, expected = meta["QueryID"], int(meta["QueryRows"])

        facilities, page = [], 1
        while len(facilities) < expected:
            res = get_json("GET", f"{ECHO}.get_qid",
                           params={"output": "JSON", "qid": qid,
                                   "pageno": page, "responseset": 1000})["Results"]
            batch = res.get("Facilities", [])
            if not batch:
                break
            facilities.extend(batch)
            page += 1

        if len(facilities) != expected:
            raise ValueError(f"EPA said {expected} rows but returned {len(facilities)}")
        RAW.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(facilities))

    df = pd.DataFrame(facilities)
    required = {"AIRName", "AIRNAICS", "FacLat", "FacLong", "AIRStatus", "AIRPrograms"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"EPA schema changed, missing columns: {sorted(missing)}")

    df["lat"] = pd.to_numeric(df["FacLat"], errors="coerce")
    df["lon"] = pd.to_numeric(df["FacLong"], errors="coerce")
    n_total = len(df)
    df = df.dropna(subset=["lat", "lon"]).copy()
    print(f"      -> {n_total} facilities, {len(df)} with GPS coordinates")
    return df


def fetch_osm_grid_infrastructure(bbox=LOUDOUN_BBOX, refresh=False):
    """Power substations and mapped data centers from OpenStreetMap."""
    cache = RAW / "osm_grid_loudoun.json"
    if cache.exists() and not refresh:
        print(f"[2/3] OSM infrastructure: using cache {cache.name}")
        elements = json.loads(cache.read_text())
    else:
        print("[2/3] Mapping substations & data centers via Overpass API...")
        s, w, n, e = bbox
        query = f"""
        [out:json][timeout:90];
        (
          nwr["power"="substation"]({s},{w},{n},{e});
          nwr["telecom"="data_center"]({s},{w},{n},{e});
          nwr["building"="data_center"]({s},{w},{n},{e});
        );
        out center tags;
        """
        last_err = None
        for url in OVERPASS_MIRRORS:
            try:
                elements = get_json("POST", url, data={"data": query})["elements"]
                break
            except (requests.RequestException, ValueError, KeyError) as err:
                last_err = err
                print(f"      ! {url} failed, trying next mirror")
        else:
            raise RuntimeError(f"All Overpass mirrors failed: {last_err}")
        RAW.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(elements))

    rows = []
    for el in elements:
        tags = el.get("tags", {})
        center = el.get("center", {})
        rows.append({
            "osm_type": el.get("type"),
            "osm_id": el.get("id"),
            "type": "substation" if tags.get("power") == "substation" else "mapped_datacenter",
            "name": tags.get("name"),
            "operator": tags.get("operator"),
            "voltage": tags.get("voltage"),
            "substation_kind": tags.get("substation"),
            "lat": el.get("lat", center.get("lat")),
            "lon": el.get("lon", center.get("lon")),
        })
    df = pd.DataFrame(rows).dropna(subset=["lat", "lon"])
    df = df.drop_duplicates(subset=["osm_type", "osm_id"])
    subs = df[df["type"] == "substation"].reset_index(drop=True)
    dcs = df[df["type"] == "mapped_datacenter"].reset_index(drop=True)
    print(f"      -> {len(subs)} substations, {len(dcs)} mapped data center features")
    return subs, dcs


def nearest_km(lat1, lon1, lat2, lon2):
    """Haversine distance (km) from each point in set 1 to its nearest point in set 2."""
    R = 6371.0
    lat1, lon1 = np.radians(lat1)[:, None], np.radians(lon1)[:, None]
    lat2, lon2 = np.radians(lat2)[None, :], np.radians(lon2)[None, :]
    a = (np.sin((lat2 - lat1) / 2) ** 2
         + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2)
    d = 2 * R * np.arcsin(np.sqrt(a))
    return d.min(axis=1), d.argmin(axis=1)


def max_voltage_kv(v):
    """OSM voltage tags look like '230000;34500' -> 230.0 (kV)."""
    if not isinstance(v, str):
        return np.nan
    nums = [float(x) for x in v.replace(",", ";").split(";") if x.strip().replace(".", "").isdigit()]
    return max(nums) / 1000 if nums else np.nan


def classify(permits):
    """Label each permit. Categories are investigative leads, not conclusions."""
    codes = permits["AIRNAICS"].fillna("").str.split()
    permits["naics_primary"] = codes.str[0]
    permits["has_dc_naics"] = codes.apply(lambda c: DC_NAICS in c)
    permits["has_real_estate_naics"] = codes.apply(lambda c: any(x.startswith("531") for x in c))
    permits["naics_missing"] = codes.str.len() == 0

    near_sub = permits["dist_to_substation_km"] <= NEAR_SUBSTATION_KM
    near_dc = permits["dist_to_mapped_dc_km"] <= NEAR_MAPPED_DC_KM

    permits["category"] = np.select(
        [
            permits["has_dc_naics"],
            near_dc,
            near_sub & (permits["has_real_estate_naics"] | permits["naics_missing"]),
            near_sub,
        ],
        [
            "A_DECLARED_DATA_CENTER",        # reports NAICS 518210
            "B_UNDECLARED_ON_DC_FOOTPRINT",  # no 518210, but sits on an OSM-mapped data center
            "C_NEAR_SUBSTATION_OPAQUE_NAICS",  # real-estate or blank NAICS near a substation
            "D_NEAR_SUBSTATION_OTHER",       # near a substation, ordinary NAICS
        ],
        default="E_OTHER",
    )
    return permits


if __name__ == "__main__":
    refresh = "--refresh" in sys.argv
    pd.set_option("display.width", 220)
    pd.set_option("display.max_colwidth", 44)

    permits = fetch_epa_air_permits(refresh=refresh)
    substations, mapped_dcs = fetch_osm_grid_infrastructure(refresh=refresh)
    substations["max_kv"] = substations["voltage"].apply(max_voltage_kv)

    print("[3/3] Cross-referencing air permits against grid infrastructure...")
    km, idx = nearest_km(permits["lat"].values, permits["lon"].values,
                         substations["lat"].values, substations["lon"].values)
    permits["dist_to_substation_km"] = km.round(2)
    permits["nearest_substation"] = substations["name"].values[idx]
    permits["nearest_substation_kv"] = substations["max_kv"].values[idx]

    km_dc, _ = nearest_km(permits["lat"].values, permits["lon"].values,
                          mapped_dcs["lat"].values, mapped_dcs["lon"].values)
    permits["dist_to_mapped_dc_km"] = km_dc.round(2)

    permits = classify(permits)

    print("\n================ VOLTSHADOW DAY-1 RECON REPORT ================")
    print(f"Permits: {len(permits)} | Operating: {(permits['AIRStatus'] == 'Operating').sum()}")
    print("\n-- Category counts (all statuses / operating only) --")
    counts = pd.DataFrame({
        "all": permits["category"].value_counts(),
        "operating": permits.loc[permits["AIRStatus"] == "Operating", "category"].value_counts(),
    }).fillna(0).astype(int).sort_index()
    print(counts.to_string())

    show = ["AIRName", "AIRCity", "AIRNAICS", "AIRStatus", "AIRClassification",
            "dist_to_substation_km", "dist_to_mapped_dc_km"]
    for cat in ["B_UNDECLARED_ON_DC_FOOTPRINT", "C_NEAR_SUBSTATION_OPAQUE_NAICS"]:
        sub = permits[permits["category"] == cat].sort_values("dist_to_mapped_dc_km")
        print(f"\n--- {cat} ({len(sub)} rows, showing up to 25) ---")
        print(sub[show].head(25).to_string(index=False))

    OUT.mkdir(exist_ok=True)
    permits.to_csv(OUT / "loudoun_voltshadow_recon.csv", index=False)
    substations.to_csv(OUT / "loudoun_substations.csv", index=False)
    mapped_dcs.to_csv(OUT / "loudoun_mapped_datacenters.csv", index=False)
    print(f"\nSaved: {OUT/'loudoun_voltshadow_recon.csv'} (+ substations, mapped data centers)")
