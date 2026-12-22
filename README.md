# VoltShadow

**What public data can and cannot show about data center load in Northern Virginia's "Data Center Alley" (Loudoun County, PJM Dominion zone).**

[![Live app](https://img.shields.io/badge/Live%20app-voltshadow--grid.streamlit.app-b5341f)](https://voltshadow-grid.streamlit.app/) · **[Open the interactive dashboard](https://voltshadow-grid.streamlit.app/)**

Every number here comes from a public source that was downloaded and checked: EPA, Virginia DEQ, Loudoun County GIS, OpenStreetMap, EIA and PJM. Nothing is mocked, sampled or filled in. Each result is labelled as **measured**, a **statistical test** on measured data, or **modeled**, and each has its limits written next to it.

## The question

Is the electricity demand of Northern Virginia's data center buildout visible in public grid and permitting data, what do those records get wrong, and how much storage or load flexibility would it take to keep the peak from growing?

## Headline findings

1. **The meter shows the load.** Dominion-zone weather-neutral overnight baseload (02:00–05:00, mild nights) rose **+3,805 MW (+48%)** from 7,884 MW in 2019 to 11,689 MW in 2025. The four peer zones moved **+0.1%** over the same period, and Dominion's night load stands **+3,795 MW** above the path the peers traced. Commercial plus industrial retail sales at Dominion Virginia and NOVEC account for 82–83% of the zone's growth.
2. **The public facility records are blind spots.** Filtering EPA Clean Air Act permits by the data center industry code **NAICS 518210 misses 24% (17 of 72)** of the sites Virginia DEQ confirms as permitted data centers, and **33% of coordinates (24 of 72)** sit more than 2 km from the state's coordinates for the same site (median difference 280 m).
3. **A little flexibility replaces most of the storage.** Adding 3.8 GW of flat load to the measured 2025 load curve and holding the 2025 peak of 24,957 MW needs 54.9 GWh of 4-hour batteries on its own. Letting the new load curtail in up to 100 of the highest-load hours cuts that to 5.8 GWh — an **89% battery reduction (54.9 → 5.8 GWh)** for 0.44% of the new load's annual energy (145.9 GWh shed ÷ 33.19 TWh = 3.8 GW × 8,734 measured hours; the 100 hours is a ceiling, and the solver sheds in 88 hours).

![Dominion's weather-neutral night baseload rose +3,805 MW (+48%) from 2019 to 2025 while four peer zones stayed flat at +0.1%](figures/fig2_meter_proof.png)

Figures rendered from the app's own code/data via AppTest + Kaleido — not browser captures of the hosted URL. More views in `screenshots/`:

![VoltShadow Tab 2: +3,805 MW (+48%) DOM night baseload and the peer comparison](screenshots/app_tab2_meter.png)

The short version of the rest of the project:

1. **The federal industry code misses a quarter of the data centers.** Filtering EPA permits by NAICS 518210 finds 55 of the 72 sites that Virginia lists as permitted data centers.
2. **The meter shows the load.** Dominion's weather-neutral night baseload rose +3,805 MW from 2019 to 2025. No other PJM zone is close, and two utilities' commercial and industrial sales account for 82–83% of it.
3. **Prices moved in the same direction, with weaker evidence.** Dominion's congestion premium over its neighbours widened by +0.91 $/MWh per year, but there is no baseline from before the load ramp.
4. **Batteries alone hit a wall.** Holding the 2025 peak with 3.8 GW more flat load takes 54.9 GWh of 4-hour batteries, or 5.8 GWh if the new load can switch off for up to 100 hours a year.

No public dataset labels data center load. The attribution of the load growth is by elimination, and it covers the Dominion zone, which is much larger than Loudoun County. See [Limitations](#limitations).

---

## Executive summary

Every figure in this table is checked against `data/app/` by the test suite (`pytest`). If the data changes and this text does not, the tests fail.

| # | Finding | Number | Kind |
|---|---|---|---|
| 1 | State-confirmed data centers that an EPA NAICS 518210 filter misses | **17 of 72** (24%) | measured |
| 2 | Distance between EPA's and the state's coordinates for the same site | median **280 m**; **24 of 72** over 2 km | measured |
| 3 | Dominion zone night baseload in mild weather, 2019 → 2025 | 7,884 → 11,689 MW, **+3,805 MW** (+48%) | measured |
| 4 | The same rise, beyond what four neighbouring zones did | **+3,795 MW** in 2025; +4,907 MW in 2026 (partial year) | measured, relative to peers |
| 5 | Commercial + industrial retail sales, Dominion Virginia + NOVEC | **+3,102 average MW**, 82–83% of the zone's growth | measured |
| 6 | Weather-insensitive base in an hourly temperature model | **+3,482 MW**, 94% of the mean-load change | modeled split of measured load |
| 7 | Peakiness: 99.9th-percentile hour ÷ median hour | **1.712 → 1.593** | measured, bootstrap interval |
| 8 | Dominion day-ahead congestion vs four peers, since 2020–21 | **+0.91 $/MWh per year** (95% CI 0.45 to 1.38, p = 0.0001) | regression on measured prices |
| 9 | The same trend ranked against all PJM zones | Dominion is **#1 of 20**, permutation p = 0.05 | placebo test |
| 10 | PJM's forecast Dominion peak used in capacity auctions | **23,021 → 28,023 MW**, 2025/26 to 2028/29 | PJM forecast, as published |
| 11 | 4-hour battery needed to hold the 2025 peak with +3.8 GW of flat load | **54.9 GWh** (13,721 MW) | modeled |
| 12 | The same, if the new load sheds in up to 100 hours a year | **5.8 GWh** (1,452 MW) | modeled |

One starting hypothesis was dropped. The project began from the idea that data centers hide behind shell companies filed under real-estate code NAICS 531120. The data does not support it: only 2 of 310 permits use a real-estate code. The sites that the 518210 filter misses are filed under IT-services and telecom codes instead.

---

## 1 · Regulatory and geospatial audit

![A NAICS 518210 filter misses 17 of 72 state-confirmed Loudoun data centers, and EPA coordinates sit a median 280 m from the state's](figures/fig1_regulatory_audit.png)

- EPA ECHO lists 310 Clean Air Act permits in Loudoun County. Virginia DEQ publishes its own list of 72 permitted data centers there. All 72 were matched to an EPA permit by name and street address.
- **17 of 72** (24%) do not carry NAICS 518210. Their codes are 541513 (11), 517110/517111 (3), 541511 (1), 517112 (1) and 611310 (1).
- The two agencies' coordinates for the same site differ by a median of **280 m** and by up to 5,829 m. **24 of 72** differ by more than 2 km.
- 23 of the 24 large offsets share an EPA coordinate with at least one other site (four coordinates in total). That is what a place-level geocode would produce. The cause was not verified.
- The state's point falls on a county data center parcel for 61 of 72 sites. EPA's point does for 35 of 72.
- Loudoun County tags 126 parcels (3,821 acres) as data center land. Their median distance to a substation of 115 kV or more is 402 m vs 1,518 m for the county's industrial and office parcels (Mann-Whitney, one-sided, p = 7.6e-36).
- Newer buildings are taller. Median floor area ÷ footprint is 1.00 → 1.92 for buildings from before 2020 and from 2020 on.

**Modeled, not measured:** multiplying the county's building footprints by a published power density (1.11–2.14 kW per m², the interquartile range in Guidi et al. 2026) gives 2,838–5,472 MW of nameplate capacity. It is an envelope for scale. No official source publishes capacity per site.

**Limits:** the test covers data centers only, because the state's other air-permit layers could not be reached. The offset compares two official sources; it does not say which one is right, although the parcel check favours the state's points.

## 2 · Meter proof and attribution

![Dominion's weather-neutral night baseload rose +3,805 MW (+48%) from 2019 to 2025; the largest rise of the 20 PJM zones](figures/fig2_meter_proof.png)

- **Night baseload.** Mean Dominion zone load between 02:00 and 05:00 on mild nights (12–18 °C) was 7,884 → 11,689 MW from 2019 to 2025: +3,805 MW, or +48%. The partial year 2026 stands at 12,905 MW.
- **Against peers.** If Dominion had followed the pooled path of BGE, PEPCO, PPL and Atlantic City Electric, it would have stayed near 7,900 MW. The excess is +3,795 MW in 2025 and +4,907 MW in partial 2026.
- **Against every zone.** On a simpler measure (nights in April, May and October, no temperature filter), Dominion rose +3,627 MW. The next zone is AEP at +1,423 MW. Fourteen of the other zones moved by less than 100 MW.
- **At the retail meter.** EIA-861 commercial plus industrial sales rose +3,102 average MW at two utilities: Dominion Virginia (+2,104) and NOVEC (+998). That is 82–83% of the zone's growth, depending on whether the comparison is night baseload (+3,805 MW) or all-hours mean load (+3,717 MW). The same sales fell slightly at PPL, BGE and PEPCO.
- **The NOVEC reclassification.** NOVEC's commercial sales went 1.16 → 12.33 TWh while its industrial class went from 2.43 TWh to zero (customers 153 → 0). Reading the commercial line alone overstates NOVEC's growth, so this project adds the two classes before comparing.
- **Weather.** An hourly temperature model puts +3,482 MW of the change in the weather-insensitive base (94%). The load also got flatter: the 99.9th-percentile hour ÷ the median hour fell 1.712 → 1.593 (95% bootstrap interval of the change: −0.201 to −0.008).

**Limits:** load data has no customer class. The growth is commercial, per-customer, round-the-clock, weather-insensitive and absent in peer utilities and zones. That fits data centers and it is consistent with the Loudoun buildout, but it is attribution by elimination. The Dominion zone covers most of Virginia and part of North Carolina, so none of this is a Loudoun-only figure. The 2026 values are for a partial year.

## 3 · Congestion and capacity pressures

![Dominion's day-ahead congestion premium over four peers widened by +0.91 $/MWh per year](figures/fig3_congestion_capacity.png)

- **Difference-in-differences.** The outcome is Dominion's daily day-ahead congestion price minus the mean of four peer zones, on 1,681 complete days from 5 Sep 2020 to 24 Jun 2025. Against the Sep 2020–Dec 2021 baseline the gap is +6.06 / +2.85 / +1.73 / +5.83 $/MWh in 2022, 2023, 2024 and the first half of 2025. The linear trend is +0.91 $/MWh per year (95% CI 0.45 to 1.38, p = 0.0001).
- **Placebo test.** Repeating the trend for each zone against the other 19, Dominion ranks #1 of 20 (+0.99 $/MWh per year). The permutation p-value is p = 0.05, which is the smallest value that 20 zones allow.
- **Capacity auctions.** PJM's forecast Dominion peak rises 23,021 → 28,023 MW from the 2025/26 to the 2028/29 auction. Dominion accounts for 42–47% of PJM's large-load adjustments in the three auctions that publish them. Dominion's capacity price separated from the rest of PJM once, in 2025/26 ($444.26 vs $269.92 per MW-day).

**Limits. These matter more here than anywhere else in the project.**

1. **No pre-2020 baseline.** The price archive starts on 5 Sep 2020, after the load ramp began. The baseline is already inside the ramp.
2. **The effect is not monotonic.** 2022 coincides with a gas price spike and the first half of 2025 is winter-heavy. PEPCO and BGE rose too (ranks 2 and 3), which points to a regional transfer corridor rather than Dominion alone.
3. **Capacity prices are censored.** The price cap binds in every zone for 2026/27–2028/29, and Dominion was mostly outside the auction for 2022/23–2024/25.

This tab shows a divergence alongside the load ramp. It does not prove the ramp caused it.

## 4 · Peak flexibility and substation siting

![Holding the 2025 peak with 3.8 GW more flat load takes 54.9 GWh of 4-hour batteries, or 5.8 GWh with 100 hours of curtailment](figures/fig4_flexibility_wall.png)

Everything in this section is **modeled** on a measured load curve. A flat block of new load is added to all 8,734 measured hours of 2025, and the total must stay at or below the 2025 peak of 24,957 MW.

- **Battery alone.** At +3.8 GW the smallest 4-hour battery is 13,721 MW / 54.9 GWh.
- **Battery plus flexibility.** If the new load can shed in up to 100 of the highest-load hours, the battery falls to 1,452 MW / 5.8 GWh (9.4× less energy). The model sheds 146 GWh in 88 hours (145.9 GWh exactly): 145.9 GWh ÷ 33.19 TWh (3.8 GW × 8,734 measured hours) = 0.44% of the new block's annual energy. The 100-hour cap is an upper limit on dispatchable shed hours, not 100 hours at full 3.8 GW output (which would be 1.14%).
- **Why: the 18-hour wall.** With no action, +3.8 GW puts the zone above the limit for 289 hours. The longest unbroken run is 18 hours, from 17:00 on 22 January to 11:00 on 23 January 2025. It ends a three-day cold snap: for 55 hours from 04:00 on 21 January the gaps between peaks are too short to recharge, so the battery starts that stretch full and ends it empty.
- **Where the wall starts.** Up to +2.4 GW the battery is sized by power: one MW of battery per MW of new load. The longest run reaches 18 hours at +3.2 GW. From there to +4.0 GW, each extra MW of load needs about 14 MW of battery.
- **Siting screen.** 34 substation clusters serve the county's data center parcels. The two with the most estimated load have almost no vacant land nearby: Cumulus + Nimbus (1 ac) and Farmwell (2 ac). Two others combine high estimated load with room to build: DTC (144 ac) and Beaumeade (44 ac).

**Limits:** one weather year, perfect foresight, a 4-hour battery at 85% round-trip efficiency, and the whole zone treated as one point with no network. The limit is the 2025 peak, and real load has already passed it: in 2026 to 9 December, load was above 24,957 MW in 8 hours on 3 days, by up to 456 MW. The siting screen assigns parcels to the nearest substation by straight-line distance and estimates MW from building footprints. It is a ranking for where to look first, not a study of substation capacity.

---

## The app

`app.py` is a four-tab Streamlit dashboard with the same structure as the sections above. Tab 4 is a live simulator: move the sliders for added load (0.5–4.0 GW) and curtailment hours (0–150) and it re-solves the battery size on the measured 2025 curve.

- It reads only `data/app/*.parquet`, through `@st.cache_data`. The CSVs in `data/` hold the same results for people who want to read them without Python. The Python process makes no network calls; the test suite blocks sockets and runs it. One thing is fetched at view time: the street background of the tab 1 map, which the viewer's browser loads from CARTO (Positron style; map data © OpenStreetMap contributors, © CARTO). No data comes from it. OpenStreetMap's own tile server is not used, because it refuses requests from some embedded previews.
- Speed, as measured on the build machine with Streamlit's test harness, which reruns the whole page: once the page has loaded, changing a control took 0.15–0.23 s when the result was already cached. The battery solver is the exception. A slider setting that has not been solved before took 0.4–0.7 s, and about 0.2 s on later visits. The first page load took about 4 s.

## How it works

```
PJM / EIA / EPA / DEQ / Loudoun GIS / OSM / Open-Meteo  (public downloads, cached under data/raw/)
        │        mission1_unmask.py, mission2a/2b, mission3_attribution/prices/thermal/optimizer.py
        ▼
DuckDB  (data/voltshadow.duckdb, rebuilt by the mission scripts; git-ignored)
        │        cross-reference: EPA permits ↔ Virginia DEQ list ↔ county parcels & footprints;
        │        PJM zone load ↔ peer zones & weather; EIA retail sales ↔ utilities; LMP ↔ gas & degree hours
        ▼
Scenario + statistical models  (flex_model.py: linear programme on 8,734 measured 2025 hours;
        │                       difference-in-differences, placebo tests, thermal & curtailment models)
        ▼
prepare_app_data.py → 50 compact Parquet tables in data/app/ (1.1 MB)
        │        generate_figures.py → figures/fig1 … fig4
        ▼
Streamlit dashboard  (app.py, four tabs + live battery/curtailment simulator)
```

The app reads only `data/app/*.parquet`, makes no network calls, and needs neither DuckDB nor an API key. The raw download cache and the working DuckDB file are git-ignored; the committed tables are enough to run the dashboard and the full test suite.

**Filter definitions used in the figure titles:**

- **Mild months** (all-20-zone chart): April, May and October, averaging hours ending 03:00, 04:00 and 05:00 Eastern (02:00–05:00 local) with **no temperature filter**.
- **Temperature-filtered nights** (Dominion vs four peers): the same 02:00–05:00 Eastern window, kept only when the zone-average temperature is 12–18 °C and every weather station is 9–21 °C (173–297 qualifying hours per zone-year).

## Methodology

| Step | What was done | Script |
|---|---|---|
| Facility audit | EPA ECHO permits for Loudoun (FIPS 51107) matched to Virginia DEQ's data center layer by name and address; offsets computed between the two coordinate sets; both tested against county data center parcels | `mission2a_facility_audit.py` |
| Night baseload | EIA-930 hourly demand for 20 PJM zones, 2019–2026. Hours 02:00–05:00 Eastern with zone temperature 12–18 °C and every weather station 9–21 °C (Open-Meteo). Peer path: pooled index of BC, PEP, PL, AE | `mission2b_grid_load.py` |
| Retail attribution | EIA-861 annual sales and customers by utility and class; commercial and industrial added before comparison; converted to average MW | `mission3_attribution.py` |
| Thermal split | One regression per zone and year on every measured hour: hour-of-day × weekend dummies and a drift (the base), cooling and heating slopes with extreme-temperature terms. Peak ratios with a 7-day block bootstrap, 2,000 resamples | `mission3_thermal.py` |
| Price tests | Day-ahead zonal LMP from EIA's wholesale archive. Controls: Henry Hub gas price, cooling and heating degree hours, month dummies. Newey-West errors, 14 lags. Placebo: every zone against the other 19 | `mission3_prices.py` |
| Capacity | PJM Base Residual Auction results workbooks, read as published | `mission3_prices.py` |
| Flexibility | Linear programme (HiGHS via SciPy) for the smallest battery that keeps load + block ≤ limit, with optional shedding in the K highest-load hours | `flex_model.py`, `mission3_optimizer.py` |
| Siting | OSM substations ≥115 kV merged into sites; county parcels attached to the nearest site; MW from footprints × 1.56 kW/m² (range 1.11–2.14); vacant industrial land within 1.5 km | `mission3_optimizer.py` |

The full method, every table, and the list of sources that failed or were unusable are in [docs/FINDINGS.md](docs/FINDINGS.md).

## Limitations

Four assumptions bound the headline results: there is **no explicit weather/load forecast model** (the thermal split is a regression on measured hours, and the battery scenario holds the single measured 2025 peak); **EPA coordinate error** makes EPA points unusable for parcel joins without the state cross-check; **NAICS coverage** is incomplete (24% of confirmed sites lack 518210, and EIA has no data center customer class at all); and the **load-flexibility assumption** treats up to 100 hours of curtailment as available at perfect foresight with no network constraints.

- **No dataset measures data center load.** EIA has no data center customer class and grid load has no customer class at all. Attribution is by elimination.
- **Zone, not county.** Grid and price results are for the PJM Dominion zone. Only the audit and the siting screen are specific to Loudoun.
- **Utility classes move.** NOVEC (EIA utility ID 13640) moved its industrial customers into the commercial class between 2022 and 2024. Any single-class series for NOVEC is misleading.
- **Prices.** No baseline before September 2020, gaps in 2023–2025, nothing after 24 June 2025. The yearly effect is not monotonic. Capacity prices are capped or missing in six of ten auctions.
- **Small-sample tests.** With 20 zones the placebo p-value cannot go below 0.05.
- **Partial year.** 2026 load runs to 10 December and weather to 4 December. Every 2026 figure is marked as partial.
- **Coordinates.** The EPA-vs-state offset is a disagreement between two official sources. The reason for the shared EPA coordinates was not verified.
- **Models.** The MW envelope, the thermal split, the battery sizes and the siting ranks are model outputs. The battery model uses one weather year with perfect foresight and no network.
- **Unverified context.** OpenStreetMap `it_power` tags and press reports of Dominion's data center peak appear in `docs/FINDINGS.md` as context only. They are not used in any result above.
- **Dead ends.** PJM Data Miner needs an API key (HTTP 401 without one), so real-time and metered PJM data were not used. EPA's pollutant report returned HTTP 500. Virginia DEQ's statewide permit layers returned 404. Details are in [docs/FINDINGS.md](docs/FINDINGS.md#dead-ends-and-api-walls).

## Repository structure

```
voltshadow/
├── app.py                      Streamlit dashboard (4 tabs); reads data/app only
├── flex_model.py               Battery and curtailment model shared by the app, the export and the tests
├── prepare_app_data.py         Exports data/voltshadow.duckdb → data/app/*.parquet (no downloads)
├── generate_figures.py         Writes the four PNGs in figures/ from data/app
├── tests/test_voltshadow.py    README numbers vs data, file sizes, app run
├── figures/                    fig1 … fig4, embedded above
├── data/
│   ├── app/                    50 Parquet tables + MANIFEST (1.1 MB in total): all the app needs
│   ├── *.csv                   46 result tables from the pipeline, for reading without Python
│   ├── raw/                    download cache, 556 MB        (git-ignored)
│   └── voltshadow.duckdb       working database, 64.5 MB     (git-ignored)
├── mission1_unmask.py          Day-1 reconnaissance (superseded by 2A for classification)
├── mission2a_facility_audit.py NAICS audit, coordinate audit, siting test, MW envelope
├── mission2b_grid_load.py      Load and weather ingest, night baseload, Dominion vs peers
├── mission3_attribution.py     EIA-861 decomposition, state trend test, floor area, buildout
├── mission3_prices.py          LMP difference-in-differences, capacity auction tables
├── mission3_thermal.py         Hourly thermal model, peak percentiles, bootstrap
├── mission3_optimizer.py       Curtailment and battery sizing, substation cluster ranking
├── sources.py, util.py         Cached fetchers and the database writer
├── docs/FINDINGS.md            Full technical report: every table, method and dead end
├── logs/                       Output of the last pipeline and export runs
├── PORTFOLIO_KIT.md            Resume bullets, interview Q&A, launch post
├── requirements.txt            App runtime (what Streamlit Community Cloud installs)
├── requirements-dev.txt        Pipeline, figures and tests
└── .streamlit/config.toml      Theme, and server settings for embedded previews (CORS and XSRF checks off)
```

## Quickstart

Run the app. This needs only the files in the repository:

```bash
git clone https://github.com/piyyushkumar27/voltshadow.git && cd voltshadow
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

Rebuild the figures and run the tests:

```bash
pip install -r requirements-dev.txt
python generate_figures.py        # writes figures/fig1 … fig4 from data/app
pytest -q                         # README numbers, file sizes, app run
```

Rebuild the data from the public sources. This downloads about 560 MB and takes the longest:

```bash
python mission1_unmask.py
python mission2a_facility_audit.py
python mission2b_grid_load.py     # add --refresh to re-download
python mission3_attribution.py
python mission3_prices.py
python mission3_thermal.py
python mission3_optimizer.py
python prepare_app_data.py        # data/voltshadow.duckdb → data/app/*.parquet
```

Or open the hosted version directly: https://voltshadow-grid.streamlit.app/

**Deploying to Streamlit Community Cloud:** push the repository to GitHub, create an app that points at `app.py`, and choose Python 3.11. The app needs no secrets and no database. `.streamlit/config.toml` turns Streamlit's CORS and XSRF checks off so that the app loads inside embedded preview panes. That is acceptable only because the app is read-only, with no uploads, logins or secrets. `.gitignore` keeps the download cache and the working database out of the repository, and a test fails if any tracked file reaches 90 MB.

Tested on Python 3.11 with two sets of packages. The newest: Streamlit 1.68, pandas 3.1, NumPy 2.4, pyarrow 26, Plotly 7.2 and SciPy 1.17. The oldest that `requirements.txt` allows: Streamlit 1.52.0, pandas 2.2.0, NumPy 1.26.0, pyarrow 15.0.0, Plotly 5.24.0 and SciPy 1.11.1. The test suite passes on both. Streamlit below 1.52 does not work: the metric cards use an option added in that release.

## Data sources

| Source | Used for |
|---|---|
| EPA ECHO facility search | Clean Air Act permits, NAICS codes, EPA coordinates |
| Virginia DEQ, "Loudoun Co. Data Centers with Permits: 4.14.26" | State list of permitted data centers and their coordinates |
| Loudoun County GIS (LOGIS) | Parcels, land-use tags, building footprints, data center floor area and year built |
| OpenStreetMap (© OpenStreetMap contributors, ODbL) | Substations and voltages |
| CARTO Positron basemap (© OpenStreetMap contributors, © CARTO) | Street background of the tab 1 map only; loaded by the viewer's browser, not stored, not used in any result |
| EIA-930 | Hourly demand by PJM zone |
| EIA-861 and EIA-861M | Retail sales and customers by utility, state and class |
| EIA wholesale electricity market archive | PJM day-ahead zonal prices |
| PJM Base Residual Auction workbooks | Capacity prices, forecast peaks, large-load adjustments |
| Open-Meteo historical weather | Hourly temperatures |
| [Guidi et al. 2026, "Assessing the Carbon Emissions and Energy Consumption of U.S. Hyperscale Data Centers" (Nature Sustainability / arXiv:2606.05420)](https://doi.org/10.48550/arXiv.2606.05420) | Median 1.56 kW/m², IQR 1.11–2.14, nameplate per building floor area, for the modeled capacity envelope and siting screen |
| Norris et al. 2025 (Duke Nicholas Institute) | Curtailment-rate method |
