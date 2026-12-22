# VoltShadow visual polish — summary

Presentation-only pass on the four-tab Streamlit dashboard. No data, number, metric
value, Plotly figure payload, pipeline script, test, or committed verification
screenshot was changed.

## Files changed

| File | Change |
|---|---|
| `.streamlit/config.toml` | Ivory editorial theme: `primaryColor = #b5341f`, `backgroundColor = #faf8f4`, `secondaryBackgroundColor = #f1ece3`, `textColor = #24211e`, `font = "sans serif"`. `[server]` and `[browser]` untouched. |
| `app.py` | One shared `st.markdown(..., unsafe_allow_html=True)` block at page top carrying presentation CSS + hero markup; one registered `pio.templates["voltshadow"]` used by `style()`; kicker, one-line subtitle and source/caveat line. |
| `POLISH_SUMMARY.md` | This file. |
| `polish_preview.png` | Preview of the polished Tab 2 view — **rendered from app code/data via AppTest + Kaleido, not a browser capture of the hosted URL.** |

## What changed visually

- **Theme:** ivory (`#faf8f4`) with warm parchment secondary surfaces (`#f1ece3`) and
  the existing arm red (`#b5341f`) as primary accent. Text `#24211e` on `#faf8f4`
  is ~15:1 contrast; `#b5341f` on `#faf8f4` is ~6.5:1 (both WCAG AA).
- **Page rhythm:** `.block-container` capped at 1100px with tighter padding;
  hairline `1px` dividers, 8/16/24px spacing rhythm, tightened heading letter-spacing.
- **Metric cards:** styled via CSS on the existing `st.metric` elements — uppercase
  micro labels (`0.66rem`), large `tabular-nums` values (`1.6rem`), small muted
  notes, white card on hairline border, and a 150 ms hover border transition.
  `prefers-reduced-motion: reduce` disables the transition.
- **Hero / "wow":** subtle CSS `linear-gradient` behind the hero card (no image),
  with kicker `PJM GRID AUDIT · 2019–2025`, the unchanged title text, a one-line
  subtitle, and a muted live-data-source line carrying the "not proof of what
  caused it" caveat.
- **Plotly template:** `pio.templates["voltshadow"]` — transparent paper/plot
  background, muted warm gridlines (`#e5ded2`), consistent sans font, tabular-nums
  tick CSS, and `colorway` built from the app's existing `RED, AMBER, BLUE, GREEN,
  PURPLE` constants. Applied in `style()` only; data arrays and trace geometry are
  untouched.
- **Tab labels:** intentionally left verbatim (`1 · Regulatory & Geospatial Audit`,
  etc.). `tests/test_voltshadow.py` pins the four labels exactly, and the task
  forbids changing `tests/`, so the tab-bar polish is typographic/underline CSS
  rather than renamed labels.

## Verification

- `pytest -q` → **exit code 0, 163 passed** (test count unchanged).
- **No metric or figure data changed:** ran `AppTest` on the pre-polish `app.py`
  (from `origin/main`) and on the polished `app.py` and compared all rendered
  payloads:
  - 18 metric cards: `(label, value, delta)` identical.
  - 19 Plotly charts: `data` arrays identical; only `layout.template` changed.
- **Headline spot-check** (from the app's rendered metric cards):
  `17 of 72` (`24% blind spot`), `24 of 72`, `+3,805 MW` (`+48%`), `+3,795 MW`
  (`DOM excess over peers`), `54.9 GWh` → `5.8 GWh`, `+0.91 $/MWh/yr`,
  `DOM #1 of 20` (`p = 0.05`).
  The hosted URL renders in JavaScript and could not be screen-scraped from this
  sandbox; Streamlit Cloud redeploys from `main` automatically on merge.
- `git diff screenshots/` → empty; the four verification screenshots are unchanged.
- `git diff --stat origin/main` (tracked files) → only `.streamlit/config.toml`
  and `app.py`; `POLISH_SUMMARY.md` and `polish_preview.png` are new files. No
  pipeline, data, `docs/FINDINGS.md`, `tests/`, or README numbers changed.
- **390 px width:** CSS stacks `st.columns` and metric cards below 640px, sets
  `min-width: 0` on columns, and gives dataframes/tables `max-width: 100%;
  overflow-x: auto` with `overflow-x: hidden` on the app container. No browser
  viewport tool was available here to measure rendered overflow directly.
- **Dependencies:** none added; no animation libraries, no 3D.
