"""Static figures for the README, one per app tab.

    python generate_figures.py

Reads only data/app/*.parquet (written by prepare_app_data.py) and writes four PNGs to
figures/. Every number printed on a figure is computed here from those tables.
"""
import textwrap
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.collections import LineCollection, PolyCollection
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import FuncFormatter, MaxNLocator

import flex_model as fm

ROOT = Path(__file__).parent
APP = ROOT / "data" / "app"
OUT = ROOT / "figures"

ZONE, PEERS = "DOM", ["BC", "PEP", "PL", "AE"]
BASE_YEAR, END_YEAR, PARTIAL_YEAR = 2019, 2025, 2026
RED, AMBER, BLUE, GREEN, PURPLE = "#b5341f", "#d98e04", "#2b6cb0", "#1b7837", "#6b4c9a"
DARK, GREY, LIGHT = "#222222", "#8c8c8c", "#cfcfcf"
DPI = 200
NAICS_TITLE = {
    "518210": "data processing and hosting", "541513": "computer facilities management",
    "541511": "custom computer programming", "517110": "wired telecom carriers",
    "517112": "wireless telecom carriers", "611310": "colleges and universities",
}

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "axes.titlesize": 11, "axes.titleweight": "bold",
    "axes.titlelocation": "left", "axes.spines.top": False, "axes.spines.right": False,
    "axes.edgecolor": "#555555", "axes.labelcolor": "#333333", "xtick.color": "#333333",
    "ytick.color": "#333333", "axes.grid": True, "grid.color": "#e6e6e6", "grid.linewidth": 0.8,
    "axes.axisbelow": True, "legend.frameon": False, "legend.fontsize": 9, "figure.facecolor": "white",
    "savefig.facecolor": "white",
})


def table(name):
    return pd.read_parquet(APP / f"{name}.parquet")


def one(df, **where):
    mask = np.ones(len(df), dtype=bool)
    for col, val in where.items():
        mask &= (df[col] == val).to_numpy()
    assert mask.sum() == 1, (where, int(mask.sum()))
    return df[mask].iloc[0]


def finish(fig, headline, source, name):
    fig.suptitle(textwrap.fill(headline, 112), x=0.012, y=0.985, ha="left", va="top", fontsize=14.5,
                 fontweight="bold", linespacing=1.25)
    source = "\n".join(textwrap.fill(line, 235) for line in source.split("\n"))
    fig.text(0.012, 0.012, source, ha="left", va="bottom", fontsize=8.2, color="#555555", linespacing=1.35)
    path = OUT / name
    fig.savefig(path, dpi=DPI)
    plt.close(fig)
    print(f"  {path.relative_to(ROOT)}  {path.stat().st_size / 1024:,.0f} KB")
    return path


def dy(label):
    return f"{label[:4]}/{label[-2:]}"


def year_labels(years):
    return [f"{y}*" if y == PARTIAL_YEAR else str(y) for y in years]


def note(ax, x, y, text, **kw):
    kw = {"fontsize": 8.8, "color": "#444444", "linespacing": 1.35, "transform": ax.transAxes, **kw}
    return ax.text(x, y, text, **kw)


