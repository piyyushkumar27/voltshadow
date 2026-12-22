"""VoltShadow command center.

    streamlit run app.py

Reads only data/app/*.parquet (written by prepare_app_data.py). No database, no network
calls from Python. The street background of the tab 1 map is CARTO's Positron style, which
the viewer's browser loads from basemaps.cartocdn.com.
"""
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st
from plotly.subplots import make_subplots

import flex_model as fm

ROOT = Path(__file__).parent
APP = ROOT / "data" / "app"

ZONE = "DOM"
PEERS = ["BC", "PEP", "PL", "AE"]
BASE_YEAR, END_YEAR, PARTIAL_YEAR = 2019, 2025, 2026
SIM_YEAR = 2025
BASEMAP = "carto-positron"      # CARTO tiles; OpenStreetMap's own tile server refuses embedded previews
VIEW_NAICS = "NAICS 518210 Filter Only"
VIEW_TRUTH = "State + County Ground Truth"
WEEK_SIZING = "The stretch that sizes the battery"
WEEK_ENERGY = "The week with the most energy above the limit"

RED, AMBER, BLUE, GREEN, PURPLE = "#b5341f", "#d98e04", "#2b6cb0", "#1b7837", "#6b4c9a"
DARK, GREY, LIGHT, INK = "#222222", "#8c8c8c", "#c9c9c9", "#31333f"
NAICS_TITLE = {
    "518210": "data processing and hosting",
    "541513": "computer facilities management",
    "541511": "custom computer programming",
    "517110": "wired telecom carriers",
    "517111": "wired telecom carriers",
    "517112": "wireless telecom carriers",
    "611310": "colleges and universities",
}

st.set_page_config(page_title="VoltShadow", page_icon=":zap:", layout="wide")

# One shared Plotly look for every display figure: transparent paper, warm muted
# gridlines, consistent sans font and the existing arm colours. Layout only — no
# figure data or chart geometry is touched.
pio.templates["voltshadow"] = go.layout.Template(layout=dict(
    paper_bgcolor="rgba(0,0,0,0)",
    plot_bgcolor="rgba(0,0,0,0)",
    font=dict(family="Arial, Helvetica, sans-serif", size=13, color=INK),
    colorway=[RED, AMBER, BLUE, GREEN, PURPLE],
    xaxis=dict(gridcolor="#e5ded2", zerolinecolor="#cfc5b6",
               tickfont=dict(size=11, color="#5d554d")),
    yaxis=dict(gridcolor="#e5ded2", zerolinecolor="#cfc5b6",
               tickfont=dict(size=11, color="#5d554d")),
    legend=dict(font=dict(size=11, color="#5d554d")),
    title=dict(font=dict(size=15, color=INK)),
))

# Presentation-only CSS: ivory editorial rhythm, styled metric cards, hairline
# dividers, tab-bar polish and narrow-viewport stacking. No animation beyond a
# 150 ms border transition, disabled under prefers-reduced-motion.
PAGE_CSS = """
<style>
.block-container { max-width: 1100px; padding-top: 1.8rem; padding-bottom: 3rem; }
html, body, .stApp { overflow-x: hidden; }
header[data-testid="stHeader"] { background: transparent; }

.vs-hero {
  background: linear-gradient(105deg, rgba(181,52,31,0.075), rgba(250,248,244,0) 72%);
  border-left: 3px solid #b5341f;
  border-radius: 0 6px 6px 0;
  padding: 14px 20px 16px;
  margin: 0 0 16px;
}
.vs-kicker {
  font-size: 0.68rem; font-weight: 700; letter-spacing: 0.16em;
  text-transform: uppercase; color: #8a6f61; margin: 0 0 6px;
}
.vs-title {
  font-size: 2.0rem !important; font-weight: 700 !important;
  letter-spacing: -0.025em; line-height: 1.2; color: #24211e !important;
  margin: 0 0 8px !important;
}
.vs-subtitle { font-size: 0.95rem; line-height: 1.5; color: #3a352f; margin: 0 0 6px !important; }
.vs-source { font-size: 0.76rem; line-height: 1.45; color: #6e6359; margin: 0 !important; }

[data-testid="stTabs"] { margin-top: 8px; }
[data-testid="stTabs"] [role="tab"] {
  font-size: 0.82rem; font-weight: 600; letter-spacing: 0.01em;
  padding: 8px 14px; color: #6e6359;
}
[data-testid="stTabs"] [aria-selected="true"] {
  color: #b5341f; border-bottom: 2px solid #b5341f;
}

[data-testid="stMetric"] {
  background: #ffffff; border: 1px solid #e2dacd; border-radius: 6px;
  padding: 12px 14px; transition: border-color 150ms ease;
}
[data-testid="stMetric"]:hover { border-color: #b5341f; }
[data-testid="stMetricLabel"] {
  font-size: 0.66rem !important; font-weight: 700 !important;
  text-transform: uppercase; letter-spacing: 0.09em;
  color: #6e6359 !important;
}
[data-testid="stMetricValue"] {
  font-size: 1.6rem !important; font-weight: 700 !important;
  font-variant-numeric: tabular-nums; letter-spacing: -0.02em;
  color: #24211e !important;
}
[data-testid="stMetricDelta"] { font-size: 0.74rem !important; color: #6e6359 !important; }

[data-testid="stSubheader"] { margin-top: 24px !important; margin-bottom: 8px !important; }
h2, h3, h4 { letter-spacing: -0.015em; }
hr { border: 0; border-top: 1px solid #e2dacd !important; margin: 24px 0 !important; }
[data-testid="stCaptionContainer"] { margin: 8px 0 16px !important; }
.js-plotly-plot .xtick text, .js-plotly-plot .ytick text,
[data-testid="stDataFrame"], [data-testid="stTable"] { font-variant-numeric: tabular-nums; }
[data-testid="stDataFrame"], [data-testid="stTable"] { max-width: 100%; overflow-x: auto; }

@media (max-width: 640px) {
  .block-container { padding: 1rem 0.75rem 2rem; }
  .vs-title { font-size: 1.45rem !important; }
  [data-testid="stHorizontalBlock"] { flex-wrap: wrap; gap: 8px; }
  [data-testid="column"] { min-width: 0; flex: 1 1 100%; }
  [data-testid="stMetric"] { width: 100%; }
  [data-testid="stMetricValue"] { font-size: 1.35rem !important; }
  [data-testid="stTabs"] [role="tab"] { font-size: 0.74rem; padding: 8px; }
}
@media (prefers-reduced-motion: reduce) {
  [data-testid="stMetric"] { transition: none !important; }
}
</style>
"""

HERO_HTML = f"""
<div class="vs-hero">
  <div class="vs-kicker">PJM GRID AUDIT · 2019–2025</div>
  <h1 class="vs-title">VoltShadow — Northern Virginia's data center load, measured</h1>
  <p class="vs-subtitle">Public permits, hourly PJM load and retail sales for Loudoun County's
    "Data Center Alley" and the Dominion zone — a measured divergence, not proof of what caused it.</p>
  <p class="vs-source">Live data source: EPA ECHO, Virginia DEQ, Loudoun County GIS, OpenStreetMap,
    EIA-930/861 and PJM auction workbooks, read from compact exports in data/app/.</p>
</div>
"""


# ------------------------------------------------------------------ data access
@st.cache_data(show_spinner=False)
def table(name: str) -> pd.DataFrame:
    return pd.read_parquet(APP / f"{name}.parquet")


@st.cache_data(show_spinner=False)
def profile(year: int = SIM_YEAR):
    """Measured hourly DOM load for one year: MW, hours since the first row, local start time."""
    h = table("dom_hourly")
    a = h[h["year"] == year]
    return a["demand_mw"].to_numpy(float), a["hour_index"].to_numpy(), a["local_start"].to_numpy()


@st.cache_data(show_spinner=False, max_entries=600)
def simulate(growth_mw: int, k: int) -> dict:
    """Solve the battery programme live for one slider position and keep two 168-hour windows."""
    load, clock, when = profile()
    limit = float(load.max())
    t0 = time.perf_counter()
    r = fm.solve(load, growth_mw, limit, k=k)
    solve_ms = (time.perf_counter() - t0) * 1000
    span = fm.sizing_span(r["soc"], r["bess_mw"])
    centre = (span[0] + span[1]) // 2 if span else int(np.argmax(load))
    starts = {WEEK_SIZING: fm.window_start(centre, len(load)),
              WEEK_ENERGY: fm.worst_week_start(load, growth_mw, limit)}
    weeks = {}
    for name, s in starts.items():
        w = slice(s, s + 168)
        weeks[name] = {"when": when[w], "load": load[w], "net": r["net"][w], "shed": r["shed"][w],
                       "charge": r["charge"][w], "discharge": r["discharge"][w], "soc": r["soc"][w]}
    out = {key: r[key] for key in ("bess_mw", "bess_gwh", "discharge_gwh", "discharge_hours",
                                   "equivalent_full_cycles", "shed_gwh", "shed_hours", "max_net_mw")}
    out.update(fm.exceedance_summary(load, clock, growth_mw, limit))
    out.update(limit=limit, n_hours=len(load), solve_ms=solve_ms, weeks=weeks,
               span=(when[span[0]], when[span[1]]) if span else None)
    return out


# ------------------------------------------------------------------ small helpers
def short(name: str) -> str:
    return re.sub(r"\s+(substation|switching station)", "", name, flags=re.I)


def style(fig, title=None, height=380, legend_y=-0.2, **layout):
    fig.update_layout(
        template="voltshadow", height=height, font=dict(size=13, color=INK),
        margin=dict(l=10, r=10, t=56 if title else 36, b=10),
        title=dict(text=title, font=dict(size=15), x=0, xanchor="left") if title else None,
        legend=dict(orientation="h", y=legend_y, x=0), **layout)
    return fig


def show(fig, key, **config):
    st.plotly_chart(fig, width="stretch", key=key, theme=None,
                    config={"displayModeBar": False, **config})


def metric(col, label, value, note):
    col.metric(label, value, note, delta_color="off", delta_arrow="off", border=True)


def day(ts, fmt="%d %b %Y") -> str:
    """Date text without a leading zero on the day (portable, unlike %-d)."""
    return pd.Timestamp(ts).strftime(fmt).lstrip("0")


def year_labels(years):
    return [f"{y}*" if y == PARTIAL_YEAR else str(y) for y in years]


def one(df, **where):
    """The single row of df matching column=value pairs."""
    mask = np.ones(len(df), dtype=bool)
    for col, val in where.items():
        mask &= (df[col] == val).to_numpy()
    assert mask.sum() == 1, (where, int(mask.sum()))
    return df[mask].iloc[0]


