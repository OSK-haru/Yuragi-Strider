"""Can an experiment tell the simple model S from the full pulse-level model F?  Step 2 of simple_vs_full.py.

Pre-registered (2026-11-19, the user's choices): significance level alpha = 0.05; a budget of 100 000 shots per
curve (one Ramsey, one echo or one T1 curve), spread evenly over the curve's delays. The conditions are the null
test's and the crosstalk sweep's (both ZZ values, crosstalk 0 and 0.16-20 %, every workload), each pulsed one at
the kick phases of rc.detuning_shifts() (median and range reported).

The experiment: M's T1 and T_phi as in Part A (M's relaxation = the median TLS rate, applied to both models); a
Ramsey or echo point is one shot of the x-basis readout, P(+x) = (1 + Re C) / 2 ("ramsey", "echo"), or, with the
shots split in half, of the x and the y basis, P(+y) = (1 + Im C) / 2 ("ramsey_xy", "echo_xy": a phase that one
quadrature reads as decay shows in the other); a T1 point is one shot of P(1).
The delay-0 point is fixed by the preparation in both models and carries no information, so it is left out and
the shots go to the other delays.

Two tests, both with F as the truth:
  known  S with the device values (ZZ from F's dressed energies, T_phi, N's T1, M's TLS rate) against F, both
         fully specified: the likelihood-ratio test is the most powerful one (Neyman-Pearson). Its log-ratio is a
         sum over many shots, so it is normal; mean and variance are exact sums over the delays.
  fitted a user who fits S's own parameters to the data (Ramsey and echo: ZZ, M's decay rate, N's T1; T1: M's
         rate) and asks whether S fits (deviance goodness-of-fit). With S fitted, the deviance is noncentral
         chi-square, df = delays - parameters, noncentrality = the minimum over S of 2 x shots x KL(F || S).
Reported: the power at 100 000 shots, and N* = the shots per curve at which the power reaches 1 - alpha
(error rates alpha both ways).

Run from the repo root:  python scripts/research/shots_to_distinguish.py [--quick]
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
from scipy import optimize, stats

sys.path.insert(0, str(Path(__file__).resolve().parent))

import rate_convergence as rc  # noqa: E402
import simple_vs_full as svf  # noqa: E402

ALPHA = 0.05
SHOTS_PER_CURVE = 100_000
OUT = rc.OUT.parent / "shots_to_distinguish"
Z = stats.norm.ppf(1 - ALPHA)


CURVES = (("ramsey", "coh", "t2"), ("ramsey_xy", "coh", "t2"), ("echo", "echo", "echo"),
          ("echo_xy", "echo", "echo"), ("t1", "p1", "t1"))


def readout(curve: str, values: np.ndarray, spam: tuple[float, float] | None = None) -> np.ndarray:
    """Readout probabilities of one curve's (already decayed) values, delay by delay (x then y for *_xy).

    The recorded outcome is "1" for T1 and "0" (the +x / +y state rotated onto |0>) for Ramsey and echo.
    ``spam`` = (P(read 1 | 0), P(read 0 | 1)) applies the assignment errors to that outcome."""
    if curve == "t1":
        p = values.real
    else:
        p = 0.5 * (1.0 + values.real)
        p = np.concatenate([p, 0.5 * (1.0 + values.imag)]) if curve.endswith("_xy") else p
    if spam is None:
        return p
    e10, e01 = spam
    return p * (1.0 - e01) + (1.0 - p) * e10 if curve == "t1" else p * (1.0 - e10) + (1.0 - p) * e01


def probabilities(curve: str, values: np.ndarray, times: np.ndarray, tls_rate: float) -> np.ndarray:
    decay = np.exp(-(1.0 if curve == "t1" else 0.5) * tls_rate * times)
    return readout(curve, values * decay)


def known_test(p_f: np.ndarray, p_s: np.ndarray, shots: int) -> tuple[float, float]:
    """Power of the alpha-level likelihood-ratio test at ``shots`` per point, and the total shots N* for power
    1 - alpha."""
    a, b = np.log(p_f / p_s), np.log((1 - p_f) / (1 - p_s))
    mean = {h: float(np.sum(p * a + (1 - p) * b)) for h, p in (("F", p_f), ("S", p_s))}
    sd = {h: math.sqrt(float(np.sum(p * (1 - p) * (a - b) ** 2))) for h, p in (("F", p_f), ("S", p_s))}
    gap = mean["F"] - mean["S"]
    if gap <= 0 or not (sd["F"] or sd["S"]):
        return ALPHA, math.inf
    cut = shots * mean["S"] + Z * math.sqrt(shots) * sd["S"]
    power = float(stats.norm.sf((cut - shots * mean["F"]) / (math.sqrt(shots) * sd["F"])))
    per_point = (Z * (sd["S"] + sd["F"]) / gap) ** 2
    return power, per_point * len(p_f)


def kl(p_f: np.ndarray, p_s: np.ndarray) -> float:
    return float(np.sum(p_f * np.log(p_f / p_s) + (1 - p_f) * np.log((1 - p_f) / (1 - p_s))))


def fitted_test(min_kl: float, points: int, parameters: int, shots: int) -> tuple[float, float]:
    """Power of the deviance goodness-of-fit test of the fitted S, and N* (total shots) for power 1 - alpha."""
    df = points - parameters
    crit = stats.chi2.ppf(1 - ALPHA, df)

    def power(n):
        return float(stats.ncx2.sf(crit, df, 2.0 * n * min_kl)) if min_kl > 0 else ALPHA

    if power(1e15) < 1 - ALPHA:
        return power(shots), math.inf
    per_point = optimize.brentq(lambda n: power(n) - (1 - ALPHA), 1e-6, 1e15, xtol=1e-6, rtol=1e-10)
    return power(shots), per_point * points


def fit_s(curve: str, workload: dict, zeta: float, times: dict, p_f: np.ndarray, keep: np.ndarray,
          tls_rate: float, shots: int, spam: tuple[float, float] | None = None) -> tuple[float, dict]:
    """Minimum KL(F || S) over S's own parameters, starting from the device values. The fit minimises the
    noncentrality 2 x shots x KL itself, so Nelder-Mead's default tolerances (1e-4) are in chi-square units."""
    if curve == "t1":
        def model(x):
            return readout(curve, np.exp(-math.exp(x[0]) * times["t1"]), spam)
        start = [math.log(tls_rate)]
        names = ("m_t1_rate",)
    else:
        def model(x):
            s = svf.simple_curves(x[0], workload, times["t2"], times["echo"], times["t1"],
                                  dephase=math.exp(x[1]), g=math.exp(x[2]))
            return readout(curve, s["coh" if curve.startswith("ramsey") else "echo"], spam)
        start = [zeta, math.log(1.0 / rc.TPHI_US + 0.5 * tls_rate), math.log(1.0 / rc.T1_MEDIAN_US)]
        names = ("zeta_rad_us", "m_decay_rate", "n_t1_rate")

    def objective(x):
        p_s = model(x)[keep]
        if np.any(p_s <= 0) or np.any(p_s >= 1):
            return math.inf
        return 2.0 * shots * kl(p_f, p_s)

    best = optimize.minimize(objective, start, method="Nelder-Mead")
    values = [math.exp(best.x[0])] if curve == "t1" else [best.x[0]] + [math.exp(v) for v in best.x[1:]]
    params = dict(zip(names, (float(v) for v in values)))
    return float(best.fun) / (2.0 * shots), params


