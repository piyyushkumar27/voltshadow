# VoltShadow — full findings (Missions 2 and 3)

> This is the detailed technical report. The summary, figures and quickstart are in the [README](../README.md).
> File names below are relative to the repository root.

**Invisible Gigawatts: auditing regulatory data blind spots in Data Center Alley and
measuring PJM Dominion-zone load, congestion and capacity impacts.**

Every number below was produced by the scripts in this repository from live public sources
on 2026-12-12. Nothing is mocked or sampled. Results are labelled **measured** (read
directly from a public file) or **modeled** (computed from measurements with stated
assumptions). Anything that could not be obtained is listed under
[Dead ends and API walls](#dead-ends-and-api-walls).

Contents: [Mission 3](#mission-3) · [Mission 2](#mission-2) ·
[Dead ends](#dead-ends-and-api-walls) · [Reproduce](#reproduce)

# Mission 3

## QA audit: the "10 Dec 2026" load date

**Verdict: no date-parsing bug. No row in any year was changed.**

- The sandbox clock and the HTTP `Date` headers returned by eia.gov and
  open-meteo.com all read 12 December 2026. The premise that today is 10 April 2026
  does not match any clock this project can reach.
- In every raw EIA-930 file the first date field never exceeds 12 and the second
  reaches 31, so the files are `MM/DD/YYYY` and are parsed that way.
- Each file's parsed date range equals the half-year in its file name. The 2026
  July–December file runs 07/01/2026 to 12/10/2026.
- The 2026 rows are not a copy of 2025 and not a forecast: July–August 2026 load
  correlates 0.92–0.94 with independently downloaded temperature data.
- `mission2b_grid_load.py` now asserts that every file's dates fall inside the period
  named by the file. Re-running it reproduced the 2019–2026 table exactly.

If your own clock reads April 2026, the published EIA files I downloaded disagree with
it, and that is worth checking on your side before relying on the 2026 rows.

## Corrections to earlier inputs and statements

| Item | Correction |
|---|---|
| NOVEC utility ID `13781` (from the brief) | Wrong. In EIA-861, 13781 is Northern States Power Co – Minnesota. NOVEC is **13640**. |
| Mission 2: "permitted / reported capacity: none available" | Still true for official sources. OpenStreetMap carries crowd-sourced `it_power` tags on 83 Loudoun polygons (3,552 MW IT). They are unverified. |
| Mission 2: "county square-footage field is empty" | True for the LOGIS structures layer. The county's separate data center dashboard layer does publish gross floor area, status and year built. |
| Mission 2: footprint envelope and storeys | Multi-storey buildings are confirmed (below). The density benchmark is per m² of footprint, so the envelope is not automatically a lower bound. |

## Mission 3 headline numbers

| Question | Result | Kind |
|---|---|---|
| Where did Virginia's retail growth go? (2019 → 2025) | Dominion (VA) commercial sales 45.1 → 64.6 TWh (+43%). Residential +0.6%. Industrial −1.1 TWh. | measured |
| Is it more customers or more use per customer? | Dominion commercial customers +4.3%; MWh per commercial customer +37%. 17.2 of the +19.5 TWh comes from use per customer. | measured / decomposition |
| Virginia vs neighbouring states, monthly | Commercial sales grew 8.4 %/yr faster than MD+PA+DC+NJ (95% CI 7.8–9.1, p < 0.001). Residential: no difference (p = 0.11). | measured / regression |
| How much of the DOM zone load growth do two utilities' non-residential sales explain? | Dominion (VA) + NOVEC: +3,102 average MW at the meter vs +3,717 MW zone mean load (83%). | measured |
| Are Loudoun data centers multi-storey? | Yes. Floor area is 1.32× footprint overall; median ratio 1.00 for buildings before 2020 and 1.92 from 2020. | measured |
| Did DOM day-ahead congestion diverge from peers? | Yes, by +1.7 to +6.1 $/MWh vs 2020–21 (every period p < 0.02), trend +0.91 $/MWh per year (CI 0.45–1.38). Not monotonic; PEPCO and BGE rose too. | measured / regression |
| Did DOM capacity prices diverge? | Once: 2025/26, $444.26 vs $269.92 per MW-day. The next three auctions cleared at the price cap in every zone. | measured |
| How did DOM peaks move? (2019 → 2025) | Median +3,594 MW; 99th percentile +4,435 MW; 99.9th +4,389 MW. P99.9-to-median ratio fell 1.71 → 1.59. | measured, bootstrap CIs below |
| What is needed to add flat load without a new zone peak? | +1 GW: shed it in 5 hours a year, or a 1,000 MW / 4 GWh battery. +3.8 GW: 289 hours of curtailment (0.84% of its energy), or a 13.7 GW battery. | modeled |
| Where would local relief go first? | DTC, Beaumeade, Ocean Court + Pacific, Davis Drive, Beco substations lead a screening rank of 34 clusters. | modeled screening |

## Workstream 1 — attribution (`mission3_attribution.py`)

Sources: EIA-861 annual files 2018–2025 (sales to ultimate customers) and EIA-861M
monthly files to September 2026. "Delivered" sales = bundled + delivery-only, which
is what flows over the utility's wires.

### Sales, customers and use per customer, 2019 → 2025 (measured)

| Utility (EIA ID) | Commercial TWh | Commercial customers | MWh per commercial customer | Residential TWh | Commercial + industrial TWh |
|---|---|---|---|---|---|
| Dominion VA (19876) | 45.13 → 64.62 (+43%) | +4.3% | 173 → 238 (+37%) | +0.6% | +18.43 (+35.7%, +2,104 avg MW) |
| NOVEC (13640) | 1.16 → 12.33 (see note) | +13.3% | see note | +2.5% | +8.74 (+243%, +998 avg MW) |
| BGE (1167) | 15.40 → 14.50 (−5.8%) | +1.6% | 128 → 118 (−7.3%) | +1.4% | −0.84 (−5.0%) |
| PEPCO (15270, DC + MD) | 15.69 → 14.66 (−6.6%) | +1.1% | 205 → 190 (−7.5%) | −1.8% | −1.02 (−6.3%) |
| PPL (14715) | 14.39 → 14.10 (−2.0%) | +4.7% | 79 → 74 (−6.4%) | +2.6% | −0.20 (−0.9%) |

- **Reclassification, not growth, explains part of NOVEC's commercial jump.** NOVEC
  reported 2.43 TWh industrial in 2019 and zero by 2024 (industrial customers 153 → 0).
  The commercial + industrial total is the safe series. On that basis NOVEC customers
  rose 12% and MWh per customer rose 206%.
- Dominion's commercial + industrial MWh per customer rose 29.9% with 4.4% more customers.
- Dominion's residential customers rose 7.3% while use per residential customer fell 6.2%.
  Its industrial customer count rose 588 → 1,009 while industrial sales fell, which
  suggests customers were moved between classes there too.
- Across all Virginia utilities: commercial +32.6 TWh, residential +0.5 TWh,
  industrial −4.1 TWh. Largest commercial gains: Dominion +19.49, NOVEC +11.17,
  Mecklenburg Electric Cooperative +2.18 (0.09 → 2.27 TWh), Rappahannock +0.14.
- Average commercial load in MW by year, 2018–2025. Dominion: 4,944, 5,152, 5,180,
  5,766, 6,347, 6,719, 6,853, 7,377. NOVEC: 125, 132, 108, 119, 640, 816, 1,128, 1,408.

### Reconciliation with the grid (measured)

| Measure, 2019 → 2025 | Change |
|---|---|
| Dominion (VA) + NOVEC commercial + industrial retail sales | +3,102 average MW |
| DOM zone mean load, all hours (EIA-930) | +3,717 MW |
| DOM zone weather-neutral night baseload (Mission 2B) | +3,805 MW |

The retail growth of two utilities' non-residential classes equals 82–83% of the zone
growth. The two are not the same quantity: retail is at the meter, the zone is at the
grid including losses, and the DOM zone holds other utilities and part of North Carolina.

### Monthly state test (regression)

Outcome: log(Virginia sales) − log(MD + PA + DC + NJ sales), 105 months, month
dummies, Newey-West errors (12 lags).

| Sector | Virginia minus peers, % per year | 95% CI | p |
|---|---|---|---|
| Commercial | +8.44 | 7.81 to 9.08 | < 0.001 |
| Residential | −0.28 | −0.61 to +0.06 | 0.107 |
| Industrial | −3.47 | −4.49 to −2.45 | < 0.001 |

### Average retail prices (measured, revenue ÷ sales, cents/kWh)

| | 2019 | 2025 or 2026 |
|---|---|---|
| Dominion bundled commercial | 7.94 | 9.84 (2025) |
| Dominion bundled residential | 12.06 | 15.20 (2025) |
| NOVEC bundled commercial | 9.84 | 9.54 (2025) |
| NOVEC bundled residential | 12.53 | 12.60 (2025) |
| Virginia residential, all sellers | 12.07 | 17.03 (2026, 9 months) |
| Virginia commercial, all sellers | 8.18 | 11.24 (2026, 9 months) |
| Maryland residential / commercial | 13.12 / 9.97 | 21.34 / 17.11 |
| Pennsylvania residential / commercial | 13.80 / 8.71 | 21.24 / 13.88 |

Virginia's retail prices rose less than its restructured neighbours'. These are average
revenues per kWh, not tariffs, and say nothing about who caused which cost.

### Loudoun building attributes

- LOGIS parcel and structure layers have no storeys, height or floor-area values.
- The county's data center dashboard layer lists 245 buildings: 195 built
  (38.30 M sq ft, 3 without area) and 50 under construction (15.88 M sq ft).
- **Floor area ÷ footprint** (172 footprints ≥1,000 m², measured): p10 0.79, median 1.01,
  p90 2.03, aggregate 1.32. About one storey: 102 footprints (41% of floor area). About
  two: 60 (49%). Three or more: 10 (10%).
- The Guidi et al. benchmark (1.56 kW/m²) is per building *footprint* and already
  averages over multi-storey halls, so the Mission 2 envelope stays an estimate, not a
  strict lower bound.
- **OSM `it_power` tags (crowd-sourced, unverified, capacity not load):** 73 tagged
  polygons sit on built county buildings and total 2,870 MW IT, covering 48% of built
  floor area. Median 2.37 IT kW per m² footprint (IQR 1.21–3.41); 1.36 per m² floor
  area (IQR 0.92–2.07).
- **Modeled local envelope**, tagged density × all built floor area (3.56 km²):
  3,278 / 4,833 / 7,363 MW IT at p25 / median / p75. Tagged sites are probably not a
  random sample, so this is an envelope only.

### Buildout vs baseload

| Year built | Cumulative floor area, M sq ft | Added | DOM night baseload, MW |
|---|---|---|---|
| 2019 | 16.93 | 3.97 | 7,884 |
| 2020 | 20.65 | 3.73 | 8,270 |
| 2021 | 23.85 | 3.20 | 8,896 |
| 2022 | 26.59 | 2.73 | 9,527 |
| 2023 | 29.92 | 3.34 | 10,129 |
| 2024 | 32.82 | 2.89 | 10,812 |
| 2025 | 36.13 | 3.31 | 11,689 |
| 2026 (partial) | 37.83 | 1.70 | 12,905 |

- Levels correlate at r = 0.979 (n = 8). Two rising series always do; this proves little.
- Year-on-year changes correlate at r = −0.845 (p = 0.017, n = 7). Loudoun added a
  steady ~3 M sq ft a year while DOM baseload additions accelerated.
- So Loudoun floor area alone does not track the acceleration in zone baseload. Possible
  reasons the data cannot separate: rising power per square foot, lag between
  completion and full load, and growth outside Loudoun (Prince William, Mecklenburg
  and others).

## Workstream 2 — prices, congestion and capacity (`mission3_prices.py`)

`PJM_API_KEY` is not set and `da_hrl_lmps` returns HTTP 401, so no Data Miner
ingestion was written (there is nothing to test it against). Two free sources were used
instead.

### Day-ahead zonal LMP (EIA wholesale-market archive, measured)

- Coverage: 5 Sep 2020 → 24 Jun 2025, with gaps. Share of hours present: 2020 32%,
  2021 100%, 2022 99.7%, 2023 86.6%, 2024 93.7%, 2025 47.9%. 2019 and 2026 are not
  published. 1,681 complete days.
- Schema verified: LMP = energy + congestion + loss exactly; the energy component is
  identical across zones.

| Year | DOM congestion, $/MWh | 4 peers | DOM − peers | DOM load-weighted | Share of DOM day-ahead energy cost |
|---|---|---|---|---|---|
| 2020 (Sep–Dec) | 2.14 | 0.25 | 1.89 | 2.27 | 9.3% |
| 2021 | 3.39 | −0.03 | 3.42 | 3.74 | 8.6% |
| 2022 | 11.54 | 0.94 | 10.61 | 13.14 | 14.5% |
| 2023 | 4.77 | 0.28 | 4.49 | 5.11 | 13.7% |
| 2024 | 5.06 | 1.15 | 3.91 | 5.78 | 14.1% |
| 2025 (to 24 Jun) | 10.26 | 0.86 | 9.41 | 11.69 | 18.8% |

Congestion component × metered load, covered hours only: $406M (2021), $1,498M (2022),
$501M (2023), $672M (2024), $737M (first half 2025). This is gross and before
congestion-rights offsets; it is not a bill.

### Difference-in-differences (regression)

Outcome: daily DOM minus control-group mean. Baseline Sep 2020–Dec 2021. Controls:
Henry Hub gas price, cooling and heating degree hours for DOM and peers, month dummies.
Newey-West errors, 14 lags, n = 1,681 days.

| Period vs baseline | Congestion vs 4 peers, $/MWh [95% CI] | p | Congestion vs 19 zones | Congestion as % of energy price, vs 4 peers | p |
|---|---|---|---|---|---|
| 2022 | +6.06 [3.80, 8.32] | < 0.0001 | +7.79 [5.34, 10.24] | +6.25 pts | 0.001 |
| 2023 | +2.85 [1.31, 4.39] | 0.0003 | +3.95 [2.19, 5.72] | +6.88 pts | < 0.0001 |
| 2024 | +1.73 [0.27, 3.18] | 0.020 | +3.00 [1.30, 4.70] | +3.79 pts | 0.013 |
| 2025 H1 | +5.83 [2.72, 8.93] | 0.0002 | +7.46 [4.20, 10.72] | +11.18 pts | 0.0009 |
| Linear trend per year | +0.91 [0.45, 1.38] | 0.0001 | +1.27 [0.74, 1.80] | +1.70 pts [0.72, 2.68] | 0.0007 |

- Total LMP gives nearly the same answers (trend +0.95 $/MWh per year vs peers,
  CI 0.47–1.43).
- Placebo across all 20 zones (each zone minus the other 19, monthly): DOM has the
  largest upward trend, +0.99 $/MWh per year. PEPCO is second (+0.81), BGE third (+0.77).
  With 20 zones the smallest possible one-sided permutation p is 1/20 = 0.05.

**How far this goes.** The DOM congestion premium over peers widened and the widening
is statistically significant. It is not monotonic: 2022 coincides with the gas price
spike and first-half 2025 is winter-heavy. PEPCO and BGE moved the same way, which
points to a regional transfer corridor rather than DOM alone. There is no pre-2020
baseline. This is a divergence alongside the load ramp, not proof the ramp caused it.

### Capacity auctions (PJM Base Residual Auction workbooks, measured)

| Delivery year | RTO $/MW-day | DOM $/MW-day | DOM forecast peak, MW | Note |
|---|---|---|---|---|
| 2019/20 | 96.77 | 96.77 | 20,104 | |
| 2020/21 | 76.53 | 76.53 | 19,428 | |
| 2021/22 | 140.02 | 140.02 | 19,330 | |
| 2022/23 | 50.00 | 50.00 | — | DOM obligation in the auction only 3.4 GW |
| 2023/24 | 34.13 | 34.13 | — | 3.6 GW |
| 2024/25 | 28.92 | 28.92 | — | 3.8 GW |
| 2025/26 | 269.92 | **444.26** | 23,021 | DOM +174.34; BGE 466.35 |
| 2026/27 | 329.17 | 329.17 | 24,193 | price cap binds in every zone |
| 2027/28 | 333.44 | 333.44 | 26,019 | price cap binds |
| 2028/29 | 325.00 | 325.00 | 28,023 | price cap binds |

- DOM cleared above the RTO in one of the four uncapped auctions in which it fully
  took part. Four observations support no statistical test, and none is reported.
- The cap hides any zonal separation in the last three auctions. For 2022/23–2024/25
  most Dominion load was outside the auction. That matches Dominion's reported
  self-supply election, which I did not verify against a PJM document.
- DOM's share of the RTO capacity obligation: 13.9% (2019/20) → 16.2% (2025/26) →
  18.2% (2028/29).
- PJM's "RPM Load Adjustments" (large-load additions to the forecast), DOM / RTO in MW:
  3,111 / 6,856 (2026/27), 4,870 / 11,588 (2027/28), 6,956 / 14,814 (2028/29).
  DOM holds 42–47% of the RTO total. These are PJM forecasts, not measurements.

## Workstream 3 — hourly thermal decomposition (`mission3_thermal.py`)

One regression per zone and year on every measured hour: 48 hour-of-day × weekend
dummies and a within-year drift (the weather-insensitive base), a cooling slope above
18 °C with an extra slope above 32 °C, a heating slope below 15 °C with an extra slope
below −5 °C, and 24-hour mean temperature terms. R² 0.91–0.93 for DOM. Errors are
HAC with 24 lags.

### Base vs weather response (modeled split of measured load)

| DOM | 2019 | 2025 | Change |
|---|---|---|---|
| Weather-insensitive base, MW | 8,729 | 12,211 | +3,482 (+39.9%) |
| Mean load, MW | | | +3,717 |
| Share of the change that is base | | | 94% |
| Cooling slope, MW per °C | 559 | 619 | +60 (95% CI +39 to +81) |
| Heating slope, MW per °C | 335 | 379 | +44 (95% CI +30 to +58) |
| Extra slope above 32 °C, MW per °C | 769 [681–857] | 785 [664–907] | no significant change |
| Extra slope below −5 °C, MW per °C | 960 [864–1,055] | 1,108 [960–1,255] | no significant change |

- Base by year: 8,729, 8,988, 9,486, 10,179, 10,877, 11,432, 12,211, and 13,300 in
  2026 (partial year to 4 Dec).
- Pooled peers: base 9,984 → 9,543 MW (−4.4%). Their cooling slope rose 2.4%, their
  heating slope 18.6%. So the heating-slope rise is not specific to DOM; the
  cooling-slope rise is.
- The freeze slope cannot be estimated for 2020, 2021 and 2023 (fewer than 24 hours
  below −5 °C).

### Peak percentiles (measured; 7-day block bootstrap, 2,000 resamples)

| DOM | 2019 | 2025 | Change [95% CI] | 2026 partial |
|---|---|---|---|---|
| Median, MW | 11,291 | 14,885 | +3,594 [2,949, 4,361] | 16,003 |
| 99th percentile, MW | 18,000 | 22,435 | +4,435 [3,348, 5,314] | 23,775 |
| 99.9th percentile, MW | 19,328 | 23,717 | +4,389 [3,922, 5,521] | 24,903 |
| Maximum, MW | 19,803 | 24,957 | | 25,413 |
| P99.9 ÷ median | 1.712 | 1.593 | −0.118 [−0.201, −0.008] | 1.556 |
| Maximum ÷ median | 1.754 | 1.677 | −0.077 [−0.205, +0.006] | 1.588 |
| Load factor (mean ÷ max) | 0.590 | 0.617 | | 0.653 |

- Pooled peers, same test: median −279 MW [−1,035, +488]; P99 −371 [−1,975, +1,269];
  P99.9 −1,352 [−2,458, +1,253]. None differs from zero.
- Weather-normalised (modeled: each year's model run over 2019–2025 weather):
  DOM median +3,788, P99 +4,043, P99.9 +4,286 MW; ratio 1.754 → 1.597.
- Peaks rose by more megawatts than the median (about +4.3–4.4 GW vs +3.6–3.8 GW), yet
  the peak-to-median ratio fell. The zone became flatter in relative terms and higher
  in absolute terms.

## Workstream 4 — peak flexibility and siting (`mission3_optimizer.py`)

### (a) System level (modeled on the measured 2025 profile)

Set-up: a flat block of new load is added to all 8,734 measured DOM hours of 2025
(26 hours are missing in EIA-930 and were not filled). The limit is the historical
zone peak, 24,957 MW (23 Jan 2025, 07:00). That peak is in the profile year, so in
the peak hour the whole new block must be offset.

The top of the 2025 curve is thin: the 20th-highest hour is 1,526 MW below the peak,
the 50th 2,047 MW, the 100th 2,609 MW.

**Curtail the new load only when needed** (method of Norris et al. 2025, Duke
Nicholas Institute; curtailment rate = energy shed ÷ the block's annual energy):

| New flat load | Hours shed | Days | Energy shed | Rate | Mean / longest event | Hours keeping ≥ half the block |
|---|---|---|---|---|---|---|
| 1 GW | 5 | 2 | 2.7 GWh | 0.03% | 2.5 h / 3 h | 40% |
| 2 GW | 45 | 12 | 23.8 GWh | 0.14% | 3.8 h / 7 h | 89% |
| 3.8 GW | 289 | 50 | 278 GWh | 0.84% | 5.6 h / 18 h | 87% |

With separate seasonal limits (May–Sep 23,905 MW; Oct–Apr 24,957 MW; season split is
mine) the rates rise to 0.18%, 0.50% and 1.68%.

Flat load that fits at a given curtailment rate: 2.5 GW at 0.25%, 3.2 GW at 0.5%,
4.0 GW at 1%, 7.3 GW at 5% (single limit); 1.2, 2.0, 2.9, 6.4 GW with seasonal limits.

**Curtailment limited to the top K hours:**

| | K = 20 | K = 50 | K = 100 |
|---|---|---|---|
| Largest flat block K hours of full curtailment can absorb | 1,534 MW | 2,048 MW | 2,641 MW |
| +1 GW: mean reduction of the block across the K hours | 13.3% | 5.3% | 2.7% |
| +2 GW: mean reduction | not enough (25 hours still over, up to 466 MW) | 23.8% | 11.9% |
| +3.8 GW: hours still over the peak / largest residual | 269 / 2,266 MW | 239 / 1,752 MW | 189 / 1,159 MW |

**Smallest 4-hour battery, 85% round-trip efficiency** (linear programme, HiGHS;
battery MW, energy = 4 h × MW):

| Curtailment allowed | +1 GW | +2 GW | +3.8 GW |
|---|---|---|---|
| None (battery only) | 1,000 MW / 4.0 GWh | 2,000 MW / 8.0 GWh | 13,721 MW / 54.9 GWh |
| Top 20 h, up to 50% of block | 500 | 1,000 | 9,599 |
| Top 20 h, up to 100% | 0 | 466 | 6,347 |
| Top 50 h, up to 50% | 500 | 1,000 | 7,546 |
| Top 50 h, up to 100% | 0 | 0 | 3,781 |
| Top 100 h, up to 50% | 500 | 1,000 | 2,848 |
| Top 100 h, up to 100% | 0 | 0 | 1,452 MW / 5.8 GWh |

- At +3.8 GW with 100 curtailment hours allowed, the solver sheds 145.9 GWh in 88
  hours. Curtailment rate = energy shed ÷ the new block's annual energy =
  145.9 GWh ÷ (3.8 GW × 8,734 measured hours = 33.19 TWh) = **0.44%**. The 100-hour
  cap is an upper bound on dispatchable shed hours, not 100 hours at full 3.8 GW
  output (which would give 0.38 TWh / 33.19 TWh = 1.14%).
- Battery-only also needs 500 MW for +0.5 GW, 1,500 MW for +1.5 GW and 4,385 MW for
  +3 GW. Up to 2 GW the battery is sized by power (1 MW per MW of new load). Beyond
  that it is sized by energy: cold-snap events last up to 18 hours and a 4-hour
  battery cannot ride through them.
- A battery sized this way discharges in only 5 hours a year at +1 GW and 45 hours at
  +2 GW (0.7 and 3.2 equivalent full cycles).
- **Measured check:** 2026 (to 9 Dec) exceeded the 24,957 MW record in 8 hours on 3
  days (9 Feb, 2–3 Jul), by up to 456 MW, while the 2026 base rose about 1.1 GW.

Limits of this model: one weather year; perfect foresight; a flat block with no load
shape of its own; a zonal limit that ignores which lines and transformers bind; no
cost data. It is a sizing bound, not a plan.

### (b) Grid-Relief Siting Priority Table (modeled screening)

Method: the 94 OSM substation polygons tagged ≥115 kV were merged into 75 sites
(polygons within 100 m). Each of the 126 county data center parcels was attached to
its nearest site by straight-line distance (median 232 m, maximum 2,171 m); 34 sites
received parcels. Estimated MW = county footprint ≥1,000 m² × 1.56 kW/m²
(range 1.11–2.14). Land = vacant industrial parcels within 1.5 km whose nearest site
this is, excluding parcels already in the county's data center pipeline. Score = mean
of the percentile ranks of estimated MW and of vacant acres, equal weights.

| Rank | Substation site (all 230 kV) | DC parcels | Est. MW (low–high) | MW per parcel acre | OSM-tagged IT MW | Vacant acres (entitled + unentitled) | Largest vacant parcel | Pipeline floor area, m² | Load rank / land rank |
|---|---|---|---|---|---|---|---|---|---|
| 1 | DTC | 5 | 159 (113–219) | 1.80 | 44 | 85.5 + 58.6 | 54.9 | 162,206 | 9 / 2 |
| 2 | Beaumeade | 7 | 244 (173–334) | 1.61 | 366 | 16.5 + 27.5 | 21.5 | 42,128 | 4 / 9 |
| 3 | Ocean Court + Pacific | 10 | 214 (152–293) | 1.46 | 114 | 0 + 33.8 | 7.5 | 151,779 | 5 / 10 |
| 4 | Davis Drive | 4 | 198 (141–272) | 1.55 | 0 | 23.6 + 8.2 | 23.6 | 233,241 | 6 / 12 |
| 5 | Beco | 11 | 244 (173–334) | 1.64 | 201 | 5.7 + 14.5 | 5.2 | 46,540 | 3 / 17 |
| 6 | Global Plaza | 8 | 187 (133–257) | 1.55 | 118 | 0 + 22.5 | 6.5 | 614,675 | 7 / 16 |
| 7 | Poland Road | 1 | 102 (72–139) | 2.12 | 0 | 19.4 + 35.0 | 19.4 | 0 | 21 / 6 |
| 8 | Evergreen Mills | 1 | 81 (58–111) | 0.60 | 0 | 0 + 89.9 | 22.5 | 89,811 | 23 / 4 |
| 9 | Cumulus + Nimbus | 5 | 274 (195–376) | 2.46 | 499 | 0 + 1.2 | 1.2 | 77,847 | 1 / 28 |
| 10 | Farmwell | 5 | 258 (184–354) | 2.09 | 263 | 0 + 1.9 | 1.9 | 0 | 2 / 27 |

- The cluster totals add back to the Mission 2A footprint (2.557 km²; 2,838 / 3,989 /
  5,472 MW). Load is spread out: the top 5 clusters hold 31% of estimated MW, the top
  10 hold 53%.
- The two most loaded clusters (Cumulus + Nimbus, Farmwell) have almost no vacant land
  nearby. Relief there would have to be on-site or behind the meter.
- The four unpermitted-gap parcels (structures present, no data center air permit
  within 500 m; 77,189 m² of footprint) attach to Beco, Goose Creek + Pleasant View,
  Altair and Paragon Park.
- 50 of the 52 OSM sites inside Loudoun sit on a parcel the county lists as an
  existing substation.
- Limits: nearest-substation is geometry, not the electrical feed. Utility territory
  (Dominion vs NOVEC), transformer ratings and loading are not public. OSM voltage tags
  are crowd-sourced. "Vacant" says nothing about ownership intent, price or zoning for
  storage. The equal-weight score is a judgment call; `c_substation_clusters` holds all
  34 clusters so it can be re-weighted.

## Mission 3 data limitations

- EIA has no data center customer class. "Commercial" is utility-defined and
  utilities reclassify (NOVEC 2022–2024).
- EIA-861M utility rows are bundled-only and NOVEC does not report monthly; the monthly
  test uses state totals. The newest months are marked preliminary.
- LMP data: no pre-September-2020 baseline, gaps in 2023–2025, nothing after 24 June 2025.
- Capacity prices: censored by the price cap for 2026/27–2028/29 and by Dominion's
  absence from the auction for 2022/23–2024/25.
- Weather data ends 4 Dec 2026 and load on 10 Dec 2026; all 2026 figures are partial-year.
- The buildout comparison has 7–8 annual points.
- Nothing here measures data center load directly. The attribution is by elimination:
  the growth is commercial, per-customer, round-the-clock, weather-insensitive and
  absent in peer utilities and zones.

# Mission 2

## Headline numbers

| Question | Result |
|---|---|
| Do Loudoun data centers hide under a non-data-center NAICS code? | 17 of 72 state-confirmed data center air permits (24%) do not carry NAICS 518210. They sit under IT-services and telecom codes, not real estate. |
| Is there a federal-vs-state reporting gap? | Not for this list: all 72 Virginia DEQ data center permits are in EPA ECHO. |
| Are EPA facility coordinates usable for spatial joins? | Poorly. Median 280 m from DEQ's coordinate for the same facility; 24 of 72 are more than 2 km off. |
| Do data centers sit next to transmission substations? | Yes. Median 402 m to a ≥115 kV substation vs 1,518 m for other industrial/office parcels. |
| Permitted generator or facility MW? | Not published by any official source probed. (Mission 3 found crowd-sourced OSM `it_power` tags.) |
| Footprint-derived envelope, Loudoun | 2.8–5.5 GW nameplate, 1.4–3.8 GW average draw (assumption-driven, see below). |
| Night-time baseload growth, DOM zone 2019 → 2025 | 7,884 → 11,689 MW (+3,805 MW, +48%). Four peer zones together: +0.1%. |
| DOM excess over peer-tracking counterfactual | +3.8 GW in 2025; +4.9 GW in 2026 (partial year). |

## Part A — bottom-up facility audit (`mission2a_facility_audit.py`)

### A1. NAICS blind spot
- EPA ECHO lists 310 Clean Air Act permits in Loudoun County (244 operating).
- Virginia DEQ publishes a layer "Loudoun Co. Data Centers with Permits: 4.14.26" with 72 sites.
  All 72 were matched to an ECHO permit by name and street address
  (68 on both, 3 on address, 1 on name).
- Of those 72, 55 carry NAICS 518210. The other 17 carry:
  541513 (11), 517110/517111 (3), 517112 (1), 541511 (1), 611310 (1).
- Only 2 of 310 permits use a real-estate code (531120 or 531312). The original
  "shell companies under 531120" premise is not supported.
- 9 permits carry 518210 but are not on the DEQ list (4 operating, 5 permanently closed).

### A2. Coordinate audit
EPA and DEQ coordinates for the same facility differ by 128 m (p25), 280 m (median),
3,298 m (p75) and up to 5,829 m. The DEQ point falls on a county data center parcel
for 61 of 72 sites; the EPA point does so for 35 of 72. Mission 1's distance-based
categories used EPA coordinates and should be treated as unreliable.

### A3. Evidence tiers for all 310 permits

| Tier | Meaning | All | Operating |
|---|---|---|---|
| 1 | On the DEQ data center list | 72 | 72 |
| 2 | On a county data center parcel, plus a NAICS or name signal | 7 | 2 |
| 3 | Self-declared 518210 only | 3 | 2 |
| 4 | Weak signal (operator name or IT/telecom/real-estate NAICS only) | 16 | 6 |
| 5 | No signal | 212 | 162 |

### A4. County land-use ground truth
- Loudoun's parcel layer tags 126 parcels (3,821 acres) as `COM_DATA_CENTER`, holding 223 structures.
- 41 of those parcels (1,668 acres) have no data center air permit within 100 m;
  5 parcels (165 acres) have none within 500 m (4 of the 5 hold structures).
- OpenStreetMap agrees closely: 208 of 220 OSM data center buildings sit on a county
  data center parcel.
- Structures by year built (cumulative; 39 have no year): 101 by 2019, 184 by 2025.

### A5. Substation siting test
One point per parcel, Mann-Whitney U, one-sided.

| Distance to | DC parcels (n=131) | Control parcels (n=903) | P(DC closer) | p |
|---|---|---|---|---|
| Substation ≥115 kV | 402 m median, 59% within 500 m | 1,518 m, 14% | 0.84 | 7.6e-36 |
| Substation <115 kV or untagged | 1,732 m | 1,777 m | 0.56 | 0.012 |

This shows co-location, not direction of cause. Substations are often built to serve
data centers, so proximity cannot be read as "data centers chose sites near existing
substations".

### A6. MW: reported vs derived

**Permitted / reported capacity: none available from an official source.** No regulator
or county source probed publishes generator count, generator MW or facility MW.
OpenStreetMap carries unverified `it_power` tags; see Mission 3, workstream 1.

**Footprint-derived MW envelope (an estimate, not a measurement):**

| Footprint source | Area | Nameplate MW (p25 / median / p75 density) | Average draw MW (range) |
|---|---|---|---|
| County building footprints ≥1,000 m² on DC parcels (189 buildings) | 2.56 km² | 2,838 / 3,989 / 5,472 | 1,362 – 3,830 |
| OSM `building=data_center` (220 buildings) | 3.02 km² | 3,348 / 4,706 / 6,456 | 1,607 – 4,519 |

Assumptions, all of which move the answer:
- Density 1.56 kW/m² median, IQR 1.11–2.14, from Guidi et al. 2026, "Assessing the
  Carbon Emissions and Energy Consumption of U.S. Hyperscale Data Centers"
  (Nature Sustainability / [arXiv:2606.05420](https://doi.org/10.48550/arXiv.2606.05420),
  Table S.3.4; 403 US hyperscale facilities, facility-inclusive nameplate per building
  floor area). A sensitivity range across the IQR is shown in the nameplate envelope.
- Utilisation 0.48–0.70 of nameplate.
- Footprint area is used as building area, as in the benchmark. Mission 3 confirmed
  multi-storey halls (floor area 1.32× footprint).
- Includes buildings under construction or not yet energised.

## Part B — top-down grid check (`mission2b_grid_load.py`)

### Data loaded
- `b_pjm_zone_load_hourly`: 1,480,820 hourly rows for all 20 PJM zones from 17 EIA-930
  sub-region files, 2018-07-01 to 2026-12-10. 1,439,900 rows have demand. 8,880 rows
  flagged as non-physical (almost all zeros in the RECO zone; 2 hours in DOM, Oct 2021,
  reading over 1,000,000,000 MW).
- `b_weather_hourly`: 665,064 hourly rows for 9 points from the Open-Meteo archive, no gaps.
  DOM = mean of Ashburn, Richmond, Norfolk. BC = Baltimore. PEP = Washington DC.
  PL = Allentown, Harrisburg, Scranton. AE = Atlantic City.
- Zone data starts mid-2018 and 2018 is incomplete, so the base year is 2019.

### Weather-neutral night baseload
Filter: 02:00–05:00 Eastern, zone temperature 12–18 °C, every station 9–21 °C.
173–297 qualifying hours per zone-year.

Two filters appear in the figure titles and are distinct:
- **Temperature-filtered nights** (Dominion vs four peers): hours ending 03:00, 04:00
  and 05:00 local (02:00–05:00 Eastern), kept only when the zone-average Open-Meteo
  temperature is 12–18 °C and every station is 9–21 °C.
- **Mild months** (all-20-PJM-zones chart, `zone_night_shoulder_year`): the same
  02:00–05:00 Eastern window restricted to April, May and October, with **no
  temperature filter** — a simpler robustness measure that works for all 20 zones
  because weather was fetched only for DOM and four peers.

Mean load in MW:

| Year | DOM | BC | PEP | PL | AE |
|---|---|---|---|---|---|
| 2019 | 7,884 | 2,361 | 2,284 | 3,307 | 875 |
| 2020 | 8,270 | 2,320 | 2,164 | 3,027 | 845 |
| 2021 | 8,896 | 2,408 | 2,234 | 3,423 | 860 |
| 2022 | 9,527 | 2,402 | 2,288 | 3,524 | 889 |
| 2023 | 10,129 | 2,358 | 2,277 | 3,450 | 864 |
| 2024 | 10,812 | 2,429 | 2,278 | 3,524 | 881 |
| 2025 | 11,689 | 2,315 | 2,236 | 3,437 | 850 |
| 2026 (to Dec 10) | 12,905 | 2,401 | 2,221 | 3,493 | 840 |

Index, 2019 = 100: DOM 148.3 in 2025 and 163.7 in 2026. Peers in 2025: BC 98.1,
PEP 97.9, PL 103.9, AE 97.1.

### DOM excess over its peers
Counterfactual = DOM's 2019 baseload × pooled peer index.

| Year | DOM actual | DOM if it tracked peers | Excess | Excess, median spec | Excess, Apr/May/Oct only |
|---|---|---|---|---|---|
| 2020 | 8,270 | 7,463 | 807 | 809 | 850 |
| 2021 | 8,896 | 7,972 | 924 | 825 | 875 |
| 2022 | 9,527 | 8,131 | 1,396 | 1,412 | 1,439 |
| 2023 | 10,129 | 7,993 | 2,136 | 2,090 | 2,163 |
| 2024 | 10,812 | 8,139 | 2,673 | 2,661 | 2,622 |
| 2025 | 11,689 | 7,894 | 3,795 | 3,757 | 3,723 |
| 2026 (partial) | 12,905 | 7,998 | 4,907 | 4,829 | 4,923 |

- The three specifications agree within about 100 MW in every year.
- The yearly increment grew from roughly 500–700 MW (2022–2024) to about 1,100 MW (2025, 2026).
- The 2020 excess is inflated by the peers' pandemic dip (pooled index 94.7), not by DOM growth alone.
- Across all 20 PJM zones (Apr/May/Oct nights, no weather filter), DOM added 3,627 MW
  from 2019 to 2025. Next is AEP at 1,423 MW. Fourteen zones changed by less than 100 MW either way.

### What this does and does not prove
- It proves the Dominion zone added about 3.8 GW of round-the-clock, weather-independent
  load between 2019 and 2025 that its neighbours did not.
- It does not attribute that load to data centers, or to Loudoun. The DOM zone covers
  most of Virginia and north-east North Carolina, and load data carries no customer class.
- Part A's footprint envelope and Part B's excess are not directly comparable: the
  envelope covers all Loudoun buildings standing in 2025 (101 of the dated structures
  pre-date 2020), while the excess is zone-wide growth since 2019.
- Press reports quote Dominion's billed data center peak at 3,183 MW (2023), 3,636 MW
  (2024) and 4,237 MW (2025). These were not checked against Dominion's filings and are
  given only as context.

## Dead ends and API walls

| Source | What happened |
|---|---|
| PJM Data Miner 2 (`https://api.pjm.com/api/v1/da_hrl_lmps`, `rt_hrl_lmps`, `hrl_load_metered`) | HTTP 401 without a key; `PJM_API_KEY` is still unset. Mission 3 used the EIA wholesale-market archive instead. Register free at `https://apiportal.pjm.com`, subscribe to the Data Miner 2 API, then `export PJM_API_KEY=<key>`. |
| EIA wholesale-market archive (PJM day-ahead zonal LMP) | No key needed, but covers only 5 Sep 2020 – 24 Jun 2025 with gaps; 2019 and 2026 files do not exist. |
| PJM capacity auction workbooks | Downloadable with a browser user-agent. Prices are capped for 2026/27–2028/29; Dominion is mostly absent for 2022/23–2024/25. |
| EIA-861 2019 file | An extra "Short Form" column shifts every sector block by one. The reader now locates the blocks by header and asserts the layout. |
| EIA-861M | Utility rows are bundled-only; NOVEC is absent. Only state totals were usable for the monthly test. |
| Loudoun LOGIS parcels and structures | No storeys, height or floor-area values. Virginia DEQ's layer has no dates. |
| EPA ECHO Detailed Facility Report (`dfr_rest_services.get_dfr`) | Works, but returns permit programs and compliance history only. No generator count, capacity or emissions. |
| EPA ECHO pollutant report (`caa_poll_rpt_rest_services.get_caa_poll_rpt`) | HTTP 500 for every ID tried. |
| Virginia DEQ statewide air-permit layers (`gisdata.deq.virginia.gov` EDMA MapServer) | 404 "Service not found"; other folders require a token. `gis.deq.virginia.gov` unreachable. Only DEQ's separate data center layer was usable, so the federal-vs-state test covers data centers only. |
| Loudoun County structures layer (LOGIS) | The square-footage field is empty. Mission 2 used footprint polygons; Mission 3 found gross floor area in the county's data center dashboard layer. |
| LBNL 2024 US Data Center Energy Usage Report | Checked the full text: it contains no per-area power density. Guidi et al. 2026 was used instead. |
| EIA-930 sub-region demand | Starts July 2018 and DOM is blank until late 2018. 2018 cannot serve as a base year. |
| EPA `p_cty` county filter | Silently ignored (returns all of Virginia). `p_fips=51107` is required. |

## Reproduce

```bash
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python mission1_unmask.py
.venv/bin/python mission2a_facility_audit.py
.venv/bin/python mission2b_grid_load.py      # add --refresh to re-download
.venv/bin/python mission3_attribution.py     # needs the a_* and b_* tables above
.venv/bin/python mission3_prices.py
.venv/bin/python mission3_thermal.py
.venv/bin/python mission3_optimizer.py
```

Raw responses are cached in `data/raw/` (556 MB, mostly EIA-930). Processed tables are in
`data/voltshadow.duckdb` (`a_*` facility tables, `b_*` grid tables, `c_*` Mission 3 tables)
with summary CSVs in `data/` (`c_da_lmp_hourly` and `c_state_sector_monthly` are database-only).
The four Mission 3 scripts run in about a minute in total from the cache; their last
outputs are in `logs/`.

| File | Purpose |
|---|---|
| `sources.py` | Cached fetchers for EPA, OSM, Loudoun GIS, Virginia DEQ, EIA-930, EIA-861, EIA wholesale prices, PJM auction workbooks, Henry Hub, Open-Meteo |
| `util.py` | Database connection and table/CSV writer shared by Mission 3 |
| `mission1_unmask.py` | Day-1 recon (superseded by 2A for classification) |
| `mission2a_facility_audit.py` | Part A: NAICS audit, coordinate audit, siting test, MW envelope |
| `mission2b_grid_load.py` | Part B: load and weather ingest, night baseload, DOM vs peers |
| `mission3_attribution.py` | Workstream 1: EIA-861 decomposition, state trend test, Loudoun floor area and buildout |
| `mission3_prices.py` | Workstream 2: day-ahead LMP difference-in-differences, capacity auction tables |
| `mission3_thermal.py` | Workstream 3: hourly thermal model, peak percentiles, bootstrap |
| `mission3_optimizer.py` | Workstream 4: curtailment and battery sizing, substation cluster ranking |