# ================================================================== TAB 1
@st.cache_data(show_spinner=False)
def audit_numbers() -> dict:
    epa, deq, par = table("epa_permits"), table("deq_sites"), table("dc_parcels")
    far = table("floor_area_ratio")
    off = deq["epa_deq_offset_m"]
    missed = deq[~deq["has_518210"]]
    far_off = deq[off > 2000]
    per_point = far_off.groupby([far_off["epa_lat"].round(4), far_off["epa_lon"].round(4)])["site_name"].transform("size")
    shared, shared_points = per_point > 1, (far_off[per_point > 1][["epa_lat", "epa_lon"]].round(4)
                                           .drop_duplicates().shape[0])
    return {
        "permits": len(epa), "operating": int(epa["operating"].sum()),
        "real_estate": int(epa["has_real_estate_naics"].sum()),
        "coded": int(epa["has_518210"].sum()),
        "coded_not_state": int((epa["has_518210"] & ~epa["on_deq_dc_list"]).sum()),
        "sites": len(deq), "caught": int(deq["has_518210"].sum()), "missed": len(missed),
        "missed_pct": 100 * len(missed) / len(deq),
        "missed_codes": missed["epa_naics"].value_counts().to_dict(),
        "offset_p25": off.quantile(0.25), "offset_median": off.median(),
        "offset_p75": off.quantile(0.75), "offset_max": off.max(),
        "over_2km": int((off > 2000).sum()),
        "over_2km_shared": int(shared.sum()), "over_2km_shared_points": int(shared_points),
        "deq_on_parcel": int(deq["deq_on_dc_parcel"].sum()),
        "epa_on_parcel": int(deq["epa_on_dc_parcel"].sum()),
        "parcels": len(par), "parcel_acres": par["acres"].sum(),
        "structures": int(par["n_structures"].sum()),
        "parcels_no_permit_100m": int((par["dist_nearest_dc_permit_m"] > 100).sum()),
        "far_all": far["gfa_m2"].sum() / far["footprint_m2"].sum(),
        "far_before": far.loc[far["year_built"] < 2020, "floor_area_ratio"].median(),
        "far_from": far.loc[far["year_built"] >= 2020, "floor_area_ratio"].median(),
        "far_n_before": int((far["year_built"] < 2020).sum()),
        "far_n_from": int((far["year_built"] >= 2020).sum()),
    }


@st.cache_data(show_spinner=False)
def audit_map(view: str, kv: str, parcels_on: bool, vectors_on: bool, buildings_on: bool):
    fig = go.Figure()
    epa, deq = table("epa_permits"), table("deq_sites")

    if view == VIEW_TRUTH and parcels_on:
        v, par = table("dc_parcel_vertices"), table("dc_parcels")
        lon, lat = [], []
        for _, g in v.groupby(["pin", "part"], sort=False):
            lon += g["lon"].tolist() + [None]
            lat += g["lat"].tolist() + [None]
        fig.add_trace(go.Scattermap(
            lon=lon, lat=lat, mode="lines", fill="toself", fillcolor="rgba(107,76,154,0.28)",
            line=dict(color=PURPLE, width=1), hoverinfo="skip",
            name=f"County data center parcels ({len(par)})"))
        fig.add_trace(go.Scattermap(
            lon=par["lon"], lat=par["lat"], mode="markers", marker=dict(size=7, color=PURPLE, opacity=0.01),
            customdata=np.stack([par["acres"], par["n_structures"].fillna(0), par["site_name"],
                                 par["dist_site_m"]], axis=1),
            hovertemplate=("County data center parcel<br>%{customdata[0]:.1f} acres, "
                           "%{customdata[1]:.0f} structures<br>nearest ≥115 kV site: %{customdata[2]} "
                           "(%{customdata[3]:,.0f} m)<extra></extra>"),
            showlegend=False))

    if view == VIEW_TRUTH and buildings_on:
        b = table("county_dc_buildings")
        for status, colour in (("BUILT", "#4a4a4a"), ("UNDER CONSTRUCTION", AMBER)):
            d = b[b["built_status"] == status]
            fig.add_trace(go.Scattermap(
                lon=d["lon"], lat=d["lat"], mode="markers", marker=dict(size=5, color=colour),
                customdata=np.stack([d["year_built"], d["gfa_m2"]], axis=1),
                hovertemplate=(f"County building record, {status.lower()}<br>year %{{customdata[0]:.0f}}, "
                               "%{customdata[1]:,.0f} m² floor area<extra></extra>"),
                name=f"County building records, {status.lower()} ({len(d)})"))

    if kv != "Hide":
        subs = table("substations")
        classes = [(subs["max_kv"] >= 230, DARK, 10, "Substations 230 kV and above")]
        if kv == "115 kV and above":
            classes.append(((subs["max_kv"] >= 115) & (subs["max_kv"] < 230), GREY, 9, "Substations 115–229 kV"))
        for mask, colour, size, label in classes:
            d = subs[mask]
            fig.add_trace(go.Scattermap(
                lon=d["lon"], lat=d["lat"], mode="markers", marker=dict(size=size, color=colour),
                customdata=np.stack([d["name"].fillna("unnamed"), d["voltage"].fillna("?"),
                                     d["operator"].fillna("not tagged")], axis=1),
                hovertemplate=("%{customdata[0]}<br>OSM voltage tag: %{customdata[1]} V<br>"
                               "operator: %{customdata[2]}<extra></extra>"),
                name=f"{label} ({len(d)}, OpenStreetMap)"))

    if view == VIEW_NAICS:
        coded = epa[epa["has_518210"]]
        for on_list, colour, label in ((True, BLUE, "also on the state data center list"),
                                       (False, "#7fb3e6", "not on the state list")):
            d = coded[coded["on_deq_dc_list"] == on_list]
            fig.add_trace(go.Scattermap(
                lon=d["epa_lon"], lat=d["epa_lat"], mode="markers", marker=dict(size=11, color=colour),
                customdata=np.stack([d["name"], d["naics"], d["status"]], axis=1),
                hovertemplate=("%{customdata[0]}<br>NAICS %{customdata[1]}<br>%{customdata[2]}"
                               "<br>EPA coordinate<extra></extra>"),
                name=f"EPA permits coded 518210, {label} ({len(d)})"))
    else:
        if vectors_on:
            for far_off, colour, label in ((False, AMBER, "2 km or less"), (True, RED, "more than 2 km")):
                d = deq[(deq["epa_deq_offset_m"] > 2000) == far_off]
                lon, lat = [], []
                for r in d.itertuples():
                    lon += [r.epa_lon, r.deq_lon, None]
                    lat += [r.epa_lat, r.deq_lat, None]
                fig.add_trace(go.Scattermap(
                    lon=lon, lat=lat, mode="lines", line=dict(color=colour, width=2), hoverinfo="skip",
                    name=f"EPA → state coordinate, {label} ({len(d)})"))
            fig.add_trace(go.Scattermap(
                lon=deq["epa_lon"], lat=deq["epa_lat"], mode="markers",
                marker=dict(size=6, color="#7a4a00"),
                customdata=np.stack([deq["site_name"], deq["epa_deq_offset_m"]], axis=1),
                hovertemplate=("EPA coordinate for %{customdata[0]}<br>%{customdata[1]:,.0f} m from "
                               "the state coordinate<extra></extra>"),
                name="EPA coordinate of the same permit"))
        for has, colour, label in ((True, GREEN, "carries NAICS 518210"),
                                   (False, RED, "no NAICS 518210 (missed by the filter)")):
            d = deq[deq["has_518210"] == has]
            fig.add_trace(go.Scattermap(
                lon=d["deq_lon"], lat=d["deq_lat"], mode="markers", marker=dict(size=11, color=colour),
                customdata=np.stack([d["site_name"], d["epa_naics"], d["epa_deq_offset_m"],
                                     np.where(d["deq_on_dc_parcel"], "yes", "no")], axis=1),
                hovertemplate=("%{customdata[0]}<br>NAICS at EPA: %{customdata[1]}<br>EPA coordinate is "
                               "%{customdata[2]:,.0f} m away<br>on a county data center parcel: "
                               "%{customdata[3]}<extra></extra>"),
                name=f"State-confirmed data center, {label} ({len(d)})"))

    fig.update_layout(
        map=dict(style=BASEMAP, center=dict(lat=38.995, lon=-77.475), zoom=10.6),
        height=640, margin=dict(l=0, r=0, t=0, b=0), font=dict(size=13),
        legend=dict(orientation="h", y=-0.02, yanchor="top", x=0))
    return fig


@st.cache_data(show_spinner=False)
def audit_charts():
    deq, far = table("deq_sites"), table("floor_area_ratio")
    n = audit_numbers()

    codes = pd.Series(n["missed_codes"]).sort_values()
    labels = [" / ".join(f"{c}" for c in k.split()) + f"<br>{NAICS_TITLE.get(k.split()[0], '')}" for k in codes.index]
    f1 = go.Figure(go.Bar(x=codes.to_numpy(), y=labels, orientation="h", marker_color=RED,
                          text=codes.to_numpy(), textposition="outside", hoverinfo="skip"))
    style(f1, f"NAICS codes of the {n['missed']} missed sites", height=360)
    f1.update_xaxes(title="permits", range=[0, codes.max() * 1.15])

    d = deq.sort_values("epa_deq_offset_m").reset_index(drop=True)
    over = d["epa_deq_offset_m"] > 2000
    f2 = go.Figure()
    for mask, colour, label in ((~over, AMBER, "2 km or less"), (over, RED, "more than 2 km")):
        f2.add_trace(go.Scatter(
            x=d.index[mask] + 1, y=d.loc[mask, "epa_deq_offset_m"], mode="markers",
            marker=dict(color=colour, size=8), name=f"{label} ({int(mask.sum())})",
            text=d.loc[mask, "site_name"], hovertemplate="%{text}<br>%{y:,.0f} m<extra></extra>"))
    for y, text in ((n["offset_median"], f"median {n['offset_median']:,.0f} m"), (2000, "2 km")):
        f2.add_trace(go.Scatter(x=[0, len(d) + 1], y=[y, y], mode="lines", showlegend=False, hoverinfo="skip",
                                line=dict(color=DARK, width=1, dash="dot")))
        f2.add_annotation(x=1, y=np.log10(y), text=text, showarrow=False, xanchor="left", yanchor="bottom")
    style(f2, f"EPA vs state coordinate, {len(d)} sites sorted", height=360)
    f2.update_yaxes(type="log", title="offset, metres (log scale)")
    f2.update_xaxes(title="site rank by offset")

    f3 = go.Figure()
    dated = far.dropna(subset=["year_built"])
    f3.add_trace(go.Scatter(
        x=dated["year_built"], y=dated["floor_area_ratio"], mode="markers",
        marker=dict(color=PURPLE, size=7, opacity=0.55), name="one building footprint",
        hovertemplate="built %{x:.0f}<br>floor area ÷ footprint = %{y:.2f}<extra></extra>"))
    x0, x1 = dated["year_built"].min() - 0.5, dated["year_built"].max() + 0.5
    for xa, xb, val, label in ((x0, 2019.5, n["far_before"], f"median {n['far_before']:.2f} before 2020"),
                               (2019.5, x1, n["far_from"], f"median {n['far_from']:.2f} from 2020")):
        f3.add_trace(go.Scatter(x=[xa, xb], y=[val, val], mode="lines", line=dict(color=DARK, width=3),
                                name=label, hoverinfo="skip"))
    style(f3, "Floor area ÷ footprint, by year built", height=360)
    f3.update_yaxes(title="floor area ratio")
    f3.update_xaxes(title="year built (county record)")
    return f1, f2, f3