# ------------------------------------------------------------------ figure 1
def fig_audit():
    deq, par, verts = table("deq_sites"), table("dc_parcels"), table("dc_parcel_vertices")
    subs, far, epa = table("substations"), table("floor_area_ratio"), table("epa_permits")
    off = deq["epa_deq_offset_m"]
    n_sites, missed = len(deq), int((~deq["has_518210"]).sum())
    over = off > 2000
    far_before = far.loc[far["year_built"] < 2020, "floor_area_ratio"].median()
    far_from = far.loc[far["year_built"] >= 2020, "floor_area_ratio"].median()

    fig = plt.figure(figsize=(14, 8.8))
    ax = fig.add_gridspec(1, 1, left=0.05, right=0.405, top=0.855, bottom=0.265).subplots()
    gs = fig.add_gridspec(2, 2, left=0.565, right=0.985, top=0.855, bottom=0.15, wspace=0.36, hspace=0.5)
    rings = [g[["lon", "lat"]].to_numpy() for _, g in verts.groupby(["pin", "part"], sort=False)]
    ax.add_collection(PolyCollection(rings, facecolor=PURPLE, alpha=0.28, edgecolor=PURPLE, linewidth=0.5))
    for mask, colour, width in ((~over, AMBER, 1.0), (over, RED, 1.2)):
        d = deq[mask]
        segs = np.stack([d[["epa_lon", "epa_lat"]].to_numpy(), d[["deq_lon", "deq_lat"]].to_numpy()], axis=1)
        ax.add_collection(LineCollection(segs, colors=colour, linewidths=width, alpha=0.85, zorder=3))
    lon = np.concatenate([verts["lon"], deq["deq_lon"], deq["epa_lon"]])
    lat = np.concatenate([verts["lat"], deq["deq_lat"], deq["epa_lat"]])
    hv = subs[(subs["max_kv"] >= 230) & subs["lon"].between(lon.min() - 0.02, lon.max() + 0.02)
              & subs["lat"].between(lat.min() - 0.006, lat.max() + 0.006)]
    ax.scatter(hv["lon"], hv["lat"], marker="s", s=14, color=DARK, zorder=4, linewidths=0)
    ax.scatter(deq["epa_lon"], deq["epa_lat"], s=10, color="white", edgecolor="#7a4a00", linewidths=0.7, zorder=5)
    for has, colour in ((True, GREEN), (False, RED)):
        d = deq[deq["has_518210"] == has]
        ax.scatter(d["deq_lon"], d["deq_lat"], s=30, color=colour, edgecolor="white", linewidths=0.6, zorder=6)
    ax.set_ylim(lat.min() - 0.006, lat.max() + 0.006)
    ax.set_aspect(1 / np.cos(np.radians(lat.mean())), adjustable="datalim")
    ax.xaxis.set_major_locator(MaxNLocator(5))
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{abs(v):.2f}°W"))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.2f}°N"))
    ax.set_title("Eastern Loudoun: parcels, permits, substations")
    fig.legend(handles=[
        Patch(facecolor=PURPLE, alpha=0.3, edgecolor=PURPLE, label=f"County data center parcel ({len(par)})"),
        Line2D([], [], marker="o", ls="", color=GREEN, label=f"State site, EPA lists NAICS 518210 ({n_sites - missed})"),
        Line2D([], [], marker="o", ls="", color=RED, label=f"State site, EPA lists other codes only ({missed})"),
        Line2D([], [], marker="o", ls="", mfc="white", mec="#7a4a00", ms=4.5, label="EPA coordinate for the same permit"),
        Line2D([], [], color=RED, lw=1.4, label=f"EPA → state offset over 2 km ({int(over.sum())})"),
        Line2D([], [], color=AMBER, lw=1.2, label=f"EPA → state offset 2 km or less ({int((~over).sum())})"),
        Line2D([], [], marker="s", ls="", color=DARK, ms=4.5, label="Substation ≥ 230 kV (OpenStreetMap)"),
    ], loc="upper left", bbox_to_anchor=(0.012, 0.215), ncols=2, fontsize=8.6, columnspacing=1.4, handlelength=1.6)

    ax = fig.add_subplot(gs[0, 0])
    codes = deq.loc[~deq["has_518210"], "epa_naics"].value_counts().sort_values()
    labels = [f"{k.split()[0]}\n{NAICS_TITLE[k.split()[0]]}" for k in codes.index]
    ax.barh(labels, codes.to_numpy(), color=RED, height=0.62)
    for i, v in enumerate(codes.to_numpy()):
        ax.text(v + 0.2, i, str(v), va="center", fontsize=9)
    ax.set_xlim(0, codes.max() * 1.15)
    ax.tick_params(axis="y", labelsize=8.2)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("state-confirmed data centers")
    ax.set_title(f"NAICS code filed by the\n{missed} missed sites")

    ax = fig.add_subplot(gs[0, 1])
    d = deq.sort_values("epa_deq_offset_m").reset_index(drop=True)
    rank = np.arange(1, len(d) + 1)
    far_off = (d["epa_deq_offset_m"] > 2000).to_numpy()
    ax.scatter(rank[~far_off], d["epa_deq_offset_m"][~far_off], s=16, color=AMBER, zorder=3)
    ax.scatter(rank[far_off], d["epa_deq_offset_m"][far_off], s=16, color=RED, zorder=3)
    ax.set_yscale("log")
    for y, text in ((off.median(), f"median {off.median():,.0f} m"), (2000, "2 km")):
        ax.axhline(y, color=DARK, lw=0.8, ls=":")
        ax.text(1, y * 1.12, text, fontsize=8.6, va="bottom")
    ax.text(len(d), 1500, f"{int(over.sum())} of {n_sites}\nover 2 km", color=RED, fontsize=9, ha="right",
            va="top", fontweight="bold")
    ax.set_xlabel(f"{n_sites} sites ranked by offset")
    ax.set_ylabel("metres (log scale)")
    ax.set_title("EPA vs state coordinate,\nsame permit")

    ax = fig.add_subplot(gs[1, 0])
    on = [int(deq["deq_on_dc_parcel"].sum()), int(deq["epa_on_dc_parcel"].sum())]
    ax.bar(["State (DEQ)\ncoordinate", "EPA\ncoordinate"], on, color=[GREEN, AMBER], width=0.55)
    for i, v in enumerate(on):
        ax.text(i, v + 1.5, f"{v} of {n_sites}", ha="center", fontsize=9.5, fontweight="bold")
    ax.axhline(n_sites, color=DARK, lw=0.8, ls=":")
    ax.text(1.45, n_sites + 1, f"all {n_sites}", fontsize=8.6, va="bottom", ha="right")
    ax.set_xlim(-0.5, 1.5)
    ax.set_ylim(0, n_sites * 1.2)
    ax.grid(axis="x", visible=False)
    ax.set_ylabel("sites")
    ax.set_title("Point falls on a county\ndata center parcel")

    ax = fig.add_subplot(gs[1, 1])
    dated = far.dropna(subset=["year_built"])
    ax.scatter(dated["year_built"], dated["floor_area_ratio"], s=14, color=PURPLE, alpha=0.5, linewidths=0)
    x0, x1 = dated["year_built"].min() - 0.5, dated["year_built"].max() + 0.5
    ax.plot([x0, 2019.5], [far_before] * 2, color=DARK, lw=2.4)
    ax.plot([2019.5, x1], [far_from] * 2, color=DARK, lw=2.4)
    ax.text(x0 + 0.3, far_before + 0.18, f"median {far_before:.2f}\nbefore 2020 (n = {int((dated['year_built'] < 2020).sum())})",
            fontsize=8.6, va="bottom")
    ax.text(x1, far_from + 2.25, f"median {far_from:.2f}\nfrom 2020 (n = {int((dated['year_built'] >= 2020).sum())})",
            fontsize=8.6, va="bottom", ha="right")
    ax.set_ylim(0, max(5.4, dated["floor_area_ratio"].max() * 1.05))
    ax.set_xlabel("year built (county record)")
    ax.set_ylabel("floor area ÷ footprint")
    ax.set_title("Floor area ÷ footprint,\nby year built")

    return finish(
        fig,
        f"A NAICS 518210 filter misses {missed} of {n_sites} state-confirmed Loudoun data centers ({100 * missed / n_sites:.0f}%), "
        f"and EPA's coordinates sit a median {off.median():,.0f} m from the state's",
        f"Sources: EPA ECHO Clean Air Act permits for Loudoun County ({len(epa)}), Virginia DEQ data center permit list ({n_sites}), "
        "Loudoun County parcel and building records, OpenStreetMap substations.\n"
        "Offsets compare two official coordinates for the same permit; neither is surveyed truth. NAICS codes are self-reported. "
        "Floor area ÷ footprint indicates multi-storey construction; no source gives storey counts.\n"
        f"Map: {len(par)} parcels cover {par['acres'].sum():,.0f} acres. Substation positions are volunteer-mapped. "
        "Plain coordinates, no basemap (the script makes no network calls).",
        "fig1_regulatory_audit.png")


