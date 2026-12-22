# VoltShadow portfolio kit

Resume entries, interview answers and a launch post. Every number below also appears in `README.md`, and `pytest` checks the headline ones against `data/app/`. If you edit a number here, run the tests.

**Three rules for using this material**

1. Say "Dominion zone", not "Loudoun", for any load or price number. Only the permit audit and the siting screen are county-level.
2. Say "consistent with data centers" or "attributed by elimination". No public dataset labels data center load, and this project does not claim to have measured it.
3. Say "modeled" for the battery sizes, the MW envelope and the siting ranks.

One placeholder is left: the launch post ends with `[link]`. Replace it with the address of your repository or app before posting.

---

## Resume entries

### Three bullets

<!-- resume3:start -->
**VoltShadow: public-data audit of data center load in Northern Virginia** (Python, DuckDB, SciPy, statsmodels, Streamlit)

- Audited 310 EPA air permits against Virginia's own data center list and county parcels: the standard industry-code filter (NAICS 518210) misses 17 of 72 confirmed sites (24%), and EPA's coordinates sit a median 280 m from the state's, with 24 of 72 more than 2 km away.
- Measured a +3,805 MW (+48%) rise in the PJM Dominion zone's weather-neutral night baseload from 2019 to 2025 using hourly EIA-930 data for 20 zones, and traced 82–83% of the zone's growth to commercial and industrial retail sales at two utilities (EIA-861).
- Built a linear-programme battery model on the measured 2025 load curve and a four-tab Streamlit app: holding the 2025 peak with 3.8 GW of new flat load takes 54.9 GWh of 4-hour batteries, or 5.8 GWh if the load can shed for up to 100 hours a year.
<!-- resume3:end -->

### Five bullets

<!-- resume5:start -->
**VoltShadow: public-data audit of data center load in Northern Virginia** (Python, DuckDB, pandas, SciPy, statsmodels, GeoPandas, Streamlit, Plotly, pytest)

- Built a reproducible pipeline over seven public data providers (EPA, Virginia DEQ, Loudoun County GIS, OpenStreetMap, EIA, PJM, Open-Meteo), with no mock or sample data; reduced 556 MB of raw downloads to a 1.1 MB Parquet export that the app runs on.
- Tested and rejected the starting hypothesis that data centers file under a real-estate code (2 of 310 permits do). Found instead that a NAICS 518210 filter misses 17 of 72 state-confirmed sites (24%), and that EPA and state coordinates for the same site differ by a median 280 m, with 24 of 72 more than 2 km apart.
- Measured a +3,805 MW (+48%) rise in Dominion-zone night baseload on mild nights, 2019 to 2025, against flat peer zones; matched 82–83% of the zone's growth to commercial and industrial sales at Dominion Virginia and NOVEC after correcting for a customer-class reclassification at NOVEC.
- Estimated a widening of Dominion's day-ahead congestion premium over four peer zones of +0.91 $/MWh per year (95% CI 0.45 to 1.38) with a difference-in-differences regression and a 20-zone placebo test, and documented why the result stops short of a causal claim.
- Sized batteries by linear programme on 8,734 measured hours: 54.9 GWh to hold the 2025 peak with +3.8 GW of flat load, or 5.8 GWh with 100 hours of curtailment. Shipped a four-tab Streamlit app with a live solver and a test suite that recomputes every published number.
<!-- resume5:end -->

---

## Eight technical interview questions

### Q1. What was your starting hypothesis, and what happened to it?

I started from the idea that data center operators hide in EPA permit data behind shell companies filed under a real-estate code, NAICS 531120. I tested that before building anything on it. Of the 310 Clean Air Act permits in Loudoun County, 2 use a real-estate code. The hypothesis was wrong.

What I found instead came from a second source. Virginia DEQ publishes its own list of 72 permitted data centers in the county. I matched all 72 to EPA permits by name and street address. 17 of 72 do not carry the data center code, NAICS 518210. They are filed under IT services (541513, eleven sites) and telecom codes. So the blind spot is real, 24%, but the mechanism is ordinary miscoding and not shell companies.

I kept the failed hypothesis in the write-up. A result I only found because the first idea failed is more believable when the reader can see that.