@st.fragment
def tab_audit():
    n = audit_numbers()
    st.subheader("Which Loudoun air permits are data centers, and where are they?")
    st.markdown(
        f"EPA's ECHO register lists **{n['permits']} Clean Air Act permits** in Loudoun County "
        f"({n['operating']} operating). Virginia DEQ separately publishes **{n['sites']} permitted data "
        f"center sites**, and the county tags **{n['parcels']} parcels** ({n['parcel_acres']:,.0f} acres) as "
        "data center land. This tab checks the federal register against those two local sources. "
        "All counts are direct tallies of public records.")

    m = st.columns(5)
    metric(m[0], "State sites without NAICS 518210", f"{n['missed']} of {n['sites']}",
                f"{n['missed_pct']:.0f}% blind spot")
    metric(m[1], "Median EPA-vs-state offset", f"{n['offset_median']:,.0f} m",
                f"p75 {n['offset_p75']:,.0f} m")
    metric(m[2], "EPA points over 2 km off", f"{n['over_2km']} of {n['sites']}",
                f"max {n['offset_max']:,.0f} m")
    metric(m[3], "Points on a data center parcel", f"{n['deq_on_parcel']} vs {n['epa_on_parcel']}",
                f"state vs EPA coordinate, of {n['sites']}")
    metric(m[4], "Floor area ÷ footprint, median", f"{n['far_before']:.2f} → {n['far_from']:.2f}",
                "built before 2020 → from 2020")

    c1, c2 = st.columns([2, 3])
    view = c1.radio("What the analyst can see", [VIEW_NAICS, VIEW_TRUTH], index=1, key="audit_view",
                    horizontal=True)
    with c2:
        o = st.columns(4)
        kv = o[0].selectbox("Substations", ["230 kV and above", "115 kV and above", "Hide"], index=1,
                            key="audit_kv")
        truth = view == VIEW_TRUTH
        parcels_on = o[1].checkbox("Data center parcels", True, key="audit_parcels", disabled=not truth)
        vectors_on = o[2].checkbox("Coordinate error vectors", True, key="audit_vectors", disabled=not truth)
        buildings_on = o[3].checkbox("County building records", False, key="audit_buildings", disabled=not truth)

    if view == VIEW_NAICS:
        st.info(
            f"**Filtering EPA permits on NAICS 518210 returns {n['coded']} permits.** {n['caught']} of the "
            f"{n['sites']} state-confirmed data center sites are among them ({100 - n['missed_pct']:.0f}%); "
            f"{n['missed']} are missed ({n['missed_pct']:.0f}%). {n['coded_not_state']} coded permits are "
            f"not on the state list. Points sit at EPA's coordinates, of which only {n['epa_on_parcel']} of "
            f"{n['sites']} fall on a county data center parcel. The filter carries no parcel, acreage or "
            "floor-area information.")
    else:
        st.info(
            f"**The state list and county land records show {n['sites']} permitted sites on {n['parcels']} "
            f"parcels.** Red points are the {n['missed']} sites the NAICS filter misses. Lines run from "
            f"EPA's coordinate to the state coordinate of the same permit: median {n['offset_median']:,.0f} m, "
            f"{n['over_2km']} longer than 2 km. County records add floor area: buildings from 2020 onward "
            f"have a median floor-area ratio of {n['far_from']:.2f}, against {n['far_before']:.2f} before.")
    show(audit_map(view, kv, parcels_on, vectors_on, buildings_on), "audit_map", scrollZoom=True)
    st.caption(
        "Street background: CARTO Positron (map data © OpenStreetMap contributors, © CARTO), loaded by your "
        "browser. Every point, line and outline on the map comes from the files stored with the app.")

    f1, f2, f3 = audit_charts()
    c = st.columns(3)
    with c[0]:
        show(f1, "audit_codes")
    with c[1]:
        show(f2, "audit_offsets")
    with c[2]:
        show(f3, "audit_far")

    test = one(table("substation_siting_test"), distance_to="substation >= 115 kV")
    env = table("mw_envelope")
    env = env[env["footprint_source"].str.startswith("county")].set_index("density")
    with st.expander("Method and caveats", expanded=True):
        st.markdown(f"""
- **The original hypothesis failed.** The project began by assuming data centers hide under real-estate
  codes (531120, 531312). Only {n['real_estate']} of {n['permits']} permits carry one. The blind spot is
  IT-services and telecom codes instead.
- **NAICS codes** are whatever the permit holder reported to EPA. The state list is DEQ's own data center
  flag. All {n['sites']} DEQ sites were matched to an EPA permit by name and street address
  (68 on both, 3 on address only, 1 on name only). This tests data center permits only: DEQ's
  statewide permit layers were not reachable.
- **Coordinate offsets** are distances between two official coordinates for the same permit. Neither is
  surveyed truth. The county parcel layer is the tie-breaker: the state point lands on a data center
  parcel (within 30 m) for {n['deq_on_parcel']} of {n['sites']} sites, the EPA point for
  {n['epa_on_parcel']}. Of the {n['over_2km']} EPA points more than 2 km off, {n['over_2km_shared']} sit on
  just {n['over_2km_shared_points']} shared coordinates, which is why the red lines fan out from a few
  points. That pattern is what a place-level geocode would produce; the cause was not verified.
- **Parcels:** {n['parcels_no_permit_100m']} of the {n['parcels']} parcels have no data center air permit
  within 100 m. Many are unbuilt or under construction; this is not evidence of unpermitted operation.
- **Floor-area ratio** is county-recorded gross floor area divided by county building footprint, for
  {n['far_n_before'] + n['far_n_from']} dated footprints ({n['far_n_before']} before 2020,
  {n['far_n_from']} from 2020). It indicates multi-storey construction; no source gives storey counts.
  Across all matched footprints the ratio is {n['far_all']:.2f}.
- **Substations** come from OpenStreetMap; voltage tags are crowd-sourced. Data center parcels sit a
  median {test['dc_median_m']:,.0f} m from a ≥115 kV substation against {test['ctl_median_m']:,.0f} m
  for other industrial and office parcels (Mann-Whitney p = {test['p_value']}). That shows
  co-location, not which came first.
- **No official source publishes facility MW.** A footprint-based estimate (modeled, not measured) puts
  Loudoun's nameplate at {env.loc['p25', 'nameplate_mw']:,.0f}–{env.loc['p75', 'nameplate_mw']:,.0f} MW
  ({env.loc['median', 'nameplate_mw']:,.0f} MW central) using the density range in Guidi et al. 2026.
""")


# ================================================================== TAB 2
@st.cache_data(show_spinner=False)
def meter_numbers() -> dict:
    ex = table("dom_excess_vs_peers").set_index("year")
    rec = table("retail_vs_zone_reconciliation")
    retail = one(rec[rec["measure"].str.contains("retail")], from_year=BASE_YEAR)["change_mw"]
    mean_load = one(rec[rec["measure"].str.contains("all-hours")], from_year=BASE_YEAR)["change_mw"]
    night = one(rec[rec["measure"].str.contains("night")], from_year=BASE_YEAR)["change_mw"]
    split = one(table("thermal_growth_split"), zone=ZONE, to_year=END_YEAR)
    pk = table("peak_percentiles")
    pk = pk[pk["zone"] == ZONE].set_index("year")
    boot = table("peak_shift_bootstrap")
    ratio_ci = one(boot, zone=ZONE, to_year=END_YEAR, statistic="p99_9_to_median")
    growth = table("zone_night_growth")
    nonres = table("utility_nonresidential_growth").set_index("entity")
    sector = table("utility_sector_growth").set_index(["entity", "sector"])
    return {
        "night_2019": ex.loc[BASE_YEAR, "dom_mw"], "night_2025": ex.loc[END_YEAR, "dom_mw"],
        "night_change": ex.loc[END_YEAR, "dom_change_vs_base_mw"],
        "night_change_pct": 100 * ex.loc[END_YEAR, "dom_change_vs_base_mw"] / ex.loc[BASE_YEAR, "dom_mw"],
        "excess_2025": ex.loc[END_YEAR, "dom_excess_vs_peers_mw"],
        "excess_2026": ex.loc[PARTIAL_YEAR, "dom_excess_vs_peers_mw"],
        "retail": retail, "mean_load": mean_load, "night": night,
        "retail_share_mean": 100 * retail / mean_load, "retail_share_night": 100 * retail / night,
        "base_change": split["base_change_mw"], "base_change_pct": split["base_change_pct"],
        "base_share": split["base_share_of_load_change_pct"],
        "ratio_2019": pk.loc[BASE_YEAR, "p99_9_to_median"], "ratio_2025": pk.loc[END_YEAR, "p99_9_to_median"],
        "ratio_2026": pk.loc[PARTIAL_YEAR, "p99_9_to_median"],
        "ratio_change": ratio_ci["change"], "ratio_lo": ratio_ci["ci95_low"], "ratio_hi": ratio_ci["ci95_high"],
        "zone_first": growth.iloc[0].to_dict(), "zone_second": growth.iloc[1].to_dict(),
        "dominion_nonres": nonres.loc["Dominion (VA)", "change_avg_mw"],
        "novec_nonres": nonres.loc["NOVEC", "change_avg_mw"],
        "novec_ind_2019": sector.loc[("NOVEC", "Industrial"), "twh_2019"],
        "novec_ind_2025": sector.loc[("NOVEC", "Industrial"), "twh_2025"],
        "novec_ind_cust_2019": sector.loc[("NOVEC", "Industrial"), "customers_2019"],
        "novec_com_2019": sector.loc[("NOVEC", "Commercial"), "twh_2019"],
        "novec_com_2025": sector.loc[("NOVEC", "Commercial"), "twh_2025"],
        "dom_com_use_pct": sector.loc[("Dominion (VA)", "Commercial"), "mwh_per_cust_change_pct"],
        "dom_com_cust_pct": sector.loc[("Dominion (VA)", "Commercial"), "customers_change_pct"],
    }


