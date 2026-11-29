"""Question 1 redone with the likelihood-ratio test of Theorem 1 instead of the goodness-of-fit test.

Same data model as outputs/research/zz_sweep/sweep.json (test_validity.setup: ramsey_xy, N's DD tau 0.2 us, the first
kick phase, M's median TLS rate, ibm_kingston readout errors, 100 000 shots per curve spread over the delays).

Old test (sweep.json): S fitted (ZZ, M's decay rate, N's T1 rate); deviance goodness-of-fit, noncentral chi-square,
df = points - 3, noncentrality lambda_GOF = 2 n min_S KL(F || S).
New test (Theorem 1): S+ = S x c(t; omega0, Gamma) with c'' + Gamma c' + omega0^2 c = 0, c(0) = 1, c'(0) = 0 (C1's
continuum model, real c), Gamma = 1/T_phi,N + 1/(2 T1,N) KNOWN (device values, as in q1_node.py), omega0 >= 0 fitted.
H0: omega0 = 0 (S), H1: omega0 > 0. One-sided LRT; local noncentrality
  lambda_LRT = 2 n [min_S KL(F || S) - min_S+ KL(F || S+)],
power = Phi(sqrt(lambda_LRT) - z_{1-alpha}) (Codex T1: half chi-square(1) null mixture, critical 2.706 at alpha 0.05).
Also reported: lambda_res = 2 n min_S+ KL(F || S+), the misfit S+ leaves (F is not exactly S+: finite pulses, crosstalk
phase); if lambda_res is not small, S+ is misspecified and the LRT power is only indicative.

Result 2026-11-28 (outputs/research/zz_sweep/q1_lrt.log, q1_lrt.json): S+ fits F essentially exactly (lambda_res <= 0.03
everywhere) and the fitted R equals q1_node's predicted R (0.13-8.9). lambda_LRT = lambda_GOF (same noncentrality);
the power gain is only from df 61-1029 -> 1. Power at 100 000 shots per curve, GOF -> LRT:
  xt 1.4 %: R 0.14 0.050->0.055, 0.25 0.050->0.067, 0.44 0.052->0.111, 0.84 0.069->0.433, 1.24 0.120->0.918,
            2.29 0.625->1.000;  xt 4.5 %: R 0.43 0.052->0.109, 0.78 0.070->0.376, 1.37 0.302->0.975, >= 2.5 ~1.
  lambda/R^4 (per 100 000 shots): 5.42, 5.28, 4.80 (R 0.14-0.44, xt 1.4 %), 5.12 (R 0.43, xt 4.5 %), falling to 4.4-3.7
  near R ~ 1 and below 1 for R > 3: the R^-4 law of Theorem 1 holds in F, with the same constant for both crosstalk values.
  Shots per curve for LRT power 0.8 (lambda* = 6.18): 3.2e8 (R 0.14), 3.0e7 (0.25), 3.5e6 (0.44), 2.8e5 (0.84).
  Note: the sharp "visible above R ~ 1" seen with the GOF test at 100 000 shots is a property of that weak test and
  shot budget; detectability itself is smooth (R^-4 cost), the sharp point R = 1 is the oscillation / divisibility one.

Run from the repo root:  python scripts/research/q1_lrt.py
"""

from __future__ import annotations

import json
import math
import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy import optimize, stats

sys.path.insert(0, str(Path(__file__).resolve().parent))

import nonstationary_test as nst  # noqa: E402
import rate_convergence as rc  # noqa: E402
import shots_to_distinguish as std  # noqa: E402
import simple_vs_full as svf  # noqa: E402
import test_validity as tv  # noqa: E402

ALPHA = 0.05
Z = stats.norm.ppf(1 - ALPHA)
GAMMA = 1.0 / rc.TPHI_US + 0.5 / rc.T1_MEDIAN_US
OUT = rc.OUT.parent / "zz_sweep"


def c_factor(t: np.ndarray, w0: float) -> np.ndarray:
    d = complex(GAMMA ** 2 / 4.0 - w0 ** 2) ** 0.5
    if abs(d) < 1e-12:
        return np.exp(-GAMMA * t / 2) * (1 + GAMMA * t / 2)
    s1, s2 = -GAMMA / 2 + d, -GAMMA / 2 - d
    return np.real((-s2 * np.exp(s1 * t) + s1 * np.exp(s2 * t)) / (s1 - s2))


