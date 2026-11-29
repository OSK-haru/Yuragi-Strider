"""Step 2 without the test's own shortcuts: M's TLS move while the curve is measured, and the readout errs.

Why: step 2 (shots_to_distinguish.py, dd_spacing.py) treated the 100 000 shots of a curve as independent draws
from one fixed curve. Part B of rate_convergence.py says M's TLS rate moves over minutes, and a curve takes about
a minute; a test that assumes the rate fixed can reject S (or hide S's failure) for reasons that have nothing to
do with the neighbour. Both the data model and the user's readout were ideal in F, S and the test alike.

Fixed here (2026-11-23):
  timing   IBM runs a job shot-major: every circuit (here: every delay) once, then the next shot (IBM Quantum
           docs, "Repetition rate execution"). So each delay sees the same stretch of time, and a curve is the
           time average of the momentary curves over the measurement window. Each circuit takes its delay +
           the readout (2.28 us) + rep_delay (250 us): ibm_kingston's default_rep_delay and median
           readout_length (data/device_snapshots/ibm_kingston_2026-04-15). Window = shots per delay x sum over
           the curve's circuits.
  TLS      Part B's devices (rc.sample_tls at the calibrated density) and its two motions, "diffusive" and
           "telegraph" (same step rules, at 1 s resolution), plus "frozen" (no motion) as the control. The window
           starts at a random point of the motion (telegraph states random, drift relative to the start).
  readout  ibm_kingston's medians P(1|0) = 0.88 %, P(0|1) = 1.15 %, in the data and in S (the user calibrated
           them, as is routine).
Not changed: F itself (M's TLS still multiply F's curve), the tests, the fit. With the neighbour idle (N in |0>)
S's ZZ has nothing to act on, so its fitted ZZ there means nothing.

Conditions: ZZ 0.9 and 54 kHz; neighbour idle, and DD XX at tau 0.2 us with crosstalk 0, 1.4 %, 4.5 % (the first
kick phase of dd_spacing.py: the phases changed the fitted ZZ by under 1 % there); DEVICES devices.
Reported per condition and motion, over the devices: the fitted-S power at 100 000 shots (median, share >= 0.95),
fitted ZZ / device ZZ and fitted M decay / (1/T_phi + mean TLS rate / 2) (median and 5-95 %).

Run from the repo root:  python scripts/research/nonstationary_test.py [--quick]
"""

from __future__ import annotations

import json
import math
import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")   # one process per core: threaded BLAS would oversubscribe
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import dd_spacing as dd  # noqa: E402
import rate_convergence as rc  # noqa: E402
import shots_to_distinguish as std  # noqa: E402
import simple_vs_full as svf  # noqa: E402

REP_DELAY_US, READOUT_US = 250.0, 2.28          # ibm_kingston default_rep_delay, median readout_length
SPAM = (0.0087890625, 0.011474609375)            # ibm_kingston medians: P(read 1 | 0), P(read 0 | 1)
STEP_S = 1.0                                     # resolution of the TLS motion inside a window
DEVICES = 100
MOTIONS = ("frozen", "diffusive", "telegraph")
CURVES = (("ramsey", "coh"), ("ramsey_xy", "coh"))
TAU = 0.2
WORKLOADS = {"idle": {}, f"DD XX tau {TAU} us": {"period_us": TAU}}
OUT = rc.OUT.parent / "nonstationary_test"


def rates_over_window(device: int, motion: str, window_s: float, density: float) -> np.ndarray:
    """M's TLS rate (1/us) at each STEP_S of one measurement window on one device (Part B's rules)."""
    tls = rc.sample_tls(np.random.default_rng((rc.SEED, device, 0)), density)
    rng = np.random.default_rng((rc.SEED, device, 7))
    steps = max(1, int(math.ceil(window_s / STEP_S)))
    drift = np.zeros(len(tls["detuning_mhz"]))
    state = rng.choice([-1.0, 1.0], len(drift))
    sigma = 2.0 * rc.DIFFUSIVITY * math.sqrt(STEP_S / 3600.0)
    flip = 1.0 - np.exp(-tls["switch_per_min"] * STEP_S / 60.0)
    out = np.empty(steps)
    for k in range(steps):
        detuning = tls["detuning_mhz"] + drift
        if motion == "telegraph":
            detuning = detuning + 0.5 * tls["jump_mhz"] * state
        out[k] = rc.tls_rate(tls, detuning)
        if motion == "diffusive":
            drift += rng.normal(0.0, sigma, drift.shape)
        if motion == "telegraph":
            state[rng.random(len(state)) < flip] *= -1.0
    return out