@st.cache_data(show_spinner=False)
def zone_chart(mode: str):
    z = table("zone_night_shoulder_year")
    piv = z[z["year"] >= BASE_YEAR].pivot(index="year", columns="zone", values="mean_mw")
    val = piv - piv.loc[BASE_YEAR] if mode.startswith("MW") else 100 * piv / piv.loc[BASE_YEAR]
    unit = "MW vs 2019" if mode.startswith("MW") else "index, 2019 = 100"
    order = val.loc[END_YEAR].sort_values(ascending=False).index.tolist()
    runner_up = [c for c in order if c != ZONE][0]
    fig = go.Figure()
    first_other = True
    for zone in [c for c in order if c not in (ZONE, runner_up)]:
        fig.add_trace(go.Scatter(
            x=val.index, y=val[zone], mode="lines", line=dict(color=LIGHT, width=1.3),
            name="18 other PJM zones", legendgroup="other", showlegend=first_other,
            hovertemplate=f"{zone} %{{x}}: %{{y:,.0f}}<extra></extra>"))
        first_other = False
    fig.add_trace(go.Scatter(x=val.index, y=val[runner_up], mode="lines+markers",
                             line=dict(color=BLUE, width=2), name=f"{runner_up} (second-largest change)",
                             hovertemplate=f"{runner_up} %{{x}}: %{{y:,.0f}}<extra></extra>"))
    fig.add_trace(go.Scatter(x=val.index, y=val[ZONE], mode="lines+markers",
                             line=dict(color=RED, width=3.5), marker=dict(size=8), name="DOM (Dominion)",
                             hovertemplate="DOM %{x}: %{y:,.0f}<extra></extra>"))
    style(fig, "Night load in mild months, all 20 PJM zones (measured)", height=430)
    fig.update_yaxes(title=unit)
    fig.update_xaxes(dtick=1)
    return fig


@st.cache_data(show_spinner=False)
def excess_chart():
    ex = table("dom_excess_vs_peers")
    x = year_labels(ex["year"])
    fig = go.Figure()
    fig.add_trace(go.Bar(x=x, y=ex["dom_excess_vs_peers_mw"], name="DOM excess over peer-tracking path",
                         marker_color=RED, opacity=0.35,
                         text=[f"{v:+,.0f}" if v else "" for v in ex["dom_excess_vs_peers_mw"]],
                         textposition="outside", hovertemplate="%{x}: %{y:+,.0f} MW<extra></extra>"))
    fig.add_trace(go.Scatter(x=x, y=ex["dom_mw"], mode="lines+markers", line=dict(color=RED, width=3),
                             name="DOM night baseload", hovertemplate="%{x}: %{y:,.0f} MW<extra></extra>"))
    fig.add_trace(go.Scatter(x=x, y=ex["dom_if_tracked_peers_mw"], mode="lines+markers",
                             line=dict(color=GREY, width=2, dash="dash"),
                             name="DOM if it had tracked BC, PEP, PL, AE",
                             hovertemplate="%{x}: %{y:,.0f} MW<extra></extra>"))
    style(fig, "DOM vs four neighbouring zones, temperature-filtered nights", height=430)
    fig.update_yaxes(title="MW", rangemode="tozero")
    return fig


@st.cache_data(show_spinner=False)
def retail_chart(entity: str):
    u = table("utility_sector_year")
    u = u[u["entity"] == entity]
    fig = go.Figure()
    for sector, colour in (("Commercial", RED), ("Industrial", BLUE), ("Residential", GREY)):
        d = u[u["sector"] == sector]
        fig.add_trace(go.Scatter(
            x=d["year"], y=d["delivered_mwh"] / 1e6, mode="lines+markers", name=sector,
            line=dict(color=colour, width=3 if sector == "Commercial" else 2),
            customdata=d["customers"], hovertemplate=(f"{sector} %{{x}}: %{{y:.2f}} TWh, "
                                                      "%{customdata:,.0f} customers<extra></extra>")))
    style(fig, f"{entity}: delivered electricity by customer class (EIA-861, measured)", height=400)
    fig.update_yaxes(title="TWh per year", rangemode="tozero")
    fig.update_xaxes(dtick=1)
    return fig


@st.cache_data(show_spinner=False)
def reconciliation_charts():
    n = meter_numbers()
    labels = ["DOM zone night baseload<br>(weather-neutral)", "DOM zone mean load<br>(all hours)",
              "Dominion VA + NOVEC<br>commercial + industrial sales"]
    vals = [n["night"], n["mean_load"], n["retail"]]
    f1 = go.Figure(go.Bar(y=labels, x=vals, orientation="h", marker_color=[GREY, GREY, RED],
                          text=[f"{v:+,.0f} MW" for v in vals], textposition="inside", insidetextanchor="end",
                          hoverinfo="skip"))
    style(f1, f"Three measures of the {BASE_YEAR} → {END_YEAR} change", height=230, showlegend=False)
    f1.update_xaxes(title="average MW")

    d = table("utility_nonresidential_growth").sort_values("change_avg_mw")
    f2 = go.Figure(go.Bar(y=d["entity"], x=d["change_avg_mw"], orientation="h",
                          marker_color=[RED if e in ("Dominion (VA)", "NOVEC") else GREY for e in d["entity"]],
                          text=[f"{v:+,.0f}" for v in d["change_avg_mw"]], textposition="outside",
                          hoverinfo="skip"))
    style(f2, "Commercial + industrial change by utility", height=280, showlegend=False)
    f2.update_xaxes(title="average MW", range=[-600, d["change_avg_mw"].max() * 1.25])
    return f1, f2


@st.cache_data(show_spinner=False)
def thermal_chart(zone: str):
    t = table("thermal_decomposition")
    t = t[(t["zone"] == zone) & (t["year"] >= BASE_YEAR)]
    x = year_labels(t["year"])
    fig = go.Figure()
    for col, colour, label in (("base_mw", "#4a4a4a", "Weather-insensitive base"),
                               ("cooling_avg_mw", RED, "Cooling response (annual average)"),
                               ("heating_avg_mw", BLUE, "Heating response (annual average)")):
        fig.add_trace(go.Bar(x=x, y=t[col], name=label, marker_color=colour,
                             text=[f"{v:,.0f}" for v in t[col]] if col == "base_mw" else None,
                             textposition="inside", hovertemplate=f"{label} %{{x}}: %{{y:,.0f}} MW<extra></extra>"))
    title = "DOM" if zone == ZONE else ("BC + PEP + PL + AE pooled" if zone == "PEERS_POOLED" else zone)
    style(fig, f"{title}: mean hourly load split into base and weather response (modeled)", height=470,
          barmode="stack")
    fig.update_yaxes(title="average MW")
    return fig


@st.cache_data(show_spinner=False)
def peak_chart():
    pk = table("peak_percentiles")
    pk = pk[pk["year"] >= BASE_YEAR]
    dom, peers = pk[pk["zone"] == ZONE], pk[pk["zone"] == "PEERS_POOLED"]
    x = year_labels(dom["year"])
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.14, subplot_titles=(
        "DOM hourly load percentiles, MW (measured)", "99.9th percentile ÷ median (measured)"))
    for col, colour, dash, label in (("p99_9_mw", RED, "solid", "DOM 99.9th percentile"),
                                     ("p99_mw", RED, "dot", "DOM 99th percentile"),
                                     ("median_mw", DARK, "solid", "DOM median")):
        fig.add_trace(go.Scatter(x=x, y=dom[col], mode="lines+markers", name=label,
                                 line=dict(color=colour, dash=dash, width=2.5),
                                 hovertemplate=f"{label} %{{x}}: %{{y:,.0f}} MW<extra></extra>"), row=1, col=1)
    fig.add_trace(go.Scatter(x=x, y=dom["p99_9_to_median"], mode="lines+markers+text", name="DOM ratio",
                             line=dict(color=RED, width=3), text=[f"{v:.3f}" for v in dom["p99_9_to_median"]],
                             textposition="top center", textfont=dict(size=11),
                             hovertemplate="DOM %{x}: %{y:.3f}<extra></extra>"), row=2, col=1)
    fig.add_trace(go.Scatter(x=year_labels(peers["year"]), y=peers["p99_9_to_median"], mode="lines+markers",
                             name="Four peers pooled, ratio", line=dict(color=GREY, width=2, dash="dash"),
                             hovertemplate="Peers %{x}: %{y:.3f}<extra></extra>"), row=2, col=1)
    style(fig, height=470, legend_y=-0.12)
    return fig


