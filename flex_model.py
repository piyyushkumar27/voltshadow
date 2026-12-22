"""Peak-flexibility model shared by the app, the app-data export and the tests.

A flat block of new load is added to a measured hourly load curve. The model finds
what keeps the total at or below a fixed limit:
  * shedding the new block only in hours that would exceed the limit,
  * the smallest 4-hour battery (85% round trip), by linear programme,
  * the battery plus shedding of the new block in the K highest-load hours.

Needs numpy and scipy only. The load curve is measured; every output is a model result
for one weather year with perfect foresight.
"""
import numpy as np
from scipy.optimize import linprog
from scipy.sparse import coo_matrix, csr_matrix, hstack, identity, vstack

BESS_HOURS = 4.0
ROUND_TRIP = 0.85
ETA = np.sqrt(ROUND_TRIP)          # one-way efficiency, charge and discharge alike


def curtail_as_needed(load, growth, limit):
    """MW of the new block shed each hour so that load + block <= limit."""
    return np.clip(np.asarray(load) + growth - limit, 0, growth)


def top_hours(load, k):
    """Positions of the k highest-load hours."""
    return np.argsort(-np.asarray(load), kind="stable")[:k]


def event_lengths(mask, hours_since_start):
    """Lengths of runs of consecutive True hours. A gap in the clock ends a run."""
    lengths, run, prev = [], 0, None
    for on, t in zip(mask, hours_since_start):
        contiguous = prev is not None and t - prev == 1
        if on and run and contiguous:
            run += 1
        elif on:
            if run:
                lengths.append(run)
            run = 1
        elif run:
            lengths.append(run)
            run = 0
        prev = t
    if run:
        lengths.append(run)
    return np.array(lengths, dtype=int)


def exceedance_summary(load, hours_since_start, growth, limit):
    """Hours, energy and event lengths above the limit when the block is never shed."""
    cut = curtail_as_needed(load, growth, limit)
    on = cut > 0
    ev = event_lengths(on, hours_since_start)
    return {
        "hours_over": int(on.sum()),
        "energy_over_gwh": float(cut.sum() / 1000),
        "curtailment_rate_pct": float(100 * cut.sum() / (growth * len(cut))) if growth > 0 else 0.0,
        "events": int(len(ev)),
        "mean_event_h": float(ev.mean()) if len(ev) else 0.0,
        "longest_event_h": int(ev.max()) if len(ev) else 0,
    }


def solve(load, growth, limit, k=0, depth=1.0):
    """Smallest 4-hour battery (MW) so that, in every hour,
        load + growth - shed + charge - discharge <= limit.
    `shed` is free between 0 and depth x growth, but only in the k highest-load hours.
    Energy = BESS_HOURS x MW. State of charge is cyclic over the year. Hours missing
    from the curve are skipped; the battery state carries across the gap.

    Returns a dict with the battery size and the hourly dispatch of one optimal solution
    (the dispatch is not unique; the battery size is).
    """
    load = np.asarray(load, dtype=float)
    n = len(load)
    idx = top_hours(load, int(k)) if k else np.array([], dtype=int)
    m = len(idx)
    i_dis, i_soc, i_shed = 1 + n, 1 + 2 * n, 1 + 3 * n
    eye = identity(n, format="csr")
    zn, z1, zm = csr_matrix((n, n)), csr_matrix((n, 1)), csr_matrix((n, m))
    one = csr_matrix(np.ones((n, 1)))
    nxt = coo_matrix((np.ones(n), (np.arange(n), (np.arange(n) + 1) % n)), shape=(n, n)).tocsr()
    sel = coo_matrix((np.ones(m), (idx, np.arange(m))), shape=(n, m)).tocsr() if m else zm

    # state[t+1] - state[t] - ETA*charge[t] + discharge[t]/ETA = 0
    a_eq = hstack([z1, -ETA * eye, eye / ETA, nxt - eye, zm], format="csr")
    a_ub = vstack([
        hstack([z1, eye, -eye, zn, -sel]),                # net load <= limit
        hstack([-one, eye, zn, zn, zm]),                  # charge <= P
        hstack([-one, zn, eye, zn, zm]),                  # discharge <= P
        hstack([-BESS_HOURS * one, zn, zn, eye, zm]),     # state <= 4 h x P
    ], format="csr")
    b_ub = np.concatenate([limit - load - growth, np.zeros(3 * n)])

    cost = np.zeros(1 + 3 * n + m)
    cost[0] = 1.0
    cost[1:i_soc] = 1e-8                                  # no pointless cycling
    cost[i_shed:] = 1e-6                                  # shed only what the battery cannot cover
    bounds = [(0, None)] * (1 + 3 * n) + [(0, depth * growth)] * m
    res = linprog(cost, A_ub=a_ub, b_ub=b_ub, A_eq=a_eq, b_eq=np.zeros(n), bounds=bounds, method="highs")
    if res.status != 0:
        return {"feasible": False, "bess_mw": np.nan, "bess_gwh": np.nan}

    x = res.x
    p = max(float(x[0]), 0.0)
    charge, discharge, soc = x[1:i_dis], x[i_dis:i_soc], x[i_soc:i_shed]
    shed = np.zeros(n)
    shed[idx] = x[i_shed:]
    net = load + growth - shed + charge - discharge
    return {
        "feasible": True, "bess_mw": p, "bess_gwh": BESS_HOURS * p / 1000,
        "discharge_gwh": float(discharge.sum() / 1000),
        "discharge_hours": int((discharge > 1e-3).sum()),
        "equivalent_full_cycles": float(discharge.sum() / (BESS_HOURS * p * ETA)) if p > 1e-6 else 0.0,
        "shed_gwh": float(shed.sum() / 1000), "shed_hours": int((shed > 1e-3).sum()),
        "max_net_mw": float(net.max()),
        "charge": charge, "discharge": discharge, "soc": soc, "shed": shed, "net": net,
    }


def worst_week_start(load, growth, limit, window=168):
    """Start position of the `window` consecutive rows with the most energy above the limit.
    Falls back to the window centred on the highest-load hour when nothing exceeds it."""
    load = np.asarray(load, dtype=float)
    over = np.clip(load + growth - limit, 0, None)
    if over.sum() <= 0:
        return int(np.clip(np.argmax(load) - window // 2, 0, max(len(load) - window, 0)))
    c = np.concatenate([[0.0], np.cumsum(over)])
    sums = c[window:] - c[:-window]
    return int(np.argmax(sums))


def sizing_span(soc, bess_mw):
    """The stretch that sizes an energy-limited battery: the longest run that starts with
    the battery full and ends with it empty, with no other empty point in between.
    Returns (first, last) positions in the state-of-charge array, or None when the battery
    never goes from full to empty (it is then sized by power, or not needed)."""
    cap = BESS_HOURS * bess_mw
    if cap <= 1e-6:
        return None
    soc = np.asarray(soc)
    full = np.flatnonzero(soc >= cap * (1 - 1e-6))
    empty = np.flatnonzero(soc <= cap * 1e-6)
    best = None
    for e in empty:
        before = full[full < e]
        if not len(before):
            continue
        f = before[-1]
        if ((empty > f) & (empty < e)).any():
            continue
        if best is None or e - f > best[1] - best[0]:
            best = (int(f), int(e))
    return best


def window_start(centre, n, window=168):
    """Start position of a `window`-row slice centred on `centre`, kept inside 0..n."""
    return int(np.clip(centre - window // 2, 0, max(n - window, 0)))