def f_curves(zz: float, xt: float) -> dict:
    shift = rc.detuning_shifts(workloads=dd.WORKLOADS)[0]
    return svf.task(zz, xt, shift, tuple(WORKLOADS), keep_curves=True, workloads=WORKLOADS)


def fit_device(f: dict, zeta: float, name: str, motion: str, device: int, density: float) -> dict:
    t = f["t2_delays"]
    times = {"t1": f["t1_delays"], "t2": t, "echo": f["echo_delays"]}
    out = {}
    for curve, key in CURVES:
        keep = np.tile(t > 0, 2) if curve.endswith("_xy") else t > 0
        points = int(keep.sum())
        shots = std.SHOTS_PER_CURVE // points
        circuits = np.tile(t, 2)[keep] if curve.endswith("_xy") else t[keep]
        window_s = shots * float(np.sum(circuits + READOUT_US + REP_DELAY_US)) * 1e-6
        rates = rates_over_window(device, motion, window_s, density)
        if motion == "frozen":
            rates = rates[:1]
        mixture = np.mean(np.exp(-0.5 * np.outer(rates, t)), axis=0)       # shot-major: the same stretch per delay
        p_f = std.readout(curve, f[key] * mixture, SPAM)[keep]
        mean_rate = float(np.mean(rates))
        min_kl, params = std.fit_s(curve, WORKLOADS[name], zeta, times, p_f, keep, mean_rate, shots, SPAM)
        power, _ = std.fitted_test(min_kl, points, len(params), shots)
        out[curve] = {"power": power, "zeta_ratio": params["zeta_rad_us"] / zeta if zeta else math.nan,
                      "decay_ratio": params["m_decay_rate"] / (1.0 / rc.TPHI_US + 0.5 * mean_rate),
                      "window_s": window_s, "rate_spread": float(np.std(rates) / mean_rate)}
    return out


def main() -> None:
    quick = "--quick" in sys.argv
    OUT.mkdir(parents=True, exist_ok=True)
    density, _ = rc.calibrate_density()
    devices = 6 if quick else DEVICES
    conditions = [(zz, xt) for zz in rc.ZZ_KHZ for xt in ((0.0, 0.014) if quick else (0.0, 0.014, 0.045))]
    began = time.time()
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as pool:
        curves = dict(zip(conditions, pool.map(f_curves, *zip(*conditions))))
        cases = [(zz, xt, name) for zz, xt in conditions for name in WORKLOADS if xt == 0.0 or name != "idle"]
        jobs = {(case, motion, d): pool.submit(fit_device, curves[case[:2]][case[2]]["F"],
                                                curves[case[:2]][case[2]]["zeta"], case[2], motion, d, density)
                for case in cases for motion in MOTIONS for d in range(devices)}
        results = {key: j.result() for key, j in jobs.items()}
    rows = []
    print(f"fitted-S power at {std.SHOTS_PER_CURVE} shots, share of devices with power >= 0.95, fitted ZZ / device ZZ "
          f"and fitted M decay / device decay: median [5-95 %] over {devices} devices")
    for case in cases:
        for motion in MOTIONS:
            per = [results[(case, motion, d)] for d in range(devices)]
            row = {"zz_khz": case[0], "crosstalk": case[1], "workload": case[2], "motion": motion}
            text = []
            for curve, _ in CURVES:
                vals = {k: np.array([p[curve][k] for p in per]) for k in per[0][curve]}
                for k, v in vals.items():
                    row[f"{curve}_{k}"] = v.tolist()
                q = lambda v: f"{np.median(v):.3f} [{np.percentile(v, 5):.3f}-{np.percentile(v, 95):.3f}]"
                text.append(f"{curve} P {np.median(vals['power']):.2f} (>=.95: {np.mean(vals['power'] >= 0.95):.2f})"
                            f" ZZ x{q(vals['zeta_ratio'])} decay x{q(vals['decay_ratio'])}"
                            f" window {np.median(vals['window_s']):.0f} s spread {np.median(vals['rate_spread']):.3f}")
            rows.append(row)
            print(f"  ZZ={case[0]:5.1f} xt={case[1]:.3f} {case[2]:16s} {motion:9s} " + " | ".join(text), flush=True)
    print(f"{time.time() - began:.0f} s on {os.cpu_count()} processes")
    (OUT / ("quick.json" if quick else "result.json")).write_text(json.dumps(rows, indent=1, default=float),
                                                                  encoding="utf-8")


if __name__ == "__main__":
    main()