@st.fragment
def tab_meter():
    n = meter_numbers()
    st.subheader("Did the grid meter move, and who bought the power?")
    st.markdown(
        "Three independent public datasets are compared: hourly zone load (EIA-930), annual retail sales by "
        "utility and customer class (EIA-861), and an hour-by-hour temperature model of the same load. "
        f"The base year is {BASE_YEAR} because zone data for 2018 is incomplete. "
        f"**{PARTIAL_YEAR} values (marked \\*) cover a partial year** and are not compared with full years in "
        "any test.")
    m = st.columns(5)
    metric(m[0], f"DOM night baseload, {BASE_YEAR} → {END_YEAR}", f"{n['night_change']:+,.0f} MW",
                f"{n['night_change_pct']:+.0f}%  ({n['night_2019']:,.0f} → {n['night_2025']:,.0f})")
    metric(m[1], f"DOM excess over peers, {PARTIAL_YEAR}*", f"{n['excess_2026']:+,.0f} MW",
                f"{n['excess_2025']:+,.0f} MW in {END_YEAR}")
    metric(m[2], "Non-residential retail sales", f"{n['retail']:+,.0f} avg MW",
                f"Dominion VA + NOVEC; {n['retail_share_night']:.0f}–{n['retail_share_mean']:.0f}% of zone growth")
    metric(m[3], "Weather-insensitive base (model)", f"{n['base_change']:+,.0f} MW",
                f"{n['base_share']:.0f}% of the mean-load change")
    metric(m[4], "99.9th percentile ÷ median", f"{n['ratio_2019']:.3f} → {n['ratio_2025']:.3f}",
                f"95% CI of change {n['ratio_lo']:+.3f} to {n['ratio_hi']:+.3f}")

    st.markdown("#### 1 · Night baseload: Dominion against every other PJM zone")
    mode = st.radio("Left chart shows", ["MW change since 2019", "Index, 2019 = 100"], horizontal=True,
                    key="zone_mode")
    c = st.columns(2)
    with c[0]:
        show(zone_chart(mode), "zone_chart")
        a, b = n["zone_first"], n["zone_second"]
        st.caption(
            f"Mean load 02:00–05:00 local in April, May and October, from EIA-930 hourly demand. No temperature "
            f"filter is applied here because weather series were built only for DOM and four peers. "
            f"{BASE_YEAR} → {END_YEAR}: {a['zone']} {a['change_mw']:+,.0f} MW ({a['mw_2019']:,.0f} → "
            f"{a['mw_2025']:,.0f}); next is {b['zone']} at {b['change_mw']:+,.0f} MW. The 2026 point uses the "
            "same three complete months.")
    with c[1]:
        show(excess_chart(), "excess_chart")
        st.caption(
            "Stricter filter: 02:00–05:00, zone temperature 12–18 °C and every weather station 9–21 °C "
            "(173–297 hours per zone and year). The dashed line scales DOM's 2019 level by the pooled change "
            f"in the four peers. \\*{PARTIAL_YEAR} runs to early December.")

    st.markdown("#### 2 · Attribution: which customer class bought it")
    c = st.columns([3, 2])
    with c[0]:
        entity = st.selectbox("Utility", ["NOVEC", "Dominion (VA)", "BGE", "PEPCO", "PPL"], index=0,
                              key="retail_entity")
        show(retail_chart(entity), "retail_chart")
        if entity == "NOVEC":
            st.warning(
                f"**NOVEC (EIA utility ID 13640) reclassified its customers.** Industrial sales went from "
                f"{n['novec_ind_2019']:.2f} TWh and {n['novec_ind_cust_2019']:.0f} customers in {BASE_YEAR} to "
                f"{n['novec_ind_2025']:.0f} in {END_YEAR}, while commercial rose from {n['novec_com_2019']:.2f} "
                f"to {n['novec_com_2025']:.2f} TWh. The move happened between 2022 and 2024. Commercial growth "
                "alone would overstate NOVEC, so every total here uses commercial + industrial combined: "
                f"{n['novec_nonres']:+,.0f} average MW.")
        elif entity == "Dominion (VA)":
            st.info(
                f"Dominion Virginia's commercial customer count rose {n['dom_com_cust_pct']:.1f}% while use per "
                f"commercial customer rose {n['dom_com_use_pct']:.0f}%. Most of the growth is higher use per "
                f"customer, not more customers. Commercial + industrial: {n['dominion_nonres']:+,.0f} average MW.")
        else:
            other = one(table("utility_nonresidential_growth"), entity=entity)
            st.info(f"A neighbouring utility shown for contrast. Its commercial + industrial sales changed by "
                    f"{other['change_avg_mw']:+,.0f} average MW ({other['change_pct']:+.1f}%) between {BASE_YEAR} "
                    f"and {END_YEAR}.")
    with c[1]:
        f1, f2 = reconciliation_charts()
        show(f1, "reconciliation_chart")
        show(f2, "utility_chart")
        st.caption(
            f"Retail sales of the two utilities serving Loudoun grew {n['retail']:+,.0f} average MW. That is "
            f"{n['retail_share_mean']:.0f}% of the zone's mean-load growth and {n['retail_share_night']:.0f}% of "
            "its night-baseload growth. The DOM zone also covers other utilities and North Carolina, and "
            "retail sales exclude line losses, so the measures should not match exactly.")

    st.markdown("#### 3 · Hourly thermal decomposition and peaks")
    zone = st.radio("Left chart shows zone", [ZONE, "PEERS_POOLED"] + PEERS, key="thermal_zone", horizontal=True,
                    format_func=lambda z: {"PEERS_POOLED": "Four peers pooled"}.get(z, z))
    c = st.columns(2)
    with c[0]:
        show(thermal_chart(zone), "thermal_chart")
    with c[1]:
        show(peak_chart(), "peak_chart")
    st.caption(
        f"Left: one regression per zone and year on every measured hour (hour-of-day × weekend terms and a "
        f"within-year drift form the base; cooling slope above 18 °C, heating slope below 15 °C, extra slopes "
        f"above 32 °C and below −5 °C). DOM base {BASE_YEAR} → {END_YEAR}: {n['base_change']:+,.0f} MW "
        f"({n['base_change_pct']:+.1f}%). Right: percentiles of measured hourly load; the change in the ratio "
        f"is {n['ratio_change']:+.3f} with a 7-day block-bootstrap 95% interval of {n['ratio_lo']:+.3f} to "
        f"{n['ratio_hi']:+.3f}. \\*{PARTIAL_YEAR} is a partial year ({n['ratio_2026']:.3f}).")

    trend = table("state_sector_trend_test").set_index("sector")
    with st.expander("Method and caveats", expanded=True):
        st.markdown(f"""
- **Nothing here measures data center load directly.** EIA has no data center customer class and load
  data carries no customer class at all. The attribution is by elimination: the growth is commercial,
  per-customer, round-the-clock, insensitive to weather, and absent in neighbouring utilities and zones.
- **The DOM zone is not Loudoun.** It covers most of Virginia and north-east North Carolina. The retail
  comparison narrows it to the two utilities serving Loudoun, not to the county.
- **"Commercial" is defined by each utility**, and utilities reclassify, as NOVEC did.
- **Monthly state check:** Virginia commercial sales grew
  {trend.loc['Commercial', 'va_minus_peers_pct_per_year']:+.2f}% per year faster than MD + PA + DC + NJ
  (95% CI {trend.loc['Commercial', 'ci95_low']:.2f} to {trend.loc['Commercial', 'ci95_high']:.2f}),
  while residential shows no difference
  ({trend.loc['Residential', 'va_minus_peers_pct_per_year']:+.2f}%, p =
  {trend.loc['Residential', 'p_value']:.3f}).
- **Peaks rose in megawatts but fell relative to the median.** A flat round-the-clock block lifts the
  median as much as the peak, so the ratio falls. The upper bound of the interval is close to zero.
- **The base/weather split is a model.** It depends on the chosen temperature breakpoints.
""")


# ================================================================== TAB 3
@st.cache_data(show_spinner=False)
def price_numbers() -> dict:
    did = table("congestion_did")
    did = did[did["outcome"] == "congestion"]
    peers = did[did["control_group"].str.startswith("4 peers")].set_index("term")
    others = did[did["control_group"].str.startswith("19")].set_index("term")
    plc = table("congestion_placebo_zones")
    rpm = table("rpm_bra_zonal")
    dom = rpm[rpm["zone"] == ZONE].set_index("delivery_year")
    rto = rpm[rpm["zone"] == "RTO_TOTAL"].set_index("delivery_year")
    adj = (dom["rpm_load_adjustment_mw"] / rto["rpm_load_adjustment_mw"]).dropna() * 100
    cap = table("capacity_price_dom_vs_rto").set_index("delivery_year")
    lmp = table("lmp_daily")
    return {
        "trend": peers.loc["trend_per_year", "coef"], "trend_lo": peers.loc["trend_per_year", "ci95_low"],
        "trend_hi": peers.loc["trend_per_year", "ci95_high"], "trend_p": peers.loc["trend_per_year", "p_value"],
        "n_days": int(peers.loc["trend_per_year", "n_days"]),
        "trend19": others.loc["trend_per_year", "coef"], "trend19_lo": others.loc["trend_per_year", "ci95_low"],
        "trend19_hi": others.loc["trend_per_year", "ci95_high"],
        "periods": {t.replace("period_", ""): peers.loc[t, "coef"] for t in peers.index if t.startswith("period_")},
        "dom_rank": int(one(plc, zone=ZONE)["rank_of_20"]), "n_zones": len(plc),
        "dom_slope": one(plc, zone=ZONE)["trend_usd_mwh_per_year"],
        "second": plc.sort_values("rank_of_20").iloc[1].to_dict(),
        "third": plc.sort_values("rank_of_20").iloc[2].to_dict(),
        "perm_p": (plc["trend_usd_mwh_per_year"] >= one(plc, zone=ZONE)["trend_usd_mwh_per_year"]).mean(),
        "fc_first_year": "2025-2026", "fc_last_year": "2028-2029",
        "fc_first": dom.loc["2025-2026", "forecast_peak_mw"], "fc_last": dom.loc["2028-2029", "forecast_peak_mw"],
        "adj_min": adj.min(), "adj_max": adj.max(),
        "dom_price_2526": cap.loc["2025-2026", "dom_price"], "rto_price_2526": cap.loc["2025-2026", "rto_price"],
        "capped_years": cap.index[cap["price_cap_binding"]].tolist(),
        "outside_years": cap.index[cap["dom_mostly_outside_auction"]].tolist(),
        "lmp_first": lmp["local_date"].min(), "lmp_last": lmp["local_date"].max(),
    }


def dy(label: str) -> str:
    """'2025-2026' -> '2025/26'."""
    return f"{label[:4]}/{label[-2:]}"


@st.cache_data(show_spinner=False)
def spread_chart(control: str):
    s = table("congestion_spread_monthly")
    col = "dom_minus_peers4" if control.startswith("4") else "dom_minus_other19"
    roll = s[col].rolling(12).mean()
    fig = go.Figure()
    fig.add_trace(go.Bar(x=s["month_start"], y=s[col], marker_color=RED, opacity=0.4,
                         name="Monthly mean of DOM minus control", customdata=s["complete_days"],
                         hovertemplate="%{x|%b %Y}: %{y:+.2f} $/MWh (%{customdata} complete days)<extra></extra>"))
    fig.add_trace(go.Scatter(x=s["month_start"], y=roll, mode="lines", line=dict(color=DARK, width=3),
                             name="12-month moving average",
                             hovertemplate="12 months to %{x|%b %Y}: %{y:+.2f} $/MWh<extra></extra>"))
    style(fig, f"DOM day-ahead congestion price minus {control} (measured)", height=420)
    fig.update_yaxes(title="$/MWh")
    return fig


@st.cache_data(show_spinner=False)
def did_chart(control: str):
    did = table("congestion_did")
    d = did[(did["outcome"] == "congestion") & (did["control_group"] == control)
            & did["term"].str.startswith("period_")]
    x = [t.replace("period_", "") for t in d["term"]]
    fig = go.Figure(go.Scatter(
        x=x, y=d["coef"], mode="markers+text", marker=dict(color=RED, size=13),
        text=[f"{v:+.2f}" for v in d["coef"]], textposition="middle right",
        error_y=dict(type="data", symmetric=False, array=d["ci95_high"] - d["coef"],
                     arrayminus=d["coef"] - d["ci95_low"], color=RED, thickness=2, width=8),
        hovertemplate="%{x}: %{y:+.2f} $/MWh<extra></extra>"))
    fig.add_hline(y=0, line_color=GREY)
    style(fig, "Difference-in-differences: change vs Sep 2020–Dec 2021, 95% CI (regression)", height=420,
          showlegend=False)
    fig.update_yaxes(title="$/MWh vs baseline")
    fig.update_xaxes(type="category", range=[-0.5, len(x) - 0.3])
    return fig