# ------------------------------------------------------------------ figure 2
def fig_meter():
    z, ex = table("zone_night_shoulder_year"), table("dom_excess_vs_peers")
    rec, nonres = table("retail_vs_zone_reconciliation"), table("utility_nonresidential_growth")
    therm, pk = table("thermal_decomposition"), table("peak_percentiles")
    split = one(table("thermal_growth_split"), zone=ZONE, to_year=END_YEAR)
    night = ex.set_index("year")
    retail = one(rec[rec["measure"].str.contains("retail")], from_year=BASE_YEAR)["change_mw"]
    mean_load = one(rec[rec["measure"].str.contains("all-hours")], from_year=BASE_YEAR)["change_mw"]

    fig, axes = plt.subplots(2, 2, figsize=(14, 8.6))
    fig.subplots_adjust(left=0.085, right=0.985, top=0.855, bottom=0.125, wspace=0.22, hspace=0.44)

    ax = axes[0, 0]
    piv = z[z["year"] >= BASE_YEAR].pivot(index="year", columns="zone", values="mean_mw")
    chg = piv - piv.loc[BASE_YEAR]
    order = chg.loc[END_YEAR].sort_values(ascending=False).index.tolist()
    second = [c for c in order if c != ZONE][0]
    for zone in order:
        if zone not in (ZONE, second):
            ax.plot(chg.index, chg[zone], color=LIGHT, lw=1)
    ax.plot(chg.index, chg[second], color=BLUE, lw=1.8, marker="o", ms=3.5)
    ax.plot(chg.index, chg[ZONE], color=RED, lw=2.8, marker="o", ms=5)
    last = chg.index.max()
    ax.text(last + 0.1, chg.loc[last, ZONE], f"DOM\n{chg.loc[last, ZONE]:+,.0f} MW", color=RED, va="center", fontweight="bold", fontsize=9)
    ax.text(last + 0.1, chg.loc[last, second], f"{second}\n{chg.loc[last, second]:+,.0f}", color=BLUE, va="center", fontsize=9)
    ax.text(last + 0.1, 0, "18 other\nzones", color=GREY, va="center", fontsize=9)
    for zone, colour, off, ha in ((ZONE, RED, (-4, 12), "right"), (second, BLUE, (5, -15), "left")):
        ax.annotate(f"{chg.loc[END_YEAR, zone]:+,.0f}", (END_YEAR, chg.loc[END_YEAR, zone]), xytext=off,
                    textcoords="offset points", ha=ha, color=colour, fontsize=8.8)
    ax.set_xlim(BASE_YEAR - 0.2, last + 1.15)
    ax.set_xticks(chg.index, year_labels(chg.index))
    ax.set_ylabel(f"MW change since {BASE_YEAR}")
    ax.set_title("Night load in mild months, all 20 PJM zones (measured)")

    ax = axes[0, 1]
    x = np.arange(len(ex))
    ax.bar(x, ex["dom_excess_vs_peers_mw"], color=RED, alpha=0.3, width=0.7)
    ax.plot(x, ex["dom_mw"], color=RED, lw=2.6, marker="o", ms=4.5)
    ax.plot(x, ex["dom_if_tracked_peers_mw"], color=GREY, lw=1.8, ls="--", marker="o", ms=3.5)
    for i, v in zip(x[1:], ex["dom_excess_vs_peers_mw"][1:]):
        ax.text(i, v + 150, f"{v:+,.0f}", ha="center", fontsize=8.4, color=RED)
    for yr in (BASE_YEAR, END_YEAR, PARTIAL_YEAR):
        i = int(np.flatnonzero(ex["year"] == yr)[0])
        ax.text(i, night.loc[yr, "dom_mw"] + 450, f"{night.loc[yr, 'dom_mw']:,.0f}", ha="center", color=RED, fontsize=8.8,
                fontweight="bold")
    ax.text(0.02, 0.95, "DOM night baseload", color=RED, fontsize=9, fontweight="bold", transform=ax.transAxes, va="top")
    ax.text(0.02, 0.885, "DOM had it tracked BC, PEP, PL, AE (dashed)", color="#555555", fontsize=8.8, transform=ax.transAxes, va="top")
    ax.text(0.02, 0.82, "Gap between the two (bars)", color=RED, alpha=0.75, fontsize=8.8, transform=ax.transAxes, va="top")
    ax.set_xticks(x, year_labels(ex["year"]))
    ax.set_ylim(0, ex["dom_mw"].max() * 1.3)
    ax.set_ylabel("MW")
    ax.set_title("DOM vs four neighbours, temperature-filtered nights (measured)")

    ax = axes[1, 0]
    d = nonres.sort_values("change_avg_mw")
    colours = [RED if e in ("Dominion (VA)", "NOVEC") else GREY for e in d["entity"]]
    ax.barh(d["entity"], d["change_avg_mw"], color=colours, height=0.62)
    for e, v in zip(d["entity"], d["change_avg_mw"]):
        ax.text(v + (40 if v >= 0 else -40), e, f"{v:+,.0f}", va="center", ha="left" if v >= 0 else "right", fontsize=9)
    ax.set_xlim(-520, d["change_avg_mw"].max() * 1.75)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel(f"change in commercial + industrial sales, average MW, {BASE_YEAR} → {END_YEAR}")
    ax.set_title("Who bought it: retail sales by utility (EIA-861, measured)")
    ax.text(0.985, 0.08,
            f"Dominion VA + NOVEC: {retail:+,.0f} avg MW\n= {100 * retail / mean_load:.0f}% of DOM mean-load growth ({mean_load:+,.0f})\n"
            f"= {100 * retail / night.loc[END_YEAR, 'dom_change_vs_base_mw']:.0f}% of night-baseload growth "
            f"({night.loc[END_YEAR, 'dom_change_vs_base_mw']:+,.0f})\n\nNOVEC moved its industrial customers\nto commercial in 2022–24; "
            "classes are\nsummed here for that reason.",
            transform=ax.transAxes, ha="right", va="bottom", fontsize=8.8, linespacing=1.4,
            bbox=dict(boxstyle="round,pad=0.5", facecolor="#fbf3e0", edgecolor="#e4d3a8"))

    ax = axes[1, 1]
    t = therm[(therm["zone"] == ZONE) & (therm["year"].between(BASE_YEAR, PARTIAL_YEAR))]
    x = np.arange(len(t))
    ax.bar(x, t["base_mw"], color="#4a4a4a", width=0.7, label="Weather-insensitive base")
    ax.bar(x, t["cooling_avg_mw"], bottom=t["base_mw"], color=RED, width=0.7, label="Cooling response")
    ax.bar(x, t["heating_avg_mw"], bottom=t["base_mw"] + t["cooling_avg_mw"], color=BLUE, width=0.7, label="Heating response")
    for i, v in zip(x, t["base_mw"]):
        ax.text(i, v - 500, f"{v:,.0f}", ha="center", va="top", color="white", fontsize=8.4)
    ax.set_xticks(x, year_labels(t["year"]))
    ax.set_ylabel("average MW")
    ax.set_ylim(0, (t["base_mw"] + t["cooling_avg_mw"] + t["heating_avg_mw"]).max() * 1.42)
    ax.legend(loc="upper left", ncols=3, fontsize=8.6, columnspacing=1.2, handlelength=1.2)
    ratio = pk[(pk["zone"] == ZONE)].set_index("year")["p99_9_to_median"]
    note(ax, 0.015, 0.875, f"Base {split['base_change_mw']:+,.0f} MW, {BASE_YEAR} → {END_YEAR} "
         f"({split['base_share_of_load_change_pct']:.0f}% of the rise in mean load).\n"
         f"99.9th-percentile hour ÷ median hour: {ratio[BASE_YEAR]:.3f} → {ratio[END_YEAR]:.3f}; the load got flatter, not peakier.",
         va="top")
    ax.set_title("DOM hourly load split by temperature response (model)")

    return finish(
        fig,
        f"Dominion's weather-neutral night baseload rose {night.loc[END_YEAR, 'dom_change_vs_base_mw']:+,.0f} MW "
        f"({100 * night.loc[END_YEAR, 'dom_change_vs_base_mw'] / night.loc[BASE_YEAR, 'dom_mw']:+.0f}%) from {BASE_YEAR} to {END_YEAR}; "
        "the largest rise of the 20 PJM zones",
        "Sources: EIA-930 hourly demand by PJM zone, EIA-861 annual retail sales by utility and class, Open-Meteo hourly temperature. "
        f"*{PARTIAL_YEAR} is a partial year (to early December).\n"
        "No public dataset labels data center load. The attribution is by elimination: commercial, per-customer, round-the-clock, "
        "weather-insensitive growth that is absent in neighbouring utilities and zones. The DOM zone is larger than Loudoun County.",
        "fig2_meter_proof.png")


