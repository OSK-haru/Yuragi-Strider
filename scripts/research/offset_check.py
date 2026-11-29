"""Does averaging over the start of the neighbour's DD flatter S?

F and S both averaged the curves over start offsets of the neighbour's pulse train (rc.OFFSETS, rounded onto
the grid: at tau 0.2 us that counts some of the 5 possible starts twice). On a device the start is fixed by the
compiled schedule: every shot of a circuit sees the same offset. The user of M does not know the neighbour's
schedule, so S averages uniformly over every possible start; the data (F) has one fixed start.
Offsets differ by at most a constant phase zeta * tau (+ one pulse's AC Stark phase), so they matter most for a
large ZZ and a long tau.

Conditions: ZZ 0.9 and 54 kHz, DD XX tau 0.2 and 1.0 us, crosstalk 0, 1.4 %, 4.5 %, the first kick phase of
dd_spacing.py; M's TLS rate the median, fixed; readout errors as nonstationary_test.py. Fixed starts: 5 evenly
spread over one period. Reported: the fitted-S power at 100 000 shots and fitted ZZ / device ZZ, per start.

Run from the repo root:  python scripts/research/offset_check.py
"""

from __future__ import annotations

import json
import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")   # one process per core: threaded BLAS would oversubscribe
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import dd_spacing as dd  # noqa: E402
import nonstationary_test as nst  # noqa: E402
import rate_convergence as rc  # noqa: E402
import shots_to_distinguish as std  # noqa: E402
import simple_vs_full as svf  # noqa: E402

TAUS_US = (0.2, 1.0)
XTS = (0.0, 0.014, 0.045)
STARTS = 5
CURVES = (("ramsey", "coh"), ("ramsey_xy", "coh"))
OUT = rc.OUT.parent / "offset_check"


def table(tau: float) -> dict:
    steps = int(round(tau / rc.STEP_US))
    fixed = {f"start {k * steps // STARTS}": {"period_us": tau, "offsets_steps": [k * steps // STARTS]}
             for k in range(STARTS)}
    return {**fixed, "uniform": {"period_us": tau, "offsets_steps": list(range(steps))}}


def job(zz: float, xt: float, tau: float, tls_rate: float) -> dict:
    shift = rc.detuning_shifts(workloads=dd.WORKLOADS)[0]
    tab = table(tau)
    res = svf.task(zz, xt, shift, tuple(tab), keep_curves=True, workloads=tab)
    out = {}
    for name in tab:
        f, zeta = res[name]["F"], res[name]["zeta"]
        t = f["t2_delays"]
        times = {"t1": f["t1_delays"], "t2": t, "echo": f["echo_delays"]}
        out[name] = {}
        for curve, key in CURVES:
            keep = np.tile(t > 0, 2) if curve.endswith("_xy") else t > 0
            shots = std.SHOTS_PER_CURVE // int(keep.sum())
            p_f = std.readout(curve, f[key] * np.exp(-0.5 * tls_rate * t), nst.SPAM)[keep]
            min_kl, params = std.fit_s(curve, tab["uniform"], zeta, times, p_f, keep, tls_rate, shots, nst.SPAM)
            power, _ = std.fitted_test(min_kl, int(keep.sum()), len(params), shots)
            out[name][curve] = {"power": power, "zeta_ratio": params["zeta_rad_us"] / zeta}
    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    _, tls_rate = rc.calibrate_density()
    began = time.time()
    keys = [(zz, xt, tau) for zz in rc.ZZ_KHZ for xt in XTS for tau in TAUS_US]
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as pool:
        results = dict(zip(keys, pool.map(job, *zip(*keys), [tls_rate] * len(keys))))
    rows = []
    print("S averaged uniformly over the neighbour's DD start; data with one fixed start (or uniform)")
    for key in keys:
        for name, r in results[key].items():
            rows.append({"zz_khz": key[0], "crosstalk": key[1], "tau_us": key[2], "data_start": name, **r})
            print(f"  ZZ={key[0]:5.1f} xt={key[1]:.3f} tau={key[2]:.1f} {name:9s} " + " | ".join(
                f"{c} P {r[c]['power']:.2f} ZZ x{r[c]['zeta_ratio']:.3f}" for c, _ in CURVES), flush=True)
    print(f"{time.time() - began:.0f} s on {os.cpu_count()} processes")
    (OUT / "result.json").write_text(json.dumps(rows, indent=1, default=float), encoding="utf-8")


if __name__ == "__main__":
    main()