@st.cache_data(show_spinner=False)
def placebo_chart():
    p = table("congestion_placebo_zones").sort_values("trend_usd_mwh_per_year")
    colour = [RED if z == ZONE else AMBER if z in ("PEP", "BC") else LIGHT for z in p["zone"]]
    fig = go.Figure(go.Bar(
        x=p["trend_usd_mwh_per_year"], y=p["zone"], orientation="h", marker_color=colour,
        text=[f"{v:+.2f}" for v in p["trend_usd_mwh_per_year"]], textposition="outside",
        hovertemplate="%{y}: %{x:+.3f} $/MWh per year<extra></extra>"))
    style(fig, "Same trend computed for each of 20 zones against the other 19", height=560, showlegend=False)
    fig.update_xaxes(title="trend in congestion gap, $/MWh per year", range=[-1.45, 1.35])
    return fig


@st.cache_data(show_spinner=False)
def forecast_chart():
    cap = table("capacity_price_dom_vs_rto")
    rpm = table("rpm_bra_zonal")
    x = [dy(v) for v in cap["delivery_year"]]
    inside = ~cap["dom_mostly_outside_auction"]
    fig = make_subplots(rows=1, cols=2, column_widths=[0.6, 0.4], horizontal_spacing=0.1, subplot_titles=(
        "DOM forecast peak in PJM auction parameters, MW", "PJM large-load adjustments, MW"))
    fig.add_trace(go.Bar(
        x=x, y=np.where(inside, cap["dom_forecast_peak_mw"], np.nan),
        marker_color=[RED if v >= "2025-2026" else GREY for v in cap["delivery_year"]],
        text=[f"{v:,.0f}" if ok else "" for v, ok in zip(cap["dom_forecast_peak_mw"], inside)],
        textposition="outside", textfont=dict(size=11), name="DOM forecast peak",
        hovertemplate="%{x}: %{y:,.0f} MW<extra></extra>", showlegend=False), row=1, col=1)
    out_idx = np.flatnonzero(~inside.to_numpy())
    if len(out_idx):
        fig.add_vrect(x0=out_idx.min() - 0.5, x1=out_idx.max() + 0.5, fillcolor=LIGHT, opacity=0.35,
                      line_width=0, layer="below", row=1, col=1)
        fig.add_annotation(x=out_idx.mean(), y=12000, text="Dominion mostly<br>outside the auction",
                           showarrow=False, font=dict(size=11), row=1, col=1)
    dom = rpm[rpm["zone"] == ZONE].set_index("delivery_year")["rpm_load_adjustment_mw"].dropna()
    rto = rpm[rpm["zone"] == "RTO_TOTAL"].set_index("delivery_year")["rpm_load_adjustment_mw"].dropna()
    xa = [dy(v) for v in dom.index]
    fig.add_trace(go.Bar(x=xa, y=dom, name="DOM", marker_color=RED,
                         text=[f"{100 * a / b:.0f}%" for a, b in zip(dom, rto)], textposition="inside",
                         hovertemplate="DOM %{x}: %{y:,.0f} MW<extra></extra>"), row=1, col=2)
    fig.add_trace(go.Bar(x=xa, y=rto - dom, name="Rest of PJM", marker_color=LIGHT,
                         hovertemplate="Rest of PJM %{x}: %{y:,.0f} MW<extra></extra>"), row=1, col=2)
    style(fig, height=420, barmode="stack", legend_y=-0.14)
    fig.update_yaxes(range=[0, 31500], row=1, col=1)
    fig.update_xaxes(type="category")
    return fig


@st.cache_data(show_spinner=False)
def capacity_chart():
    cap = table("capacity_price_dom_vs_rto")
    x = [dy(v) for v in cap["delivery_year"]]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=x, y=cap["rto_price"], mode="lines+markers", name="PJM (RTO) clearing price",
                             line=dict(color=GREY, width=2.5), hovertemplate="RTO %{x}: $%{y:.2f}<extra></extra>"))
    fig.add_trace(go.Scatter(x=x, y=cap["dom_price"], mode="lines+markers", name="DOM zone price",
                             line=dict(color=RED, width=2.5), marker=dict(size=9),
                             hovertemplate="DOM %{x}: $%{y:.2f}<extra></extra>"))
    for mask, colour, text in ((cap["dom_mostly_outside_auction"], LIGHT, "Dominion mostly<br>outside the auction"),
                               (cap["price_cap_binding"], "#f4d9a0", "price cap binds<br>in every zone")):
        idx = np.flatnonzero(mask.to_numpy())
        if len(idx):
            fig.add_vrect(x0=idx.min() - 0.5, x1=idx.max() + 0.5, fillcolor=colour, opacity=0.4, line_width=0,
                          layer="below")
            fig.add_annotation(x=idx.mean(), y=420, text=text, showarrow=False, font=dict(size=11))
    style(fig, "Capacity auction clearing prices, $/MW-day (measured)", height=400)
    fig.update_xaxes(type="category")
    fig.update_yaxes(range=[0, 480])
    return fig


@st.fragment
def tab_prices():
    n = price_numbers()
    st.subheader("Do prices show the pressure?")
    st.markdown(
        f"Day-ahead zonal prices for all 20 PJM load zones come from EIA's wholesale-market archive, which "
        f"covers **{day(n['lmp_first'], '%d %b %Y')} to {day(n['lmp_last'], '%d %b %Y')}** ({n['n_days']:,} complete days). "
        "Capacity figures come from PJM's Base Residual Auction workbooks. Prices are measured; the trend and "
        "period effects are regression estimates; the forecasts are PJM's planning numbers.")
    m = st.columns(4)
    metric(m[0], "DOM congestion trend vs 4 peers", f"{n['trend']:+.2f} $/MWh/yr",
                f"95% CI {n['trend_lo']:.2f} to {n['trend_hi']:.2f}, p = {n['trend_p']:.4f}")
    metric(m[1], "Rank among 20 zones", f"DOM #{n['dom_rank']} of {n['n_zones']}",
                f"one-sided permutation p = {n['perm_p']:.2f}")
    metric(m[2], "DOM forecast peak, MW", f"{n['fc_first']:,.0f} → {n['fc_last']:,.0f}",
                f"{dy(n['fc_first_year'])} → {dy(n['fc_last_year'])} auctions, {n['fc_last'] - n['fc_first']:+,.0f} MW")
    metric(m[3], "DOM share of PJM large-load adjustments", f"{n['adj_min']:.0f}–{n['adj_max']:.0f}%",
                "2026/27 to 2028/29 auctions")

    st.warning(
        f"**Three limits on what this tab can show.**\n"
        f"1. **No pre-2020 baseline.** Price data starts {day(n['lmp_first'], '%d %b %Y')}, after the load ramp "
        f"began. The baseline period (Sep 2020–Dec 2021) is already inside the ramp.\n"
        f"2. **The yearly effect is not monotonic.** Against the baseline it is "
        + ", ".join(f"{v:+.2f} in {k}" for k, v in n["periods"].items())
        + " $/MWh. 2022 coincides with the gas-price spike and the 2025 data is a winter-heavy half year.\n"
        f"3. **Capacity prices are censored.** The price cap binds in every zone for "
        f"{dy(n['capped_years'][0])}–{dy(n['capped_years'][-1])}, and most Dominion load was outside the "
        f"auction for {dy(n['outside_years'][0])}–{dy(n['outside_years'][-1])}. Only four auctions remain in "
        "which DOM could separate; no statistical test is reported on four observations.")

    st.markdown("#### 1 · Congestion divergence")
    control = st.radio("Control group", ["4 peers (BC, PEP, PL, AE)", "19 other PJM zones"], horizontal=True,
                       key="did_control")
    c = st.columns(2)
    with c[0]:
        show(spread_chart(control), "spread_chart")
    with c[1]:
        show(did_chart(control), "did_chart")
    st.caption(
        f"Regression on {n['n_days']:,} daily observations of DOM minus the control-group mean, with Henry Hub "
        "gas price, cooling and heating degree hours and month dummies as controls; Newey-West errors, 14 "
        f"lags. Linear trend: {n['trend']:+.2f} $/MWh per year against the four peers (95% CI {n['trend_lo']:.2f} "
        f"to {n['trend_hi']:.2f}) and {n['trend19']:+.2f} against the other 19 zones ({n['trend19_lo']:.2f} to "
        f"{n['trend19_hi']:.2f}). The moving average on the left is descriptive only.")

    st.markdown("#### 2 · Is DOM unusual? The same trend for every zone")
    c = st.columns([3, 2])
    with c[0]:
        show(placebo_chart(), "placebo_chart")
    with c[1]:
        st.markdown(f"""
Each zone's monthly congestion gap against the other 19 zones is fitted with a straight line.

- **DOM has the steepest upward trend of the 20**, {n['dom_slope']:+.2f} $/MWh per year.
- If DOM were no different from any other zone, the chance of it ranking first is 1 in {n['n_zones']}.
  That is the permutation p-value: **{n['perm_p']:.2f}**. With {n['n_zones']} zones it cannot be smaller.
- **{n['second']['zone']} ({n['second']['trend_usd_mwh_per_year']:+.2f}) and {n['third']['zone']}
  ({n['third']['trend_usd_mwh_per_year']:+.2f}) rank second and third.** They are DOM's neighbours
  (Pepco and Baltimore), which points to a regional transfer corridor and not to DOM alone.
- This simple trend has no weather or gas-price controls, so it differs slightly from the regression
  trend above.
""")

    st.markdown("#### 3 · Capacity market: PJM's own forecast")
    show(forecast_chart(), "forecast_chart")
    show(capacity_chart(), "capacity_chart")
    st.caption(
        f"In {dy('2025-2026')} DOM cleared at ${n['dom_price_2526']:.2f} against ${n['rto_price_2526']:.2f} "
        "per MW-day for PJM as a whole. That is one of four uncapped auctions in which DOM fully took part. "
        "Forecast peaks and large-load adjustments are PJM planning inputs, not metered load.")

    with st.expander("Method and caveats", expanded=False):
        st.markdown("""
- **Divergence, not proof of cause.** The DOM congestion premium widened while load grew. Transmission
  outages, generator retirements and fuel prices also move congestion; only gas price and weather are
  controlled for.
- **Day-ahead prices only.** PJM's own data service needs a key that was not available, so real-time
  prices and data after June 2025 are missing. Some months in 2023–2025 have gaps; the charts use only
  days complete for all 20 zones.
- **The 2022/23–2024/25 gap** matches Dominion's reported choice to self-supply capacity. That reading
  was not checked against a PJM document.
""")