def probs(ctx: dict, zeta: float, decay: float, g: float, w0: float) -> np.ndarray:
    s = svf.simple_curves(zeta, ctx["workload"], ctx["t"], ctx["times"]["echo"], ctx["times"]["t1"],
                          dephase=decay, g=g)
    return std.readout(tv.CURVE, s["coh"] * c_factor(ctx["t"], w0) * ctx["tls"], nst.SPAM)[ctx["keep"]]


def fit_plus(ctx: dict, p_f: np.ndarray, start: dict, w0_guess: float) -> tuple[float, float]:
    n = ctx["shots"]

    def objective(x):
        p = probs(ctx, x[0], math.exp(x[1]), math.exp(x[2]), abs(x[3]))
        if np.any(p <= 0) or np.any(p >= 1):
            return math.inf
        return 2.0 * n * std.kl(p_f, p)

    best = None
    for w in (w0_guess, 0.5 * w0_guess, 2.0 * w0_guess):
        x0 = [start["zeta_rad_us"], math.log(start["m_decay_rate"]), math.log(start["n_t1_rate"]), w]
        simplex = np.array([x0] + [list(np.array(x0) + np.eye(4)[i] * d) for i, d in
                                   enumerate((0.05 * start["zeta_rad_us"] + 1e-6, 0.05, 0.05, 0.3 * w + 1e-6))])
        r = optimize.minimize(objective, x0, method="Nelder-Mead",
                              options={"initial_simplex": simplex, "maxiter": 6000, "xatol": 1e-10, "fatol": 1e-6})
        if best is None or r.fun < best.fun:
            best = r
    return float(best.fun), abs(float(best.x[3]))


def job(zz: float, xt: float, tls: float, w0_pred: float) -> dict:
    r = tv.setup(zz, xt, tls)
    ctx, p_f = r["ctx"], r["p_f"]
    lam_gof = r["lambda"]
    lam_res, w0_fit = fit_plus(ctx, p_f, r["fitted"], w0_pred)
    lam_lrt = max(lam_gof - lam_res, 0.0)
    return {"zz": zz, "xt": xt, "ratio_pred": w0_pred / (GAMMA / 2), "ratio_fit": w0_fit / (GAMMA / 2),
            "lambda_gof": lam_gof, "df_gof": r["df"], "power_gof": r["power"], "lambda_res": lam_res,
            "lambda_lrt": lam_lrt, "power_lrt": float(stats.norm.cdf(math.sqrt(lam_lrt) - Z)),
            "shots_per_point": ctx["shots"], "points": int(ctx["keep"].sum())}


def main() -> None:
    _, tls = rc.calibrate_density()
    node = {(r["zz_khz"], r["xt"]): abs(r["theta_full"]) / (2 * 0.2)
            for r in json.loads((OUT / "q1_node.json").read_text(encoding="utf-8"))}
    cases = [(z, x) for x in (0.014, 0.045) for z in (0.3, 1, 3, 10, 20, 54, 100)]
    t0 = time.time()
    with ProcessPoolExecutor(12) as p:
        rows = list(p.map(job, *zip(*cases), [tls] * len(cases), [node[c] for c in cases]))
    print(f"Gamma = {GAMMA:.4e}/us (known); alpha {ALPHA}; 100 000 shots per curve")
    print("  xt     ZZ[kHz]  R(pred)  R(fit) | GOF: lambda  df  power | LRT: lambda  power | S+ misfit lambda_res")
    for r in rows:
        print(f"  {r['xt']:.3f}  {r['zz']:6.1f}   {r['ratio_pred']:6.2f}  {r['ratio_fit']:6.2f} |"
              f" {r['lambda_gof']:9.2f} {r['df_gof']:3d} {r['power_gof']:6.3f} |"
              f" {r['lambda_lrt']:9.2f} {r['power_lrt']:6.3f} | {r['lambda_res']:9.2f}")
    (OUT / "q1_lrt.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    print(f"{time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