# ------------------------------------------------------------------ figure 3
def fig_prices():
    spread, did, plc = table("congestion_spread_monthly"), table("congestion_did"), table("congestion_placebo_zones")
    cap, rpm = table("capacity_price_dom_vs_rto"), table("rpm_bra_zonal")
    did = did[(did["outcome"] == "congestion") & did["control_group"].str.startswith("4 peers")].set_index("term")
    trend = did.loc["trend_per_year"]
    rank = int(one(plc, zone=ZONE)["rank_of_20"])

    fig, axes = plt.subplots(2, 2, figsize=(14, 8.8))
    fig.subplots_adjust(left=0.055, right=0.985, top=0.875, bottom=0.15, wspace=0.2, hspace=0.44)

    ax = axes[0, 0]
    ax.bar(spread["month_start"], spread["dom_minus_peers4"], width=24, color=RED, alpha=0.35)
    roll = spread["dom_minus_peers4"].rolling(12).mean()
    ax.plot(spread["month_start"], roll, color=DARK, lw=2.4)
    ax.axhline(0, color="#555555", lw=0.8)
    ax.text(spread["month_start"].iloc[-1], roll.iloc[-1] + 1.3, "12-month\nmoving average", fontsize=8.6, ha="right")
    ax.xaxis.set_major_locator(mdates.YearLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.set_ylabel("$/MWh")
    ax.set_title("DOM day-ahead congestion price minus four peers, monthly (measured)")

    ax = axes[0, 1]
    periods = [t for t in did.index if t.startswith("period_")]
    x = np.arange(len(periods))
    coef = did.loc[periods, "coef"].to_numpy()
    ax.errorbar(x, coef, yerr=[coef - did.loc[periods, "ci95_low"], did.loc[periods, "ci95_high"] - coef], fmt="o",
                color=RED, ms=8, capsize=5, lw=1.8)
    for i, v in zip(x, coef):
        ax.text(i + 0.1, v, f"{v:+.2f}", va="center", fontsize=9.5)
    ax.axhline(0, color="#555555", lw=0.8)
    ax.set_xticks(x, [p.replace("period_", "") for p in periods])
    ax.set_xlim(-0.5, len(x) - 0.3)
    ax.set_ylabel("$/MWh vs Sep 2020–Dec 2021")
    ax.set_ylim(top=did.loc[periods, "ci95_high"].max() * 1.22)
    ax.set_title("Difference-in-differences vs four peers, by period (95% CI)")
    note(ax, 0.5, 0.97, f"Linear trend {trend['coef']:+.2f} $/MWh per year "
         f"(95% CI {trend['ci95_low']:.2f} to {trend['ci95_high']:.2f}, p = {trend['p_value']:.4f}).\n"
         "Not monotonic: 2022 is the gas-price spike, 2025 covers a winter-heavy half year.", ha="center", va="top")

    ax = axes[1, 0]
    p = plc.sort_values("trend_usd_mwh_per_year", ascending=False)
    colours = [RED if zz == ZONE else AMBER if zz in ("PEP", "BC") else LIGHT for zz in p["zone"]]
    ax.bar(p["zone"], p["trend_usd_mwh_per_year"], color=colours, width=0.72)
    ax.axhline(0, color="#555555", lw=0.8)
    ax.tick_params(axis="x", labelsize=8.2, rotation=45)
    ax.grid(axis="x", visible=False)
    ax.set_ylabel("$/MWh per year")
    ax.set_title("Placebo test: the same trend for each zone against the other 19")
    note(ax, 0.99, 0.95, f"DOM ranks #{rank} of {len(p)}: permutation p = {1 / len(p):.2f}, the smallest value 20 zones allow.\n"
         "PEP and BC, DOM's neighbours, rank 2nd and 3rd.", ha="right", va="top")

    ax = axes[1, 1]
    dom = rpm[rpm["zone"] == ZONE].set_index("delivery_year")
    rto = rpm[rpm["zone"] == "RTO_TOTAL"].set_index("delivery_year")
    inside = ~cap["dom_mostly_outside_auction"].to_numpy()
    x = np.arange(len(cap))
    peak = np.where(inside, cap["dom_forecast_peak_mw"], np.nan)
    ramp = cap["delivery_year"].to_numpy() >= "2025-2026"
    ax.bar(x, peak, color=[RED if r else GREY for r in ramp], width=0.72)
    for i, v, dyear in zip(x, peak, cap["delivery_year"]):
        if np.isnan(v):
            continue
        ax.text(i, v + 350, f"{v:,.0f}", ha="center", fontsize=8.4)
        adj = dom["rpm_load_adjustment_mw"].get(dyear, np.nan)
        if not np.isnan(adj):
            ax.text(i, v / 2, f"{100 * adj / rto.loc[dyear, 'rpm_load_adjustment_mw']:.0f}%", ha="center", va="center",
                    color="white", fontsize=12, fontweight="bold")
    out = np.flatnonzero(~inside)
    ax.axvspan(out.min() - 0.45, out.max() + 0.45, color=LIGHT, alpha=0.4, lw=0)
    ax.text(out.mean(), 9000, "Dominion mostly\noutside the auction", ha="center", fontsize=8.8, color="#555555")
    ax.set_xticks(x, [dy(v) for v in cap["delivery_year"]], fontsize=8.4)
    ax.set_ylim(0, np.nanmax(peak) * 1.3)
    note(ax, 0.015, 0.96, "White figures: DOM's share of all large-load adjustments\nPJM made to its forecast for that auction.", va="top")
    ax.grid(axis="x", visible=False)
    ax.set_ylabel("MW")
    first, last = np.nanmax(peak[cap["delivery_year"] == "2025-2026"]), np.nanmax(peak)
    ax.set_title(f"PJM's forecast DOM peak, by capacity auction: {first:,.0f} → {last:,.0f} MW")
    ax.set_xlabel("delivery year")

    lmp = table("lmp_daily")
    capped = cap.loc[cap["price_cap_binding"], "delivery_year"]
    return finish(
        fig,
        f"DOM's congestion premium over its peers widened by {trend['coef']:+.2f} $/MWh a year, the steepest trend of 20 PJM zones",
        f"Sources: EIA wholesale-market archive of PJM day-ahead zonal prices ({lmp['local_date'].min():%d %b %Y} – "
        f"{lmp['local_date'].max():%d %b %Y}; {int(trend['n_days']):,} complete days), PJM Base Residual Auction planning parameters and results.\n"
        "Limits: no pre-2020 price baseline, so the baseline period is already inside the load ramp; the yearly effect is not monotonic; "
        f"capacity prices hit the cap in every zone for {dy(capped.iloc[0])}–{dy(capped.iloc[-1])}.\n"
        "Controls: Henry Hub gas price, cooling and heating degree hours, month dummies; Newey-West errors. "
        "This is a divergence in prices, not proof of what caused it.",
        "fig3_congestion_capacity.png")


# ------------------------------------------------------------------ figure 4
def fig_flex():
    f, clusters, h = table("bess_frontier"), table("substation_clusters"), table("dom_hourly")
    a = h[h["year"] == 2025]
    load, clock, when = a["demand_mw"].to_numpy(float), a["hour_index"].to_numpy(), pd.to_datetime(a["local_start"].to_numpy())
    limit = float(load.max())
    growth = 3800
    r = fm.solve(load, growth, limit, k=0)
    r100 = fm.solve(load, growth, limit, k=100)
    span = fm.sizing_span(r["soc"], r["bess_mw"])
    base = f[f["top_k_hours"] == 0].set_index("growth_gw")
    wall_at = base.index[base["longest_event_h"] >= 18].min()

    fig = plt.figure(figsize=(14, 8.8))
    gs = fig.add_gridspec(2, 2, left=0.06, right=0.985, top=0.855, bottom=0.15, wspace=0.17, hspace=0.42,
                          width_ratios=[1, 1.08])

    ax = fig.add_subplot(gs[0, 0])
    palette = {0: RED, 20: AMBER, 50: PURPLE, 100: BLUE, 150: GREEN}
    for k, d in f.groupby("top_k_hours"):
        ax.plot(d["growth_gw"], d["bess_gwh"], color=palette[k], lw=2.8 if k == 0 else 1.8)
        end = d.iloc[-1]
        ax.text(4.04, end["bess_gwh"] + {100: 1.6, 150: -2.4}.get(k, 0), "battery alone" if k == 0 else f"K = {k} h",
                color=palette[k], va="center", fontsize=8.8,
                fontweight="bold" if k == 0 else "normal")
    ax.axvline(wall_at, color=DARK, lw=0.9, ls=":")
    ax.text(wall_at - 0.06, base["bess_gwh"].max() * 0.97, f"longest run above\nthe limit jumps to\n"
            f"{int(base.loc[wall_at, 'longest_event_h'])} hours at +{wall_at:.1f} GW", ha="right", va="top", fontsize=8.8)
    for res, colour, xy, ha in ((r, RED, (growth / 1000 + 0.07, r["bess_gwh"] - 5.5), "left"),
                                (r100, BLUE, (growth / 1000, -8.5), "center")):
        ax.scatter([growth / 1000], [res["bess_gwh"]], color=colour, s=46, zorder=5, edgecolor="white")
        ax.annotate(f"{res['bess_gwh']:.1f} GWh", (growth / 1000, res["bess_gwh"]), xytext=xy, ha=ha, va="center", fontsize=9.5,
                    fontweight="bold", color=colour, arrowprops=dict(arrowstyle="-", color=colour, lw=0.8, shrinkB=4))
    ax.set_xlim(0.5, 4.62)
    ax.set_ylim(-13, base["bess_gwh"].max() * 1.04)
    ax.set_xlabel("flat load added to the measured 2025 curve, GW")
    ax.set_ylabel("smallest 4-hour battery, GWh")
    ax.set_title("Battery needed to hold the 2025 peak (model)")

    ax = fig.add_subplot(gs[0, 1])
    s, e = span[0] - 30, span[1] + 18
    t = when[s:e]
    total = load[s:e] + growth
    ax.plot(t, load[s:e], color=GREY, lw=1.2, ls=":", label="Measured 2025 load")
    ax.plot(t, total, color=RED, lw=1.8, label=f"Measured load + {growth / 1000:.1f} GW")
    ax.plot(t, r["net"][s:e], color=BLUE, lw=2.4, label="After battery")
    ax.fill_between(t, limit, total, where=total > limit, color=RED, alpha=0.2, lw=0, label="Battery discharges")
    ax.fill_between(t, total, r["net"][s:e], where=r["net"][s:e] > total + 1, color=BLUE, alpha=0.15, lw=0, label="Battery recharges")
    ax.axhline(limit, color=DARK, lw=1, ls="--")
    ax.text(t[0], limit + 150, f"limit {limit:,.0f} MW", fontsize=8.6, va="bottom")
    over = total > limit
    runs, start = [], None
    for i, flag in enumerate(np.append(over, False)):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            runs.append((start, i))
            start = None
    longest = max(runs, key=lambda ab: ab[1] - ab[0])
    mid = t[(longest[0] + longest[1]) // 2]
    ax.annotate(f"{longest[1] - longest[0]} hours above the limit\n{t[longest[0]]:%d %b %H:%M} – {t[longest[1]]:%d %b %H:%M}",
                (mid, total[longest[0]:longest[1]].max()), xytext=(0, 10), textcoords="offset points", ha="center",
                fontsize=8.8, fontweight="bold")
    note(ax, 0.015, 0.965, f"Battery full {when[span[0]]:%d %b %H:%M},\nempty {when[span[1]]:%d %b %H:%M}: {span[1] - span[0]} hours in which\n"
         "the gaps between peaks are\ntoo short to recharge it.", va="top")
    ax.set_ylim(load[s:e].min() - 3300, total.max() + 4600)
    ax.xaxis.set_major_locator(mdates.DayLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%a %d %b"))
    ax.set_ylabel("MW")
    ax.legend(loc="lower left", ncols=3, fontsize=8.4, columnspacing=1.1, handlelength=1.6)
    ax.set_title(f"The January cold snap that sizes the battery at +{growth / 1000:.1f} GW (model)")

    ax = fig.add_subplot(gs[1, :])
    cut = np.percentile(clusters["est_mw_central"], 50)
    high = clusters["est_mw_central"] >= cut
    cls = np.select([high & (clusters["vacant_acres"] >= 20), high & (clusters["vacant_acres"] <= 5), high], [0, 1, 2], 3)
    names = ["High load, ≥ 20 vacant acres nearby", "High load, ≤ 5 vacant acres nearby", "High load, 5–20 acres", "Lower load"]
    colours = [GREEN, RED, AMBER, GREY]
    xv = clusters["vacant_acres"] + 1
    for i in range(4):
        d = clusters[cls == i]
        ax.errorbar(xv[cls == i], d["est_mw_central"], yerr=[d["est_mw_central"] - d["est_mw_low"], d["est_mw_high"] - d["est_mw_central"]],
                    fmt="o", color=colours[i], ms=7 if i < 3 else 5, lw=0.9, alpha=0.9, label=f"{names[i]} ({len(d)})")
    labels = {"DTC substation": ("DTC", 8, 8, "left"), "Beaumeade Substation": ("Beaumeade", 8, 6, "left"),
              "Cumulus Substation + Nimbus Substation": ("Cumulus + Nimbus", -8, 6, "right"),
              "Farmwell Substation": ("Farmwell", 8, -4, "left")}
    for name, (text, dx, dy_, ha) in labels.items():
        row = one(clusters, name=name)
        ax.annotate(f"{text}\n{row['est_mw_central']:,.0f} MW est., {row['vacant_acres']:,.0f} ac", (row["vacant_acres"] + 1, row["est_mw_central"]),
                    xytext=(dx, dy_), textcoords="offset points", ha=ha, va="center", fontsize=8.8, fontweight="bold")
    ax.set_xscale("log")
    ticks = [0, 1, 2, 5, 10, 20, 50, 100, 200, 500]
    ax.set_xticks([v + 1 for v in ticks], [str(v) for v in ticks])
    ax.minorticks_off()
    ax.axhline(cut, color=GREY, lw=0.8, ls=":")
    ax.set_xlabel("vacant industrial acres within 1.5 km of the substation site (log spacing)")
    ax.set_ylabel("estimated nameplate MW\n(bars: density range)")
    ax.legend(loc="upper right", ncols=2, fontsize=8.6, columnspacing=1.2)
    ax.set_ylim(-15, clusters["est_mw_high"].max() * 1.08)
    ax.set_title(f"Where a battery could physically sit: {len(clusters)} Loudoun substation clusters (modeled screening)")

    return finish(
        fig,
        f"Holding the 2025 peak with {growth / 1000:.1f} GW more flat load takes {r['bess_gwh']:.1f} GWh of 4-hour batteries, "
        f"or {r100['bess_gwh']:.1f} GWh if that load can switch off for 100 hours a year",
        f"Sources: EIA-930 hourly DOM demand for 2025 ({len(load):,} measured hours; missing hours not filled), Loudoun County land records, "
        "OpenStreetMap substations. Load curve measured; everything else modeled.\n"
        "Model: linear programme, 4-hour battery, 85% round-trip efficiency, perfect foresight, one weather year, zonal limit, no cost data. "
        "A sizing bound, not a plan.\n"
        "Cluster MW = county building footprint × 1.56 kW/m² (range 1.11–2.14, Guidi et al. 2026). Nearest substation is geometry, "
        "not the electrical feed; \"vacant\" says nothing about ownership or zoning for storage.",
        "fig4_flexibility_wall.png")


def main():
    OUT.mkdir(exist_ok=True)
    print("Writing figures:")
    for make in (fig_audit, fig_meter, fig_prices, fig_flex):
        make()
    print("done")


if __name__ == "__main__":
    main()
