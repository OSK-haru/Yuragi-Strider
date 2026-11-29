"""Question 2(b), step 2: when the neighbour N starts and stops its DD, does the fitted simple model S fail the test?

The user M measures a Ramsey or echo curve (100 000 shots, the x and y readouts, ibm_kingston's readout errors) while
N switches its DD (XX, tau 0.2 us) on and off, and fits question 1's S to it: S with N running DD all the time,
its parameters ZZ, M's decay rate and N's T1 free (shots_to_distinguish.fit_s). Same test as question 1:
deviance goodness-of-fit, alpha 0.05, noncentral chi-square power.

The data ("truth") is built from F:
  C_off(t), C_on(t)   F's curves of M with N idle and with N running DD (simple_vs_full.task, first kick phase as
                      nonstationary_test.py). Their ratio is fitted as C_on / C_off = exp(lambda t),
                      lambda = i Delta - Gamma_x; Delta from the Ramsey phase slope, Gamma_x from each curve's own
                      ratio (the echo removes Delta only while it is constant over the sequence); the largest
                      |C_off exp(-Gamma_x t [+ i Delta t for Ramsey]) - C_on| is reported as "on_fit_err".
  slow, exact F mixture  N's DD on for half the shots and off for the rest, each shot unchanged over the curve:
                      0.5 (C_on + C_off) from F directly, with no construction (the reference for slow switching).
  switching           N's DD on for a random time with mean T_on, off with mean T_off (Poisson, as
                      q2b_dd_switching.py); M's coherence is C_off(t) times the exact telegraph average of
                      exp(int lambda dt) (the echo flips the sign of Delta in the second half).
  slow-switching check  for T_on, T_off >> the curve, the truth must equal the exact mixture
                      p_on C_on + p_off C_off of F's two curves; the largest difference is reported ("slow_check").
M's TLS rate (median, rc.calibrate_density) multiplies both truth and S, as in question 1.

Reported per case and pattern: power at 100 000 shots, fitted ZZ / device ZZ, fitted M decay / device rate.

Results 2026-11-26 (outputs/research/q2b_dd_switching/s_test.log; the first run dropped Delta from the echo truth,
fixed). The construction agrees with the exact F mixture for slow switching within its on_fit_err, but at xt 4.5 %
it underestimates the Ramsey power (0.385 vs exact 0.523), so intermediate-switching powers there are lower bounds
in spirit, not exact. Echo-fitted ZZ is meaningless (the echo cancels ZZ) and is not to be reported.

Run from the repo root:  python scripts/research/q2b_s_test.py
"""

from __future__ import annotations

import json
import math
import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy.linalg import expm

sys.path.insert(0, str(Path(__file__).resolve().parent))

import dd_spacing as dd  # noqa: E402
import nonstationary_test as ns  # noqa: E402
import rate_convergence as rc  # noqa: E402
import shots_to_distinguish as std  # noqa: E402
import simple_vs_full as svf  # noqa: E402

OUT = rc.OUT.parent / "q2b_s_test"
DD_NAME = f"DD XX tau {ns.TAU} us"
CASES = [(0.9, 0.014), (0.9, 0.045), (54.0, 0.0)]
PATTERNS = ([("always off", None, None), ("always on", None, None), ("slow, exact F mixture", None, None)]
            + [("symmetric", t, t) for t in (1.0, 10.0, 100.0, 1e3, 1e4, 1e6)]
            + [("shot-like", 5.0, 250.0), ("shot-like", 20.0, 250.0)])
CURVES = (("ramsey_xy", "coh", "t2_delays"), ("echo_xy", "echo", "echo_delays"))


def rate_of_ratio(t: np.ndarray, ratio: np.ndarray, echo: bool) -> complex:
    """lambda with ratio ~ exp(lambda t): least squares through the origin on log|ratio| and the unwrapped phase."""
    keep = t > 0
    tt = t[keep]
    decay = float(np.sum(tt * np.log(np.abs(ratio[keep]))) / np.sum(tt * tt))
    if echo:
        return complex(decay, 0.0)
    phase = np.unwrap(np.angle(ratio[keep]))
    return complex(decay, float(np.sum(tt * phase) / np.sum(tt * tt)))


def telegraph(lam: complex, t_on: float, t_off: float, t: float, echo: bool) -> complex:
    """<exp(int lambda(s) ds)>, lambda = lam while N's DD is on and 0 while off, stationary start."""
    k_up, k_down = 1.0 / t_off, 1.0 / t_on
    p_on = t_on / (t_on + t_off)

    def gen(l: complex) -> np.ndarray:
        return np.array([[-k_up, k_down], [k_up, -k_down + l]], dtype=complex)

    c = np.array([1.0 - p_on, p_on], dtype=complex)
    if echo:
        c = expm(gen(complex(lam.real, -lam.imag)) * (t / 2)) @ (expm(gen(lam) * (t / 2)) @ c)
    else:
        c = expm(gen(lam) * t) @ c
    return complex(c.sum())