# ================================================================== TAB 4
@st.cache_data(show_spinner=False)
def wall_chart(growth_gw: float, k: int, bess_gwh: float):
    f = table("bess_frontier")
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.7, 0.3], vertical_spacing=0.09,
                        subplot_titles=("Smallest 4-hour battery that holds the limit, GWh (model)",
                                        "Longest unbroken run above the limit with no action, hours"))
    palette = {0: RED, 20: AMBER, 50: PURPLE, 100: BLUE, 150: GREEN}
    for kk, d in f.groupby("top_k_hours"):
        label = "Battery alone (K = 0)" if kk == 0 else f"K = {kk} curtailment hours"
        fig.add_trace(go.Scatter(
            x=d["growth_gw"], y=d["bess_gwh"], mode="lines", name=label,
            line=dict(color=palette[kk], width=3.5 if kk == 0 else 2),
            customdata=d["bess_mw"], hovertemplate=(f"{label}<br>+%{{x:.1f}} GW: %{{y:.1f}} GWh "
                                                    "(%{customdata:,.0f} MW)<extra></extra>")), row=1, col=1)
    fig.add_trace(go.Scatter(
        x=[growth_gw], y=[bess_gwh], mode="markers", name=f"Your setting (K = {k})",
        marker=dict(symbol="star", size=18, color=DARK, line=dict(color="white", width=1)),
        hovertemplate="+%{x:.1f} GW: %{y:.1f} GWh<extra></extra>"), row=1, col=1)
    base = f[f["top_k_hours"] == 0]
    fig.add_trace(go.Bar(x=base["growth_gw"], y=base["longest_event_h"], marker_color=GREY, showlegend=False,
                         hovertemplate="+%{x:.1f} GW: %{y} hours<extra></extra>"), row=2, col=1)
    fig.add_vline(x=growth_gw, line_dash="dot", line_color=DARK)
    style(fig, height=600, legend_y=-0.17)
    fig.update_xaxes(title="added flat load, GW", row=2, col=1, dtick=0.5)
    fig.update_yaxes(title="GWh", row=1, col=1)
    fig.update_yaxes(title="hours", row=2, col=1)
    return fig


def dispatch_chart(week: dict, growth_mw: int, limit: float, title: str):
    t = pd.to_datetime(week["when"])
    hover = "%{x|%a %d %b %H:%M}: %{y:,.0f} MW<extra></extra>"
    fig = make_subplots(rows=3, cols=1, shared_xaxes=True, row_heights=[0.52, 0.26, 0.22], vertical_spacing=0.05)
    fig.add_trace(go.Scatter(x=t, y=week["load"], mode="lines", name="Measured 2025 load",
                             line=dict(color=GREY, width=1.5, dash="dot"), hovertemplate=hover), row=1, col=1)
    fig.add_trace(go.Scatter(x=t, y=week["load"] + growth_mw, mode="lines", name="Measured load + new block",
                             line=dict(color=RED, width=2), hovertemplate=hover), row=1, col=1)
    fig.add_trace(go.Scatter(x=t, y=week["net"], mode="lines", name="Grid load after shedding and battery",
                             line=dict(color=BLUE, width=3), hovertemplate=hover), row=1, col=1)
    fig.add_trace(go.Scatter(x=[t[0], t[-1]], y=[limit, limit], mode="lines", name=f"Limit {limit:,.0f} MW",
                             line=dict(color=DARK, width=1.5, dash="dash"), hoverinfo="skip"), row=1, col=1)
    fig.add_trace(go.Bar(x=t, y=week["shed"], name="New load switched off", marker_color=AMBER,
                         hovertemplate=hover), row=2, col=1)
    fig.add_trace(go.Bar(x=t, y=week["discharge"], name="Battery discharging", marker_color=GREEN,
                         hovertemplate=hover), row=2, col=1)
    fig.add_trace(go.Bar(x=t, y=-week["charge"], name="Battery charging", marker_color="#7fb3e6",
                         hovertemplate=hover), row=2, col=1)
    fig.add_trace(go.Scatter(x=t, y=week["soc"] / 1000, mode="lines", name="Energy stored in the battery",
                             line=dict(color=DARK, width=2), fill="tozeroy", fillcolor="rgba(34,34,34,0.12)",
                             hovertemplate="%{x|%a %d %b %H:%M}: %{y:.1f} GWh<extra></extra>"), row=3, col=1)
    style(fig, title, height=720, barmode="relative", legend_y=-0.13, bargap=0)
    fig.update_yaxes(title="MW", row=1, col=1)
    fig.update_yaxes(title="MW", row=2, col=1)
    fig.update_yaxes(title="GWh", row=3, col=1, rangemode="tozero")
    fig.update_xaxes(dtick=24 * 3600 * 1000, tickformat="%a %d %b", row=3, col=1)
    return fig


def classify(c: pd.DataFrame, weight: float, viable_acres: float, locked_acres: float, load_pct: int):
    """Weighted score and screening class for each substation cluster."""
    c = c.copy()
    c["score"] = weight * c["load_pctile"] + (1 - weight) * c["land_pctile"]
    cut = np.percentile(c["est_mw_central"], load_pct)
    high = c["est_mw_central"] >= cut
    c["class"] = np.select(
        [high & (c["vacant_acres"] >= viable_acres), high & (c["vacant_acres"] <= locked_acres), high],
        ["BESS-viable: high load, land nearby", "Land-locked: high load, no land", "High load, some land"],
        "Lower load")
    c = c.sort_values(["score", "est_mw_central"], ascending=False).reset_index(drop=True)
    c["rank"] = np.arange(1, len(c) + 1)
    return c, cut


LABEL_POS = {"Beco": "top left", "Global Plaza": "middle left", "Davis Drive": "bottom right",
             "Ocean Court + Pacific": "middle right", "Beaumeade": "top right", "Farmwell": "middle right",
             "Mars": "middle left", "Roundtable": "bottom right",
             "Cumulus + Nimbus": "top left", "Shellhorn + Stratus": "top right"}
CLASS_COLOUR = {"BESS-viable: high load, land nearby": GREEN, "Land-locked: high load, no land": RED,
                "High load, some land": AMBER, "Lower load": GREY}


def siting_chart(c: pd.DataFrame, cut: float, viable_acres: float, locked_acres: float):
    fig = go.Figure()
    for cls, colour in CLASS_COLOUR.items():
        d = c[c["class"] == cls]
        if d.empty:
            continue
        label = cls.startswith(("BESS-viable", "Land-locked"))
        fig.add_trace(go.Scatter(
            x=d["vacant_acres"] + 1, y=d["est_mw_central"], mode="markers+text" if label else "markers",
            name=f"{cls} ({len(d)})", marker=dict(color=colour, size=8 + 14 * d["score"], opacity=0.85,
                                                   line=dict(color="white", width=1)),
            text=[short(v) for v in d["name"]] if label else None,
            textposition=[LABEL_POS.get(short(v), "top center") for v in d["name"]] if label else None,
            textfont=dict(size=10),
            error_y=dict(type="data", symmetric=False, array=d["est_mw_high"] - d["est_mw_central"],
                         arrayminus=d["est_mw_central"] - d["est_mw_low"], color=colour, thickness=1, width=0),
            customdata=np.stack([d["name"], d["vacant_acres"], d["est_mw_low"], d["est_mw_high"],
                                 d["dc_parcels"], d["rank"], d["score"]], axis=1),
            hovertemplate=("<b>%{customdata[0]}</b><br>rank %{customdata[5]} (score %{customdata[6]:.2f})<br>"
                           "estimated %{y:,.0f} MW (%{customdata[2]:,.0f}–%{customdata[3]:,.0f})<br>"
                           "%{customdata[1]:,.1f} vacant industrial acres within 1.5 km<br>"
                           "%{customdata[4]:.0f} data center parcels<extra></extra>")))
    ticks = [0, 1, 2, 5, 10, 20, 50, 100, 200, 500]
    fig.add_hline(y=cut, line_dash="dot", line_color=GREY, annotation_text=f"high-load cut {cut:,.0f} MW",
                  annotation_position="bottom right")
    fig.add_vline(x=viable_acres + 1, line_dash="dot", line_color=GREEN)
    fig.add_vline(x=locked_acres + 1, line_dash="dot", line_color=RED)
    style(fig, f"{len(c)} substation clusters: estimated load vs vacant land nearby (modeled screening)",
          height=580, legend_y=-0.18)
    fig.update_xaxes(type="log", tickvals=[v + 1 for v in ticks], ticktext=[str(v) for v in ticks],
                     title="vacant industrial acres within 1.5 km (log spacing; 0 shown at the left edge)")
    fig.update_yaxes(title="estimated nameplate MW (bars: density range)")
    return fig