### Q2. How did you audit EPA's coordinates, and what does the result mean?

For each of the 72 matched sites I had two points: EPA's and the state's. I computed the distance between them. The median is 280 m, the 75th percentile is 3,298 m and the maximum is 5,829 m. 24 of 72 are more than 2 km apart.

Two more checks made that useful. First, I tested both points against the county's data center parcel polygons. The state's point lands on a data center parcel for 61 of 72 sites; EPA's does for 35 of 72. Second, I looked at the 24 large offsets. 23 of them share an EPA coordinate with another site, across just four coordinates. That is what a place-level geocode would produce, but I did not verify the cause, so I say so.

The practical consequence was inside my own project. My first-pass analysis classified facilities by distance from EPA points. I marked those categories as unreliable and redid the classification with the state's points and the county parcels.

### Q3. How do you know the load growth is data centers?

I don't know it directly, and I say that. Grid load data has no customer class, and EIA has no data center class.

What I can show is elimination. The Dominion zone's night baseload on mild nights rose +3,805 MW from 2019 to 2025. Four neighbouring zones stayed flat. The growth shows up at 2 to 5 a.m. at 12–18 °C, so it is not weather and not daytime activity. An hourly temperature model puts 94% of the change in the weather-insensitive base. At the retail meter, the growth is in commercial and industrial sales, and it comes from use per customer rather than more customers. And the load got flatter: the ratio of the 99.9th-percentile hour to the median hour fell 1.712 → 1.593.

Large, flat, round-the-clock, weather-insensitive, commercial, per-customer, and absent next door. That fits data centers and I know of nothing else that fits. It also agrees with the county's building records: data center construction continued through the period, and the newer buildings are taller (median floor area ÷ footprint 1.00 → 1.92 for buildings from before 2020 and from 2020 on). It is still an inference, and it is for the whole Dominion zone, not Loudoun County.

### Q4. What was the NOVEC reclassification and how did you catch it?

NOVEC is the Northern Virginia Electric Cooperative. In EIA-861 its commercial sales went 1.16 → 12.33 TWh from 2019 to 2025, which looks like a tenfold rise. In the same years its industrial class went from 2.43 TWh and 153 customers to zero.

That is a reclassification: the large customers moved from one class to the other. I caught it because I decomposed every class into customers and use per customer, and a class falling to exactly zero stands out. The fix is to add commercial and industrial before comparing. On that basis NOVEC grew by 998 average MW, which is large but not tenfold.

Two smaller catches came from the same habit of checking the raw file. The utility ID I was given for NOVEC, 13781, belongs to a Minnesota utility; NOVEC is 13640. And the 2019 EIA-861 file has an extra column that shifts every sector block by one, so my reader finds the blocks by header and asserts the layout.

### Q5. Why night hours on mild nights, and why those peer zones?

I wanted a measure that weather cannot move. Between 02:00 and 05:00 there is little human activity. Between 12 and 18 °C there is little heating or cooling. What is left is baseload. I also required every weather station in the zone to be between 9 and 21 °C, so that a mild average cannot hide a cold corner.

The peers are BGE, PEPCO, PPL and Atlantic City Electric: neighbouring zones with similar weather and without a comparable buildout. Their pooled index in 2025 is within a fraction of a percent of 2019. I then ran the simpler version for all 20 PJM zones so the choice of peers could not drive the answer. Dominion is first with the largest rise; AEP is second with well under half of it.

The base year is 2019 because the zone data for 2018 is incomplete. I did not fill missing hours in any year.

### Q6. Walk me through the difference-in-differences and the permutation test.

The outcome is Dominion's daily day-ahead congestion price minus the mean of four peer zones. The baseline is September 2020 to December 2021. I control for the Henry Hub gas price, cooling and heating degree hours, and month of year, and I use Newey-West errors with 14 lags because daily prices are autocorrelated. Over 1,681 days the linear trend is +0.91 $/MWh per year, with a 95% interval of 0.45 to 1.38.

The placebo test asks whether that trend is special. I compute the same trend for each of the 20 zones against the other 19. Dominion ranks #1 of 20. With 20 zones, the smallest p-value a rank test can give is 1 in 20, so p = 0.05. That is the floor, not a strong result, and I report it that way.