def run_case(zz: float, xt: float, tls_rate: float) -> dict:
    workloads = {"idle": {}, DD_NAME: {"period_us": ns.TAU}}
    shift = rc.detuning_shifts(workloads=dd.WORKLOADS)[0]
    f = svf.task(zz, xt, shift, tuple(workloads), keep_curves=True, workloads=workloads)
    off, on, zeta = f["idle"]["F"], f[DD_NAME]["F"], f[DD_NAME]["zeta"]
    times = {"t1": on["t1_delays"], "t2": on["t2_delays"], "echo": on["echo_delays"]}
    out = {"zz_khz": zz, "xt": xt, "zz_device_khz": f[DD_NAME]["zz_mn_khz"], "curves": {}}
    # Delta is the Ramsey phase slope; it also acts in the echo while the DD switches mid-sequence (the echo
    # removes it only when it is constant over the sequence), so the echo's lambda = i Delta - its own Gamma_x.
    delta = rate_of_ratio(on["t2_delays"], on["coh"] / off["coh"], False).imag
    for curve, key, grid in CURVES:
        t = on[grid]
        echo = curve.startswith("echo")
        lam = rate_of_ratio(t, on[key] / off[key], echo)
        if echo:
            lam = complex(lam.real, delta)
        np.savez(OUT / f"F_zz{zz}_xt{xt}_{curve}.npz", t=t, off=off[key], on=on[key])
        on_fit_err = float(np.max(np.abs(off[key] * np.exp((lam.real if echo else lam) * t) - on[key])))
        keep = np.tile(t > 0, 2)
        points = int(keep.sum())
        shots = std.SHOTS_PER_CURVE // points
        tls = np.exp(-0.5 * tls_rate * t)
        rows = []
        for kind, t_on, t_off in PATTERNS:
            if kind == "always off":
                values, slow = off[key], math.nan
            elif kind == "always on":
                values, slow = on[key], math.nan
            elif kind == "slow, exact F mixture":
                values, slow = 0.5 * (on[key] + off[key]), math.nan
            else:
                factor = np.array([telegraph(lam, t_on, t_off, s, echo) for s in t])
                values = off[key] * factor
                p_on = t_on / (t_on + t_off)
                slow = (float(np.max(np.abs(values - (p_on * on[key] + (1 - p_on) * off[key]))))
                        if t_on >= 1e4 else math.nan)
            p_f = std.readout(curve, values * tls, ns.SPAM)[keep]
            min_kl, params = std.fit_s(curve, workloads[DD_NAME], zeta, times, p_f, keep, tls_rate, shots, ns.SPAM)
            power, _ = std.fitted_test(min_kl, points, len(params), shots)
            rows.append({"pattern": kind, "t_on_us": t_on, "t_off_us": t_off, "power": power,
                         "zeta_ratio": params["zeta_rad_us"] / zeta,
                         "decay_ratio": params["m_decay_rate"] / (1.0 / rc.TPHI_US + 0.5 * tls_rate),
                         "slow_check": slow})
        out["curves"][curve] = {"delta_khz": lam.imag / rc.TWO_PI * 1e3, "gamma_x_per_us": -lam.real,
                                "on_fit_err": on_fit_err, "points": points, "shots_per_point": shots, "rows": rows}
    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    _, tls_rate = rc.calibrate_density()
    with ProcessPoolExecutor(max_workers=len(CASES)) as pool:
        results = list(pool.map(run_case, *zip(*[(zz, xt, tls_rate) for zz, xt in CASES])))
    (OUT / "result.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"alpha {std.ALPHA}, {std.SHOTS_PER_CURVE} shots per curve, S = question 1's S with N running DD")
    for r in results:
        print(f"\n=== ZZ {r['zz_khz']} kHz (device {r['zz_device_khz']:.3f}), xt {r['xt'] * 100:.1f} %")
        for curve, c in r["curves"].items():
            print(f"  {curve}: Delta {c['delta_khz']:.3f} kHz, extra decay {c['gamma_x_per_us']:.2e}/us, "
                  f"on_fit_err {c['on_fit_err']:.1e}")
            for row in c["rows"]:
                on_off = "" if row["t_on_us"] is None else f"{row['t_on_us']:7.0f}/{row['t_off_us']:<7.0f}"
                slow = "" if math.isnan(row["slow_check"]) else f"  slow_check {row['slow_check']:.1e}"
                print(f"    {row['pattern']:10s} {on_off:15s} power {row['power']:.3f}  ZZ x{row['zeta_ratio']:.3f}"
                      f"  decay x{row['decay_ratio']:.3f}{slow}")


if __name__ == "__main__":
    main()