def job(zz: float, xt: float, shift: float, names: tuple[str, ...], tls_rate: float,
        workloads: dict | None = None) -> dict:
    workloads = workloads or dict(rc.WORKLOADS)
    result = svf.task(zz, xt, shift, names, keep_curves=True, workloads=workloads)
    out = {}
    for name in names:
        r = result[name]
        f, s, zeta = r["F"], r["S"], r["zeta"]
        workload = workloads[name]
        times = {"t1": f["t1_delays"], "t2": f["t2_delays"], "echo": f["echo_delays"]}
        out[name] = {"zz_mn_khz": r["zz_mn_khz"]}
        for curve, key, grid in CURVES:
            t = times[grid]
            keep = np.tile(t > 0, 2) if curve.endswith("_xy") else t > 0
            p_f = probabilities(curve, f[key], t, tls_rate)[keep]
            p_s = probabilities(curve, s[key], t, tls_rate)[keep]
            if np.any(p_f <= 0) or np.any(p_f >= 1) or np.any(p_s <= 0) or np.any(p_s >= 1):
                raise RuntimeError("a readout probability reached 0 or 1 away from delay 0")
            shots = SHOTS_PER_CURVE // int(keep.sum())
            power_known, n_known = known_test(p_f, p_s, shots)
            min_kl, params = fit_s(curve, workload, zeta, times, p_f, keep, tls_rate, shots)
            power_fit, n_fit = fitted_test(min_kl, int(keep.sum()), len(params), shots)
            out[name][curve] = {"points": int(keep.sum()), "shots_per_point": shots,
                                "power_known": power_known, "n_star_known": n_known,
                                "power_fitted": power_fit, "n_star_fitted": n_fit,
                                "min_kl_per_shot": min_kl, "fitted": params}
    return out


