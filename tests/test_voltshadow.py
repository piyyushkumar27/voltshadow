"""VoltShadow test suite.

    pytest -q

(a) every headline number printed in README.md is recomputed from data/app/ and must
    appear in the README exactly as it would be formatted from the data;
(b) every file that .gitignore leaves tracked is under 90 MB;
(c) the Streamlit app runs, tab by tab and control by control, without an exception
    and without opening a network connection.

Nothing here downloads data or reads the working database.
"""
import json
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "data" / "app"
sys.path.insert(0, str(ROOT))

import flex_model as fm  # noqa: E402

MAX_FILE_MB = 90
APP_DATA_BUDGET_MB = 15
ZONE, BASE_YEAR, END_YEAR, PARTIAL_YEAR = "DOM", 2019, 2025, 2026
FIGURES = ["fig1_regulatory_audit.png", "fig2_meter_proof.png", "fig3_congestion_capacity.png",
           "fig4_flexibility_wall.png"]
TABS = ["1 · Regulatory & Geospatial Audit", "2 · Meter Proof & Attribution",
        "3 · Congestion & Capacity Pressures", "4 · Peak-Flexibility & Siting Simulator"]


# ------------------------------------------------------------------ helpers
def table(name):
    return pd.read_parquet(APP / f"{name}.parquet")


def one(df, **where):
    mask = np.ones(len(df), dtype=bool)
    for col, val in where.items():
        mask &= (df[col] == val).to_numpy()
    assert mask.sum() == 1, (where, int(mask.sum()))
    return df[mask].iloc[0]


def flat(text):
    """Collapse whitespace and line-wrap so a claim can span a line break."""
    return re.sub(r"\s+", " ", text)


def minus(text):
    return text.replace("-", "−")


def day(ts):
    return f"{ts.day} {ts:%b %Y}"


def frontier(k):
    """Stored battery sizes for one curtailment setting, indexed by added load in GW (one decimal)."""
    f = table("bess_frontier")
    f = f[f["top_k_hours"] == k].copy()
    f.index = f["growth_gw"].round(1)
    return f