I also report three things that weaken it. There is no price data before September 2020, so the baseline is already inside the load ramp. The yearly effects are not monotonic: 2022 is high, which coincides with the gas spike. And PEPCO and BGE rank second and third, which suggests a regional transfer corridor and not Dominion alone. My conclusion is a divergence alongside the load ramp, not proof of cause.

### Q7. What is the 18-hour wall?

I add a flat block of new load to every measured hour of 2025 and ask for the smallest 4-hour battery that keeps the total at or below the 2025 peak. It is a linear programme with an 85% round-trip efficiency.

For small blocks the battery is sized by power: one MW of battery per MW of load, up to 2.4 GW. Then energy takes over. At 3.8 GW the zone would be above the limit for 289 hours in the year, and the longest unbroken run is 18 hours, on the night of 22 to 23 January 2025 at the end of a three-day cold snap. A 4-hour battery cannot cover an 18-hour run, and over that cold snap the gaps between peaks are too short to recharge. The answer is 13,721 MW and 54.9 GWh, which is about 3.6 MW of battery for each MW of new load.

If the new load can shed in up to 100 of the highest-load hours, the battery falls to 5.8 GWh. The solver actually sheds 145.9 GWh in 88 hours, which is 0.44% of the new block's annual energy (145.9 GWh ÷ [3.8 GW × 8,734 measured hours = 33.19 TWh]). That trade is the point of the project's last tab: a little flexibility replaces most of the storage.

The limits are one weather year, perfect foresight and no network. It is a lower bound on the battery, not a design.

### Q8. How did you keep the project honest, and what would you do next?

Three rules. No mock data: every script runs against the real download and prints the real columns before I write any maths on them. Every result is labelled measured, tested or modeled. And every dead end is written down. PJM's own API returned 401 without a key, EPA's pollutant report returned 500, and Virginia's statewide permit layers returned 404; those are listed with what I used instead.

Then I automated it. The test suite recomputes each number in the README from the app's data and fails if the text and the data disagree. It also runs the Streamlit app with network sockets blocked, and checks that no file headed for GitHub reaches 90 MB.

Next, I would get a PJM API key. PJM's own price archive should reach back before 2020, which is the baseline the price test lacks. I could not confirm that without a key. I would also run the battery model on more weather years, because one January cold snap sets the whole result.

---

## Launch post (LinkedIn or Substack, 350 words)

<!-- post:start -->
**I tried to find Northern Virginia's data centers in public data. My first hypothesis was wrong.**

Loudoun County, Virginia, is called Data Center Alley. I wanted to know how much of its load free public data can show. I set one rule: no mock data, and every claim checked against a source.

**The hypothesis that failed.** I expected operators to hide behind real-estate shell companies in EPA permit records. They don't: 2 of 310 permits use a real-estate code.

**What the audit found instead.** Virginia keeps its own list of 72 permitted data centers. EPA's standard industry code misses 17 of 72. Most are filed as IT services. EPA's coordinates are also off: the median gap to the state's point is 280 m, and 24 of 72 are over 2 km away.

**What the meter shows.** I used hourly load from 2 to 5 a.m. on mild nights, when weather and people matter least. The Dominion zone grew +3,805 MW between 2019 and 2025. Neighbouring zones stayed flat. Commercial and industrial sales at two utilities account for 82–83% of the zone's growth. One of them, NOVEC, moved its industrial customers into the commercial class, which makes one line look like a tenfold rise. It isn't.

**What I can't claim.** No public dataset labels data center load, so this is attribution by elimination, for a zone much larger than one county. Dominion's congestion premium rose faster than any other PJM zone's, #1 of 20. But with 20 zones the best possible p-value is 0.05, and my price data starts after the ramp began. I call that a divergence, not a cause.

**The 18-hour wall.** I modeled 3.8 GW of new flat load on the measured 2025 curve. Holding the old peak with 4-hour batteries alone takes 54.9 GWh, because a January cold snap keeps load above the limit for 18 hours straight. If the new load can switch off for up to 100 hours a year, 5.8 GWh is enough.

A little flexibility replaces most of the storage. That is a model result for one weather year.

Code, data and tests: [link]
<!-- post:end -->