def main() -> None:
    quick = "--quick" in sys.argv
    OUT.mkdir(parents=True, exist_ok=True)
    _, tls_rate = rc.calibrate_density()
    xts = (0.0, 0.02) if quick else (0.0, 0.0016, 0.005, 0.01, 0.02, 0.045, 0.1, 0.2)
    shifts = rc.detuning_shifts()
    pulsed = tuple(n for n, w in rc.WORKLOADS if "period_us" in w and not (quick and w["period_us"] == 1.0))
    still = tuple(n for n, w in rc.WORKLOADS if "period_us" not in w)
    began = time.time()
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as pool:
        jobs = {}
        for zz in rc.ZZ_KHZ:
            for xt in xts:
                if not xt:
                    jobs[(zz, xt, None)] = pool.submit(job, zz, xt, 0.0, still, tls_rate)
                for k, shift in enumerate(shifts):
                    jobs[(zz, xt, k)] = pool.submit(job, zz, xt, shift, pulsed, tls_rate)
        results = {key: j.result() for key, j in jobs.items()}
    rows = []
    print(f"alpha {ALPHA}, {SHOTS_PER_CURVE} shots per curve; power at that budget, median [min-max] over kick "
          f"phases; N* = shots per curve for power {1 - ALPHA}")
    for zz in rc.ZZ_KHZ:
        for xt in xts:
            for name in (still if not xt else ()) + pulsed:
                keys = [(zz, xt, None)] if name in still else [(zz, xt, k) for k in range(len(shifts))]
                per = [results[key][name] for key in keys]
                row = {"zz_khz": round(per[0]["zz_mn_khz"], 4), "crosstalk": xt, "workload": name,
                       "kick_phases": len(per)}
                text = []
                for curve, _, _ in CURVES:
                    c = [p[curve] for p in per]
                    for test in ("known", "fitted"):
                        power = [x[f"power_{test}"] for x in c]
                        n_star = [x[f"n_star_{test}"] for x in c]
                        row[f"{curve}_{test}_power_median"] = float(np.median(power))
                        row[f"{curve}_{test}_power_range"] = [float(min(power)), float(max(power))]
                        row[f"{curve}_{test}_n_star_median"] = float(np.median(n_star))
                        row[f"{curve}_{test}_n_star_range"] = [float(min(n_star)), float(max(n_star))]
                    row[f"{curve}_points"] = c[0]["points"]
                    row[f"{curve}_per_phase"] = c
                    text.append(f"{curve} known {row[f'{curve}_known_power_median']:.2f} "
                                f"(N* {row[f'{curve}_known_n_star_median']:.1e}) fitted "
                                f"{row[f'{curve}_fitted_power_median']:.2f} "
                                f"(N* {row[f'{curve}_fitted_n_star_median']:.1e})")
                rows.append(row)
                print(f"  ZZ={row['zz_khz']:7.3f} xt={xt:.4f} {name:24s} " + " | ".join(text), flush=True)
    print(f"{time.time() - began:.0f} s on {os.cpu_count()} processes")
    name = "quick.json" if quick else "result.json"
    (OUT / name).write_text(json.dumps(rows, indent=1, default=float), encoding="utf-8")
    print("written", OUT / name)


if __name__ == "__main__":
    main()