@pytest.fixture(scope="module")
def readme():
    return flat((ROOT / "README.md").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def kit():
    return flat((ROOT / "PORTFOLIO_KIT.md").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def profile():
    h = table("dom_hourly")
    a = h[h["year"] == END_YEAR]
    return a["demand_mw"].to_numpy(float), a["hour_index"].to_numpy(), pd.to_datetime(a["local_start"].to_numpy())


@pytest.fixture(scope="module")
def solved(profile):
    load, _, _ = profile
    limit = float(load.max())
    return {k: fm.solve(load, 3800, limit, k=k) for k in (0, 100)}


# ------------------------------------------------------------------ (a) README claims
def audit_claims():
    deq, par, far, epa = table("deq_sites"), table("dc_parcels"), table("floor_area_ratio"), table("epa_permits")
    off = deq["epa_deq_offset_m"]
    n, missed = len(deq), int((~deq["has_518210"]).sum())
    codes = deq.loc[~deq["has_518210"], "epa_naics"].value_counts()
    far_points = deq[off > 2000].groupby(["epa_lat", "epa_lon"]).size()
    sub = one(table("substation_siting_test"), distance_to="substation >= 115 kV")
    env = table("mw_envelope")
    env = env[env["footprint_source"] == "county_footprints_ge_1000m2"].set_index("density")["nameplate_mw"]
    before = far.loc[far["year_built"] < 2020, "floor_area_ratio"].median()
    after = far.loc[far["year_built"] >= 2020, "floor_area_ratio"].median()
    return {
        "permits_total": f"{len(epa)} Clean Air Act permits",
        "naics_missed": f"{missed} of {n}",
        "naics_missed_pct": f"({100 * missed / n:.0f}%)",
        "naics_top_code": f"{codes.index[0]} ({codes.iloc[0]})",
        "real_estate_codes": f"{int(epa['has_real_estate_naics'].sum())} of {len(epa)}",
        "offset_median": f"{off.median():,.0f} m",
        "offset_over_2km": f"{int((off > 2000).sum())} of {n}",
        "offset_max": f"{off.max():,.0f} m",
        "offset_shared_points": f"{int(far_points[far_points > 1].sum())} of the {int((off > 2000).sum())}",
        "on_parcel_deq": f"{int(deq['deq_on_dc_parcel'].sum())} of {n}",
        "on_parcel_epa": f"{int(deq['epa_on_dc_parcel'].sum())} of {n}",
        "parcels": f"{len(par)} parcels",
        "parcel_acres": f"{par['acres'].sum():,.0f} acres",
        "substation_medians": f"{sub['dc_median_m']:,.0f} m vs {sub['ctl_median_m']:,.0f} m",
        "mw_envelope": f"{env['p25']:,.0f}–{env['p75']:,.0f} MW",
        "floor_area_ratio": f"{before:.2f} → {after:.2f}",
    }


def meter_claims():
    ex = table("dom_excess_vs_peers").set_index("year")
    rec = table("retail_vs_zone_reconciliation")
    retail = one(rec[rec["measure"].str.contains("retail")], from_year=BASE_YEAR)["change_mw"]
    mean_load = one(rec[rec["measure"].str.contains("all-hours")], from_year=BASE_YEAR)["change_mw"]
    night = ex.loc[END_YEAR, "dom_change_vs_base_mw"]
    nonres = table("utility_nonresidential_growth").set_index("entity")
    novec = table("utility_sector_growth")
    novec = novec[novec["entity"] == "NOVEC"].set_index("sector")
    zones = table("zone_night_growth").set_index("zone")
    split = one(table("thermal_growth_split"), zone=ZONE, to_year=END_YEAR)
    ratio = table("peak_percentiles")
    ratio = ratio[ratio["zone"] == ZONE].set_index("year")["p99_9_to_median"]
    boot = one(table("peak_shift_bootstrap"), zone=ZONE, to_year=END_YEAR, statistic="p99_9_to_median")
    shares = sorted([100 * retail / night, 100 * retail / mean_load])
    return {
        "night_levels": f"{ex.loc[BASE_YEAR, 'dom_mw']:,.0f} → {ex.loc[END_YEAR, 'dom_mw']:,.0f} MW",
        "night_change": f"{night:+,.0f} MW",
        "night_change_pct": f"{100 * night / ex.loc[BASE_YEAR, 'dom_mw']:+.0f}%",
        "night_partial_year": f"{ex.loc[PARTIAL_YEAR, 'dom_mw']:,.0f} MW",
        "excess_end_year": f"{ex.loc[END_YEAR, 'dom_excess_vs_peers_mw']:+,.0f} MW",
        "excess_partial_year": f"{ex.loc[PARTIAL_YEAR, 'dom_excess_vs_peers_mw']:+,.0f} MW",
        "all_zones_dom": f"{zones.loc[ZONE, 'change_mw']:+,.0f} MW",
        "all_zones_runner_up": f"{zones.drop(ZONE)['change_mw'].idxmax()} at {zones.drop(ZONE)['change_mw'].max():+,.0f} MW",
        "retail_change": f"{retail:+,.0f} average MW",
        "retail_share": f"{shares[0]:.0f}–{shares[1]:.0f}%",
        "retail_dominion": f"{nonres.loc['Dominion (VA)', 'change_avg_mw']:+,.0f}",
        "retail_novec": f"{nonres.loc['NOVEC', 'change_avg_mw']:+,.0f}",
        "mean_load_change": f"{mean_load:+,.0f} MW",
        "novec_commercial": f"{novec.loc['Commercial', 'twh_2019']:.2f} → {novec.loc['Commercial', 'twh_2025']:.2f} TWh",
        "novec_industrial": f"{novec.loc['Industrial', 'twh_2019']:.2f} TWh",
        "novec_industrial_customers": f"{novec.loc['Industrial', 'customers_2019']:.0f} → {novec.loc['Industrial', 'customers_2025']:.0f}",
        "base_change": f"{split['base_change_mw']:+,.0f} MW",
        "base_share": f"{split['base_share_of_load_change_pct']:.0f}%",
        "peak_ratio": f"{ratio[BASE_YEAR]:.3f} → {ratio[END_YEAR]:.3f}",
        "peak_ratio_ci": minus(f"{boot['ci95_low']:.3f} to {boot['ci95_high']:.3f}"),
    }


def price_claims():
    did = table("congestion_did")
    did = did[(did["outcome"] == "congestion") & did["control_group"].str.startswith("4 peers")].set_index("term")
    trend = did.loc["trend_per_year"]
    plc = table("congestion_placebo_zones").set_index("zone")
    lmp = table("lmp_daily")
    cap = table("capacity_price_dom_vs_rto").set_index("delivery_year")
    rpm = table("rpm_bra_zonal")
    dom = rpm[rpm["zone"] == ZONE].set_index("delivery_year")["rpm_load_adjustment_mw"].dropna()
    rto = rpm[rpm["zone"] == "RTO_TOTAL"].set_index("delivery_year")["rpm_load_adjustment_mw"]
    share = 100 * dom / rto[dom.index]
    ramp = cap.loc["2025-2026":, "dom_forecast_peak_mw"]
    capped = cap.index[cap["price_cap_binding"]]
    return {
        "did_trend": f"{trend['coef']:+.2f} $/MWh per year",
        "did_trend_ci": f"{trend['ci95_low']:.2f} to {trend['ci95_high']:.2f}",
        "did_trend_p": f"p = {trend['p_value']:.4f}",
        "did_periods": " / ".join(f"{did.loc[t, 'coef']:+.2f}" for t in did.index if t.startswith("period_")),
        "did_days": f"{int(trend['n_days']):,} complete days",
        "lmp_window": f"{day(lmp['local_date'].min())} to {day(lmp['local_date'].max())}",
        "placebo_rank": f"#{int(plc.loc[ZONE, 'rank_of_20'])} of {len(plc)}",
        "placebo_trend": f"{plc.loc[ZONE, 'trend_usd_mwh_per_year']:+.2f}",
        "placebo_p": f"p = {1 / len(plc):.2f}",
        "forecast_ramp": f"{ramp.iloc[0]:,.0f} → {ramp.iloc[-1]:,.0f} MW",
        "adjustment_share": f"{share.min():.0f}–{share.max():.0f}%",
        "capacity_split": f"${cap.loc['2025-2026', 'dom_price']:.2f} vs ${cap.loc['2025-2026', 'rto_price']:.2f}",
        "cap_years": f"{capped[0][:4]}/{capped[0][-2:]}–{capped[-1][:4]}/{capped[-1][-2:]}",
    }


def flex_claims():
    base = frontier(0)
    k0, k100 = base.loc[3.8], frontier(100).loc[3.8]
    wall_at = base.index[base["longest_event_h"] >= 18].min()
    power_limited = base.index[np.isclose(base["bess_mw"], base.index * 1000, atol=1)].max()
    slope = (base["bess_mw"].iloc[-1] - base.loc[wall_at, "bess_mw"]) / ((base.index.max() - wall_at) * 1000)
    h = table("dom_hourly")
    load = h.loc[h["year"] == END_YEAR, "demand_mw"]
    c = table("substation_clusters").set_index("name")
    nxt = table("peak_threshold_check_next_year").iloc[0]
    acres = lambda name: f"{c.loc[name, 'vacant_acres']:.0f} ac"  # noqa: E731
    return {
        "limit": f"{load.max():,.0f} MW",
        "hours": f"{len(load):,} measured hours",
        "battery_alone": f"{k0['bess_gwh']:.1f} GWh",
        "battery_alone_mw": f"{k0['bess_mw']:,.0f} MW",
        "battery_with_flex": f"{k100['bess_gwh']:.1f} GWh",
        "battery_with_flex_mw": f"{k100['bess_mw']:,.0f} MW",
        "battery_ratio": f"{k0['bess_gwh'] / k100['bess_gwh']:.1f}×",
        "shed": f"{k100['shed_gwh']:.0f} GWh in {int(k100['shed_hours'])} hours",
        "shed_share": f"{100 * k100['shed_gwh'] * 1000 / (3800 * len(load)):.2f}%",
        "longest_run": f"{int(k0['longest_event_h'])}-hour",
        "hours_over": f"{int(k0['hours_over'])} hours",
        "wall_at": f"+{wall_at:.1f} GW",
        "power_limited": f"+{power_limited:.1f} GW",
        "slope": f"{slope:.0f} MW of battery",
        "clusters": f"{len(c)} substation clusters",
        "dtc": f"DTC ({acres('DTC substation')})",
        "beaumeade": f"Beaumeade ({acres('Beaumeade Substation')})",
        "cumulus": f"Cumulus + Nimbus ({acres('Cumulus Substation + Nimbus Substation')})",
        "farmwell": f"Farmwell ({acres('Farmwell Substation')})",
        "next_year_check": f"{int(nxt['hours_above_threshold'])} hours on {int(nxt['days_above_threshold'])} days",
        "next_year_excess": f"{nxt['max_excess_mw']:,.0f} MW",
    }


CLAIM_GROUPS = {"audit": audit_claims, "meter": meter_claims, "prices": price_claims, "flex": flex_claims}
CLAIMS = [(f"{group}:{name}", text) for group, make in CLAIM_GROUPS.items() for name, text in make().items()]

# the numbers the brief names, pinned so that a silent change in the data is noticed
PINNED = {
    "audit:naics_missed": "17 of 72", "audit:naics_missed_pct": "(24%)", "audit:offset_median": "280 m",
    "audit:offset_over_2km": "24 of 72", "audit:floor_area_ratio": "1.00 → 1.92", "audit:parcels": "126 parcels",
    "meter:night_change": "+3,805 MW", "meter:excess_partial_year": "+4,907 MW",
    "meter:retail_change": "+3,102 average MW", "meter:retail_share": "82–83%", "meter:base_change": "+3,482 MW",
    "meter:peak_ratio": "1.712 → 1.593",
    "prices:did_trend": "+0.91 $/MWh per year", "prices:did_trend_p": "p = 0.0001", "prices:placebo_rank": "#1 of 20",
    "prices:placebo_p": "p = 0.05", "prices:forecast_ramp": "23,021 → 28,023 MW", "prices:adjustment_share": "42–47%",
    "flex:limit": "24,957 MW", "flex:battery_alone": "54.9 GWh", "flex:battery_with_flex": "5.8 GWh",
    "flex:longest_run": "18-hour", "flex:clusters": "34 substation clusters", "flex:dtc": "DTC (144 ac)",
    "flex:beaumeade": "Beaumeade (44 ac)", "flex:cumulus": "Cumulus + Nimbus (1 ac)", "flex:farmwell": "Farmwell (2 ac)",
}
# claims that must also appear, identically, in the portfolio kit
KIT_CLAIMS = ["audit:naics_missed", "audit:offset_median", "audit:offset_over_2km", "audit:floor_area_ratio",
              "meter:night_change", "meter:retail_share", "meter:novec_commercial", "meter:peak_ratio",
              "prices:did_trend", "prices:placebo_rank", "prices:placebo_p", "flex:battery_alone",
              "flex:battery_with_flex", "flex:longest_run"]


@pytest.mark.parametrize("name,text", CLAIMS, ids=[c[0] for c in CLAIMS])
def test_readme_number_matches_data(name, text, readme):
    assert text in readme, f"README.md does not contain {text!r}, which is what data/app gives for {name}"


@pytest.mark.parametrize("name", sorted(PINNED))
def test_headline_number_is_unchanged(name):
    assert dict(CLAIMS)[name] == PINNED[name]


@pytest.mark.parametrize("name", KIT_CLAIMS)
def test_portfolio_kit_number_matches_data(name, kit):
    text = dict(CLAIMS)[name]
    assert text in kit, f"PORTFOLIO_KIT.md does not contain {text!r} ({name})"


# ------------------------------------------------------------------ (a) invariants inside data/app
def test_manifest_matches_files():
    manifest = pd.read_csv(APP / "MANIFEST.csv").set_index("table")
    files = sorted(p.stem for p in APP.glob("*.parquet"))
    assert files == sorted(manifest.index)
    for name in files:
        df = table(name)
        assert len(df) == manifest.loc[name, "rows"], name
        assert df.shape[1] == manifest.loc[name, "columns"], name
        assert len(df) > 0, name
    assert json.loads((APP / "MANIFEST.json").read_text())["total_bytes"] == sum(
        (APP / f"{n}.parquet").stat().st_size for n in files)


def test_every_state_site_has_two_coordinates():
    deq = table("deq_sites")
    assert deq["registration_no"].is_unique
    assert deq[["deq_lat", "deq_lon", "epa_lat", "epa_lon", "epa_deq_offset_m"]].notna().all().all()
    assert deq["deq_lat"].between(38.8, 39.3).all() and deq["deq_lon"].between(-77.9, -77.3).all()


def test_parcel_outlines_cover_every_parcel():
    par, verts = table("dc_parcels"), table("dc_parcel_vertices")
    assert par["pin"].is_unique
    assert set(verts["pin"]) == set(par["pin"])


def test_excess_is_actual_minus_peer_path():
    ex = table("dom_excess_vs_peers")
    assert np.allclose(ex["dom_mw"] - ex["dom_if_tracked_peers_mw"], ex["dom_excess_vs_peers_mw"], atol=1)
    assert ex["dom_mw"].is_monotonic_increasing


def test_retail_attribution_adds_up():
    nonres = table("utility_nonresidential_growth").set_index("entity")["change_avg_mw"]
    rec = table("retail_vs_zone_reconciliation")
    retail = one(rec[rec["measure"].str.contains("retail")], from_year=BASE_YEAR)["change_mw"]
    assert nonres["Dominion (VA)"] + nonres["NOVEC"] == pytest.approx(retail, abs=0.5)
    # the reclassification: NOVEC's industrial class is empty by the end year
    novec = table("utility_sector_growth")
    assert one(novec, entity="NOVEC", sector="Industrial")["twh_2025"] == 0


def test_dom_has_the_largest_night_load_rise_of_20_zones():
    zones = table("zone_night_growth")
    assert len(zones) == 20
    assert zones.sort_values("change_mw", ascending=False).iloc[0]["zone"] == ZONE


def test_lmp_is_energy_plus_congestion_plus_loss_and_window_is_as_stated():
    lmp = table("lmp_daily")
    assert lmp["local_date"].min() == pd.Timestamp("2020-09-05")
    assert lmp["local_date"].max() == pd.Timestamp("2025-06-24")
    energy = lmp.groupby("local_date")["energy"]
    assert (energy.max() - energy.min()).max() < 0.01, "the energy component is the same in every zone"


def test_did_periods_are_not_monotonic():
    """The README says so as a caveat; make sure the caveat is still true."""
    did = table("congestion_did")
    did = did[(did["outcome"] == "congestion") & did["control_group"].str.startswith("4 peers")].set_index("term")
    coefs = did.loc[[t for t in did.index if t.startswith("period_")], "coef"].to_numpy()
    assert (did.loc[[t for t in did.index if t.startswith("period_")], "ci95_low"] > 0).all()
    assert not (np.all(np.diff(coefs) > 0) or np.all(np.diff(coefs) < 0))


def test_capacity_cap_and_absence_years():
    cap = table("capacity_price_dom_vs_rto").set_index("delivery_year")
    assert list(cap.index[cap["price_cap_binding"]]) == ["2026-2027", "2027-2028", "2028-2029"]
    assert list(cap.index[cap["dom_mostly_outside_auction"]]) == ["2022-2023", "2023-2024", "2024-2025"]
    separated = cap.index[(cap["dom_minus_rto"].abs() > 0.01)]
    assert list(separated) == ["2025-2026"]


def test_profile_is_measured_not_filled(profile):
    load, clock, when = profile
    assert len(load) == 8734 and np.isfinite(load).all()
    assert len(load) < 8760, "missing hours stay missing"
    assert when[int(np.argmax(load))] == pd.Timestamp("2025-01-23 07:00")
    assert np.all(np.diff(clock) >= 1)


def test_live_solver_reproduces_the_stored_frontier(solved):
    for k, r in solved.items():
        row = frontier(k).loc[3.8]
        assert r["feasible"]
        assert r["bess_mw"] == pytest.approx(row["bess_mw"], rel=1e-4)
        assert r["shed_gwh"] == pytest.approx(row["shed_gwh"], abs=0.01)


def test_solution_respects_the_limit_and_the_battery(solved, profile):
    load, _, _ = profile
    limit = float(load.max())
    for k, r in solved.items():
        assert r["max_net_mw"] <= limit + 1e-3
        assert r["soc"].min() >= -1e-3 and r["soc"].max() <= fm.BESS_HOURS * r["bess_mw"] + 1e-3
        assert max(r["charge"].max(), r["discharge"].max()) <= r["bess_mw"] + 1e-3
        assert int((r["shed"] > 1e-3).sum()) <= k


def test_the_wall_is_the_january_cold_snap(solved, profile):
    load, clock, when = profile
    limit = float(load.max())
    r = solved[0]
    start, end = fm.sizing_span(r["soc"], r["bess_mw"])
    assert when[start] == pd.Timestamp("2025-01-21 04:00")
    assert when[end] == pd.Timestamp("2025-01-23 11:00")
    assert end - start == 55
    over = load + 3800 > limit
    run = over[np.flatnonzero(when == pd.Timestamp("2025-01-22 17:00"))[0]:][:19]
    assert run[:18].all() and not run[18], "18 consecutive hours from 22 Jan 17:00"
    assert fm.exceedance_summary(load, clock, 3800, limit)["longest_event_h"] == 18


def test_battery_alone_is_sized_by_power_then_by_energy():
    base = frontier(0)
    assert base["bess_mw"].is_monotonic_increasing
    low = base.loc[:2.4]
    assert np.allclose(low["bess_mw"], low.index * 1000, atol=1)
    assert base.loc[3.1, "longest_event_h"] < 18 <= base.loc[3.2, "longest_event_h"]
    assert (base.loc[4.0, "bess_mw"] - base.loc[3.2, "bess_mw"]) / 800 > 10


def test_more_curtailment_never_needs_a_bigger_battery():
    f = table("bess_frontier").pivot(index="growth_gw", columns="top_k_hours", values="bess_mw")
    assert list(f.columns) == [0, 20, 50, 100, 150] and len(f) == 36
    assert (f.diff(axis=1).iloc[:, 1:] <= 1e-6).all().all()


def test_siting_contrast_holds():
    c = table("substation_clusters").set_index("name")
    assert len(c) == 34
    viable, locked = ["DTC substation", "Beaumeade Substation"], ["Cumulus Substation + Nimbus Substation",
                                                                 "Farmwell Substation"]
    assert c.loc[viable, "vacant_acres"].min() > 40 and c.loc[locked, "vacant_acres"].max() < 3
    assert set(c.sort_values("est_mw_central", ascending=False).index[:2]) == set(locked)
    assert (c["est_mw_low"] <= c["est_mw_central"]).all() and (c["est_mw_central"] <= c["est_mw_high"]).all()


# ------------------------------------------------------------------ README and figures
def test_readme_embeds_every_figure_and_links_resolve(readme):
    for name in FIGURES:
        assert f"](figures/{name})" in readme, name
    raw = (ROOT / "README.md").read_text(encoding="utf-8")
    for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", raw):
        if not target.startswith(("http://", "https://")):
            assert (ROOT / target).exists(), f"README links to a missing file: {target}"
    for heading in ("Executive summary", "Methodology", "Limitations", "Repository structure", "Quickstart"):
        assert re.search(rf"^#+ .*{heading}", raw, flags=re.M | re.I), heading


@pytest.mark.parametrize("name", FIGURES)
def test_figure_is_a_crisp_png(name):
    data = (ROOT / "figures" / name).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    assert width >= 2400 and height >= 1500, (width, height)
    assert len(data) < 2 * 1024 * 1024


def test_portfolio_kit_has_the_requested_parts():
    raw = (ROOT / "PORTFOLIO_KIT.md").read_text(encoding="utf-8")
    assert len(re.findall(r"^### Q\d+\.", raw, flags=re.M)) == 8
    post = raw.split("<!-- post:start -->")[1].split("<!-- post:end -->")[0]
    words = len(re.findall(r"[\w$%+.,'’/→×-]*\w[\w$%+.,'’/→×-]*", re.sub(r"[*_#>`]", "", post)))
    assert 330 <= words <= 370, words
    three = raw.split("<!-- resume3:start -->")[1].split("<!-- resume3:end -->")[0]
    five = raw.split("<!-- resume5:start -->")[1].split("<!-- resume5:end -->")[0]
    assert len(re.findall(r"^- ", three, flags=re.M)) == 3
    assert len(re.findall(r"^- ", five, flags=re.M)) == 5


# ------------------------------------------------------------------ (b) file sizes
def tracked_files():
    """Files git would track here, honouring .gitignore, without creating a repository in the project."""
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not installed")
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([git, "init", "-q", tmp], check=True, capture_output=True)
        out = subprocess.run(
            [git, f"--git-dir={Path(tmp) / '.git'}", f"--work-tree={ROOT}", "ls-files", "--others",
             "--exclude-standard", "-z"], check=True, capture_output=True, cwd=ROOT).stdout
    return [ROOT / p for p in out.decode().split("\0") if p]


def test_tracked_files_under_90_mb():
    files = tracked_files()
    assert len(files) > 60, "expected code, docs, figures, CSVs and data/app to be tracked"
    too_big = [(str(p.relative_to(ROOT)), round(p.stat().st_size / 1e6, 1)) for p in files
               if p.stat().st_size >= MAX_FILE_MB * 1e6]
    assert not too_big, f"files of {MAX_FILE_MB} MB or more would be committed: {too_big}"


def test_bulk_data_is_ignored_and_app_data_is_tracked():
    rel = {str(p.relative_to(ROOT)).replace("\\", "/") for p in tracked_files()}
    assert not [p for p in rel if p.startswith(("data/raw/", ".venv/")) or p.endswith(".duckdb")]
    for needed in ("app.py", "flex_model.py", "requirements.txt", "README.md", "data/app/dom_hourly.parquet",
                   "data/app/MANIFEST.csv", "data/c_substation_clusters.csv", *[f"figures/{f}" for f in FIGURES]):
        assert needed in rel, f"{needed} would not be committed"


def test_app_data_is_small_enough_for_streamlit_cloud():
    """Runs without git: the files the app reads, and everything else kept by design."""
    app_files = list(APP.iterdir())
    assert sum(p.stat().st_size for p in app_files) < APP_DATA_BUDGET_MB * 1e6
    kept = app_files + list((ROOT / "data").glob("*.csv")) + list((ROOT / "figures").glob("*.png")) \
        + [p for p in ROOT.iterdir() if p.is_file()]
    assert max(p.stat().st_size for p in kept) < MAX_FILE_MB * 1e6


# ------------------------------------------------------------------ (c) the app
@pytest.fixture()
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError(f"the app tried to open a network connection: {args[1:2] or args}")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def run_app():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=180)
    at.run()
    return at


def healthy(at):
    assert not at.exception, [e.value for e in at.exception]
    assert [t.label for t in at.tabs] == TABS
    return at


@pytest.fixture(scope="module")
def first_run():
    return healthy(run_app())


def test_app_runs_clean_with_four_tabs_and_no_network(no_network):
    at = healthy(run_app())
    assert len(at.error) == 0


def test_app_source_reads_only_local_files():
    src = (ROOT / "app.py").read_text(encoding="utf-8")
    for banned in ("import requests", "import urllib", "import duckdb", "import socket", "import http",
                   "read_csv(\"http", "voltshadow.duckdb"):
        assert banned not in src, banned
    assert "@st.cache_data" in src


def test_map_background_is_carto_not_the_openstreetmap_tile_server(first_run):
    """OpenStreetMap's tile server refuses some embedded previews, so the map must not ask it for tiles."""
    src = (ROOT / "app.py").read_text(encoding="utf-8")
    for banned in ("open-street-map", "tile.openstreetmap.org"):
        assert banned not in src, banned
    styles = [json.loads(c.proto.spec)["layout"].get("map", {}).get("style") for c in first_run.get("plotly_chart")]
    assert [s for s in styles if s] == ["carto-positron"], styles
    captions = flat(" ".join(str(c.value) for c in first_run.caption))
    assert "© OpenStreetMap contributors, © CARTO" in captions, "the map needs its attribution line"


def test_streamlit_config_allows_embedded_previews():
    import tomllib
    config = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert config["server"] == {"headless": True, "enableCORS": False, "enableXsrfProtection": False}
    assert config["browser"] == {"gatherUsageStats": False}


def test_requirements_minimums_are_the_tested_ones(readme):
    """The oldest versions that were installed together and passed this suite; see requirements.txt."""
    lines = [line.strip() for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()]
    pins = dict(line.split(">=") for line in lines if line and not line.startswith("#"))
    assert pins == {"streamlit": "1.52", "pandas": "2.2", "numpy": "1.26", "pyarrow": "15", "plotly": "5.24",
                    "scipy": "1.11.1"}
    assert "Streamlit 1.52.0, pandas 2.2.0, NumPy 1.26.0, pyarrow 15.0.0, Plotly 5.24.0 and SciPy 1.11.1" in readme


def test_each_tab_shows_charts_and_headline_metrics(first_run):
    at = first_run
    for tab in at.tabs:
        assert len(tab.metric) >= 4, tab.label
        assert len(tab.get("plotly_chart")) >= 3, tab.label
    shown = " | ".join(f"{m.label}: {m.value} {m.delta or ''}" for m in at.metric)
    claims = dict(CLAIMS)
    for expected in (claims["audit:naics_missed"], claims["audit:offset_median"], claims["audit:offset_over_2km"],
                     claims["meter:night_change"], claims["meter:excess_partial_year"], claims["meter:base_change"],
                     claims["meter:peak_ratio"], claims["prices:placebo_rank"], claims["prices:forecast_ramp"].removesuffix(" MW"),
                     claims["prices:adjustment_share"], claims["flex:battery_with_flex"]):
        assert expected in shown, f"{expected!r} is not on any metric card"


def test_app_states_its_caveats(first_run):
    text = flat(" ".join(str(el.value) for kind in ("markdown", "warning", "info", "caption") for el in first_run.get(kind)))
    for phrase in ("13640", "no pre-2020", "not monotonic", "price cap"):
        assert phrase.lower() in text.lower(), phrase


INTERACTIONS = [
    ("radio", "audit_view", "NAICS 518210 Filter Only"),
    ("radio", "audit_view", "State + County Ground Truth"),
    ("selectbox", "audit_kv", None),
    ("checkbox", "audit_vectors", False),
    ("checkbox", "audit_buildings", True),
    ("radio", "zone_mode", None),
    ("selectbox", "retail_entity", None),
    ("radio", "thermal_zone", None),
    ("radio", "did_control", None),
    ("radio", "sim_week", None),
    ("slider", "site_weight", 0),
    ("slider", "site_weight", 100),
    ("number_input", "site_viable", 40),
]


@pytest.mark.parametrize("kind,key,value", INTERACTIONS, ids=[f"{k}={v}" for _, k, v in INTERACTIONS])
def test_every_control_reruns_without_exception(kind, key, value):
    at = healthy(run_app())
    widget = getattr(at, kind)(key=key)
    if value is None:                       # pick the last option, which is never the default
        value = widget.options[-1]
        assert value != widget.value
    if kind == "checkbox":
        (widget.check() if value else widget.uncheck()).run()
    else:
        widget.set_value(value).run()
    healthy(at)


@pytest.mark.parametrize("growth_gw,k", [(0.5, 0), (2.0, 20), (3.8, 0), (3.8, 100), (4.0, 150)])
def test_simulator_solves_live_and_matches_the_stored_frontier(growth_gw, k):
    at = healthy(run_app())
    at.slider(key="sim_growth").set_value(growth_gw)
    at.slider(key="sim_k").set_value(k).run()
    healthy(at)
    row = frontier(k).loc[growth_gw]
    shown = " | ".join(f"{m.value} {m.delta or ''}" for m in at.tabs[3].metric)
    assert f"{row['bess_gwh']:.1f} GWh" in shown, shown
    assert f"{row['bess_mw']:,.0f} MW" in shown, shown


def test_simulator_range_is_the_one_in_the_brief(first_run):
    growth, k = first_run.slider(key="sim_growth"), first_run.slider(key="sim_k")
    assert (growth.min, growth.max) == (0.5, 4.0)
    assert (k.min, k.max) == (0, 150)


def test_cached_reads_are_fast():
    """Every table the app can show, read cold from disk. The app caches them after the first read."""
    worst = 0.0
    for path in sorted(APP.glob("*.parquet")):
        start = time.perf_counter()
        pd.read_parquet(path)
        worst = max(worst, time.perf_counter() - start)
    assert worst < 0.2, f"slowest table took {worst * 1000:.0f} ms"