@st.fragment
def tab_simulator():
    load, _, when = profile()
    limit = float(load.max())
    peak_time = pd.Timestamp(when[int(np.argmax(load))])
    f = table("bess_frontier")
    st.subheader("How much new flat load fits under the 2025 peak, and what does it take?")
    st.markdown(
        f"A flat block of new load is added to all **{len(load):,} measured hours of {SIM_YEAR}** in the DOM "
        f"zone. The limit is the measured record, **{limit:,.0f} MW** ({day(peak_time, '%d %b %Y, %H:%M')}). The "
        "model then finds the smallest 4-hour battery (85% round-trip efficiency) that keeps the total at or "
        "under the limit, optionally letting the new load switch off during the K highest-load hours of the "
        "year. The load curve is measured; every result below is a model output, solved live as you move the "
        "sliders.")

    s = st.columns(2)
    growth_gw = round(s[0].slider("Added flat load (GW)", 0.5, 4.0, 3.8, 0.1, key="sim_growth"), 1)
    k = int(s[1].slider("Annual curtailment budget, K (hours the new load may switch off)", 0, 150, 100, 5,
                        key="sim_k"))
    growth_mw = int(round(growth_gw * 1000))
    r = simulate(growth_mw, k)
    alone = one(f[np.isclose(f["growth_gw"], growth_gw)], top_k_hours=0)

    m = st.columns(4)
    metric(m[0], f"Battery needed with K = {k}", f"{r['bess_gwh']:.1f} GWh",
           f"{r['bess_mw']:,.0f} MW, or {r['bess_mw'] / growth_mw:.2f} MW per MW of new load")
    metric(m[1], "Battery alone (K = 0)", f"{alone['bess_gwh']:.1f} GWh",
           f"{alone['bess_mw']:,.0f} MW" + ((f", {alone['bess_gwh'] / r['bess_gwh']:.1f}× the energy"
                                             if r["bess_gwh"] > 0.05 else "; with K, none is needed") if k else ""))
    metric(m[2], "New load shed", f"{r['shed_gwh']:.1f} GWh in {r['shed_hours']} h",
                f"{100 * r['shed_gwh'] * 1000 / (growth_mw * r['n_hours']):.2f}% of the block's annual energy")
    metric(m[3], "With no action: hours above the limit", f"{r['hours_over']} h in {r['events']} events",
                f"longest run {r['longest_event_h']} h, {r['energy_over_gwh']:.0f} GWh over")
    st.caption(f"Linear programme over {r['n_hours']:,} hours solved in {r['solve_ms']:.0f} ms "
               "(time of the first solve for this setting; repeats are served from cache).")

    base = f[f["top_k_hours"] == 0].set_index("growth_gw")
    power_limited = base.index[np.isclose(base["bess_mw"], base.index * 1000, atol=1)].max()
    wall_at = base.index[base["longest_event_h"] >= 18].min()
    hi, lo = base.loc[base.index.max()], base.loc[wall_at]
    slope = (hi["bess_mw"] - lo["bess_mw"]) / ((base.index.max() - wall_at) * 1000)
    k100, k0 = one(f[np.isclose(f["growth_gw"], 3.8)], top_k_hours=100), base.loc[3.8]

    c = st.columns([3, 2])
    with c[0]:
        show(wall_chart(growth_gw, k, float(r["bess_gwh"])), "wall_chart")
    with c[1]:
        st.markdown(f"""
#### The 18-hour wall

- **Up to +{power_limited:.1f} GW the battery is sized by power**: 1 MW of battery per MW of new load,
  used a few hours a year.
- **From +{wall_at:.1f} GW it is sized by energy.** The longest run above the limit jumps to
  {int(lo['longest_event_h'])} hours: the night of 22–23 January {SIM_YEAR}, at the end of a three-day
  cold snap. A 4-hour battery cannot ride through it and cannot fully recharge between the events
  before it.
- Past that point each extra MW of load needs about **{slope:.0f} MW** of battery.
- **At +3.8 GW: {k0['bess_gwh']:.1f} GWh of battery alone, or {k100['bess_gwh']:.1f} GWh if the new load
  can switch off in the 100 highest-load hours** ({k100['shed_gwh']:.0f} GWh shed,
  {100 * k100['shed_gwh'] * 1000 / (3800 * len(load)):.2f}% of its annual energy).
- Curtailment hours are worth more than battery hours here because the binding events are long, rare
  and clustered.
""")

    st.markdown("#### Hourly dispatch in the worst week")
    choice = st.radio("Week shown", [WEEK_SIZING, WEEK_ENERGY], horizontal=True, key="sim_week")
    week = r["weeks"][choice]
    t0, t1 = pd.Timestamp(week["when"][0]), pd.Timestamp(week["when"][-1])
    show(dispatch_chart(week, growth_mw, limit, f"{day(t0, '%d %b')} – {day(t1, '%d %b %Y')}: +{growth_gw:.1f} GW flat load, "
                                                 f"K = {k}, battery {r['bess_mw']:,.0f} MW / {r['bess_gwh']:.1f} GWh"),
         "dispatch_chart")
    if r["span"]:
        a, b = (pd.Timestamp(v) for v in r["span"])
        note = (f"In this solution the battery is full at {day(a, '%d %b %H:%M')} and empty at {day(b, '%d %b %H:%M')}, "
                f"{(b - a) / pd.Timedelta(hours=1):.0f} hours later. That stretch sets its size.")
    elif r["bess_mw"] > 1:
        note = ("The battery never runs from full to empty: it is sized by power in the single highest hour, "
                "so the window is centred on the annual peak.")
    else:
        note = "No battery is needed at this setting, so the window is centred on the annual peak."
    st.caption(note + " The battery size is unique; the hour-by-hour dispatch is one of many that achieve it. "
               "The model has perfect foresight of the whole year.")

    check = table("peak_threshold_check_next_year").iloc[0]
    st.info(
        f"**Measured check against {int(check['year'])}:** with data to {day(check['last_hour'], '%d %b %Y')}, DOM load "
        f"exceeded the {SIM_YEAR} record in {int(check['hours_above_threshold'])} hours on "
        f"{int(check['days_above_threshold'])} days, by up to {check['max_excess_mw']:,.0f} MW. The limit used "
        "here is a reference line, not a physical capacity of the grid.")

    st.divider()
    st.subheader("Where could relief physically go? 34 Loudoun substation clusters")
    clusters = table("substation_clusters")
    st.markdown(
        "Each of the 126 county data center parcels is attached to its nearest ≥115 kV substation site "
        f"(straight-line distance); {len(clusters)} sites receive parcels. Load is **estimated** from building "
        "footprints. Land is vacant industrial acreage within 1.5 km that is not already in the county's data "
        "center pipeline. The score mixes the two percentile ranks with the weight you choose.")
    s = st.columns([2, 1, 1, 1])
    weight = s[0].slider("Weight on existing load (the rest goes to nearby vacant land), %", 0, 100, 50, 5,
                         key="site_weight") / 100
    viable = s[1].number_input("BESS-viable: min vacant acres", 5, 200, 20, 5, key="site_viable")
    locked = s[2].number_input("Land-locked: max vacant acres", 0, 20, 5, 1, key="site_locked")
    load_pct = s[3].number_input("High load: percentile of est. MW", 0, 90, 50, 10, key="site_load_pct")
    ranked, cut = classify(clusters, weight, viable, locked, load_pct)

    def acres(name):
        return one(clusters, name=name)["vacant_acres"]

    names = {"dtc": "DTC substation", "beau": "Beaumeade Substation",
             "cum": "Cumulus Substation + Nimbus Substation", "farm": "Farmwell Substation"}
    c = st.columns([3, 2])
    with c[0]:
        show(siting_chart(ranked, cut, viable, locked), "siting_chart")
    with c[1]:
        st.markdown(f"""
#### Two kinds of high-load site

**BESS-viable: load and land together**
- DTC: {one(clusters, name=names['dtc'])['est_mw_central']:,.0f} MW estimated,
  **{acres(names['dtc']):,.0f} vacant acres**
- Beaumeade: {one(clusters, name=names['beau'])['est_mw_central']:,.0f} MW estimated,
  **{acres(names['beau']):,.0f} vacant acres**

**Land-locked: the heaviest load, no room**
- Cumulus + Nimbus: {one(clusters, name=names['cum'])['est_mw_central']:,.0f} MW estimated,
  **{acres(names['cum']):,.0f} vacant acre**
- Farmwell: {one(clusters, name=names['farm'])['est_mw_central']:,.0f} MW estimated,
  **{acres(names['farm']):,.0f} vacant acres**

The two most loaded clusters have almost no vacant industrial land nearby. Relief there would have to be
on-site or behind the meter. Moving the weight slider toward load pushes them up the ranking; moving it
toward land pushes them down.
""")
        counts = ranked["class"].value_counts()
        st.caption("With the current thresholds: " + "; ".join(f"{v} × {k_.split(':')[0]}" for k_, v in counts.items())
                   + ". The thresholds are screening choices, not engineering limits: no verified "
                     "acres-per-MWh figure for battery sites was established in this project.")

    view = pd.DataFrame({
        "Rank": ranked["rank"], "Substation site": ranked["name"].map(short), "Class": ranked["class"],
        "Score": ranked["score"].round(3), "Est. MW": ranked["est_mw_central"].round(0),
        "MW low": ranked["est_mw_low"].round(0), "MW high": ranked["est_mw_high"].round(0),
        "Vacant acres": ranked["vacant_acres"].round(1),
        "of which entitled": ranked["vacant_acres_entitled"].round(1),
        "Largest vacant parcel, acres": ranked["largest_vacant_parcel_acres"].round(1),
        "DC parcels": ranked["dc_parcels"].astype(int), "kV": ranked["max_kv"].astype(int),
        "OSM-tagged IT MW": ranked["osm_tagged_it_mw"].round(0)})
    st.dataframe(view, hide_index=True, height=420, key="site_table")

    with st.expander("Method and caveats", expanded=True):
        st.markdown(f"""
**Peak-flexibility model**
- One weather year ({SIM_YEAR}) and perfect foresight. A different year would give different numbers.
  26 hours missing from the source data were not filled.
- The new load is a flat block with no shape of its own. The K curtailment hours are the K highest-load
  hours of the measured year, known in advance, and the block may switch off completely in them.
- The limit is zonal. It ignores which lines and transformers actually bind, and it is the highest load
  already served, not a rating.
- Battery: 4 hours of storage, 85% round-trip efficiency, state of charge equal at the start and end of
  the year. No cost data. This is a sizing bound, not a plan.

**Substation screening**
- Nearest substation is geometry, not the electrical feed. Utility territory, transformer ratings and
  loading are not public.
- Estimated MW = county building footprint × 1.56 kW/m² (range 1.11–2.14, Guidi et al. 2026). It is a
  nameplate estimate and includes buildings not yet energised.
- "Vacant" comes from county land records and says nothing about ownership, price or whether storage is
  a permitted use. Substation voltages are OpenStreetMap tags.
- At a 50% weight the score equals the published Mission 3 priority score.
""")


# ================================================================== page
def main():
    st.markdown(PAGE_CSS + HERO_HTML, unsafe_allow_html=True)
    st.markdown(
        "An audit of Loudoun County's \"Data Center Alley\" and the PJM Dominion (DOM) zone built entirely "
        "from public records: EPA and Virginia DEQ permits, county land records, OpenStreetMap, EIA hourly "
        "load and retail sales, and PJM auction results. **No synthetic data.** Each figure is labelled "
        "measured, regression or model.")
    tabs = st.tabs(["1 · Regulatory & Geospatial Audit", "2 · Meter Proof & Attribution",
                    "3 · Congestion & Capacity Pressures", "4 · Peak-Flexibility & Siting Simulator"])
    with tabs[0]:
        tab_audit()
    with tabs[1]:
        tab_meter()
    with tabs[2]:
        tab_prices()
    with tabs[3]:
        tab_simulator()
    h = table("dom_hourly")
    st.caption(
        f"Data: hourly load to {day(h['local_start'].max(), '%d %b %Y')}; day-ahead prices "
        f"{table('lmp_daily')['local_date'].min():%b %Y}–{table('lmp_daily')['local_date'].max():%b %Y}; EIA-861 "
        f"retail sales {int(table('utility_sector_year')['year'].min())}–"
        f"{int(table('utility_sector_year')['year'].max())}. The app reads compact Parquet files in data/app/ and "
        "makes no network calls; only the street background of the tab 1 map is loaded by your browser, from CARTO. Full method and dead "
        "ends: docs/FINDINGS.md.")


main()
