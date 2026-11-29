"""Is step 2's statistics sound?  Monte Carlo check of the deviance test, and the AICc a user might use instead.

Step 2 (shots_to_distinguish.py) never drew data: the power came from the asymptotic noncentral chi-square with
lambda = 2 n min_S sum KL(p_F || p_S), and the null distribution of the deviance from Wilks' chi-square with
df = points - 3. Here the shots are drawn (binomial counts at every point), S is fitted to each data set by the
same Nelder-Mead fit (fit_s on the observed frequencies: 2 n KL(k/n || p_S) is the binomial deviance itself), and
  null       data drawn from the best-fitting S: does the deviance follow chi-square(df), rejecting ~ alpha?
  F          data drawn from F: is the rejection rate the predicted power?
  AICc       on the F data, the model with the lowest AICc among S (3 parameters), S with a free extra frequency
             shift of M ("S+shift", 4), and the saturated model (one probability per point): which would a user
             pick?  N = shots x points Bernoulli trials (the correction term is then tiny).
Conditions (2026-11-25): ramsey_xy, tau 0.2 us DD, the first kick phase of dd_spacing.py, M's median TLS rate,
ibm_kingston's readout errors, 100 000 shots per curve:
  A  ZZ 0.9 kHz, crosstalk 4.5 %   (the headline: predicted power ~ alpha)
  B  ZZ 54 kHz, crosstalk 1.4 %    (predicted power ~ 0.9: checks the noncentral approximation where it matters)

Run from the repo root:  python scripts/research/test_validity.py [--quick]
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

import dd_spacing as dd  # noqa: E402
import nonstationary_test as nst  # noqa: E402
import rate_convergence as rc  # noqa: E402
import shots_to_distinguish as std  # noqa: E402
import simple_vs_full as svf  # noqa: E402

CURVE = "ramsey_xy"
TAU = 0.2
CONDITIONS = {"A": (0.9, 0.045), "B": (54.0, 0.014)}
REPLICATES = 200
AICC_REPLICATES = 40                     # the S+shift fit is the costly part; its answer is sharp
OUT = rc.OUT.parent / "test_validity"


def setup(zz: float, xt: float, tls_rate: float) -> dict:
    """F's readout probabilities, the fit context, and the asymptotic prediction."""
    name, workload = "dd", {"period_us": TAU}
    shift = rc.detuning_shifts(workloads=dd.WORKLOADS)[0]
    r = svf.task(zz, xt, shift, (name,), keep_curves=True, workloads={name: workload})[name]
    f, zeta = r["F"], r["zeta"]
    t = f["t2_delays"]
    keep = np.tile(t > 0, 2)
    shots = std.SHOTS_PER_CURVE // int(keep.sum())
    times = {"t1": f["t1_delays"], "t2": t, "echo": f["echo_delays"]}
    tls = np.exp(-0.5 * tls_rate * t)
    p_f = std.readout(CURVE, f["coh"] * tls, nst.SPAM)[keep]
    ctx = {"workload": workload, "zeta": zeta, "times": times, "keep": keep, "tls_rate": tls_rate, "shots": shots,
           "t": t, "tls": tls}
    min_kl, params = std.fit_s(CURVE, workload, zeta, times, p_f, keep, tls_rate, shots, nst.SPAM)
    power, _ = std.fitted_test(min_kl, int(keep.sum()), 3, shots)
    p_s = s_probabilities(ctx, params["zeta_rad_us"], params["m_decay_rate"], params["n_t1_rate"], 0.0)
    return {"ctx": ctx, "p_f": p_f, "p_s": p_s, "lambda": 2 * shots * min_kl, "power": power,
            "df": int(keep.sum()) - 3, "fitted": params}


def s_probabilities(ctx: dict, zeta: float, decay: float, g: float, shift: float) -> np.ndarray:
    s = svf.simple_curves(zeta, ctx["workload"], ctx["t"], ctx["times"]["echo"], ctx["times"]["t1"],
                          dephase=decay, g=g)
    return std.readout(CURVE, s["coh"] * np.exp(1j * shift * ctx["t"]) * ctx["tls"], nst.SPAM)[ctx["keep"]]


def log_likelihood(k: np.ndarray, n: int, p: np.ndarray) -> float:
    return float(np.sum(k * np.log(p) + (n - k) * np.log1p(-p)))


def fit_shift(ctx: dict, freq: np.ndarray, start: dict) -> float:
    """Minimum 2 n KL(freq || S+shift), from S's fit and no extra shift."""
    n = ctx["shots"]

    def objective(x):
        p = s_probabilities(ctx, x[0], math.exp(x[1]), math.exp(x[2]), x[3])
        if np.any(p <= 0) or np.any(p >= 1):
            return math.inf
        return 2.0 * n * std.kl(freq, p)

    x0 = [start["zeta_rad_us"], math.log(start["m_decay_rate"]), math.log(start["n_t1_rate"]), 0.0]
    simplex = np.array([x0] + [list(np.array(x0) + np.eye(4)[i] * d)
                               for i, d in enumerate((0.05 * start["zeta_rad_us"], 0.05, 0.05, 1e-4))])
    return float(optimize.minimize(objective, x0, method="Nelder-Mead",
                                   options={"initial_simplex": simplex, "maxiter": 4000}).fun)


def replicate(cond: str, source: str, seed: int, prepared: dict) -> dict:
    ctx, p_true = prepared["ctx"], prepared["p_f" if source == "F" else "p_s"]
    n = ctx["shots"]
    rng = np.random.default_rng((rc.SEED, ord(cond), ("null", "F").index(source), seed))
    k = rng.binomial(n, p_true).astype(float)
    freq = np.clip(k / n, 1e-12, 1 - 1e-12)
    min_kl, params = std.fit_s(CURVE, ctx["workload"], ctx["zeta"], ctx["times"], freq, ctx["keep"],
                               ctx["tls_rate"], n, nst.SPAM)
    deviance = 2.0 * n * min_kl
    out = {"deviance": deviance, "zeta_ratio": params["zeta_rad_us"] / ctx["zeta"]}
    if source == "F" and seed < AICC_REPLICATES:
        points, trials = len(k), n * len(k)
        ll_sat = log_likelihood(k, n, freq)
        ll = {"S": ll_sat - deviance / 2, "S+shift": ll_sat - fit_shift(ctx, freq, params) / 2, "saturated": ll_sat}
        sizes = {"S": 3, "S+shift": 4, "saturated": points}
        out["aicc"] = {m: -2 * ll[m] + 2 * q + 2 * q * (q + 1) / (trials - q - 1) for m, q in sizes.items()}
    return out


def main() -> None:
    quick = "--quick" in sys.argv
    reps = 24 if quick else REPLICATES
    OUT.mkdir(parents=True, exist_ok=True)
    _, tls_rate = rc.calibrate_density()
    began = time.time()
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as pool:
        prepared = dict(zip(CONDITIONS, pool.map(setup, *zip(*CONDITIONS.values()),
                                                 [tls_rate] * len(CONDITIONS))))
        jobs = {(c, s, i): pool.submit(replicate, c, s, i, prepared[c])
                for c in CONDITIONS for s in ("null", "F") for i in range(reps)}
        res = {key: j.result() for key, j in jobs.items()}
    rows = {}
    for c, (zz, xt) in CONDITIONS.items():
        p = prepared[c]
        df, crit = p["df"], stats.chi2.ppf(1 - std.ALPHA, p["df"])
        print(f"{c}: ZZ {zz} kHz, crosstalk {xt}, df {df}, critical deviance {crit:.1f}; asymptotic lambda "
              f"{p['lambda']:.2f}, power {p['power']:.3f}")
        row = {"zz_khz": zz, "crosstalk": xt, "df": df, "lambda": p["lambda"], "power_asymptotic": p["power"]}
        for s in ("null", "F"):
            d = np.array([res[(c, s, i)]["deviance"] for i in range(reps)])
            expected = (stats.chi2(df) if s == "null" else stats.ncx2(df, max(p["lambda"], 1e-12)))
            ks = stats.kstest(d, expected.cdf)
            rate = float(np.mean(d > crit))
            se = math.sqrt(rate * (1 - rate) / reps) or math.sqrt(std.ALPHA * (1 - std.ALPHA) / reps)
            print(f"   data from {s:4s}: rejection rate {rate:.3f} +- {se:.3f} (expected "
                  f"{std.ALPHA if s == 'null' else p['power']:.3f}); deviance mean {d.mean():.1f} (expected "
                  f"{expected.mean():.1f}), KS p = {ks.pvalue:.2f}; fitted ZZ / device ZZ median "
                  f"{np.median([res[(c, s, i)]['zeta_ratio'] for i in range(reps)]):.3f}", flush=True)
            row[s] = {"rejection_rate": rate, "se": se, "deviance": d.tolist(), "ks_p": ks.pvalue}
        with_aicc = [res[(c, "F", i)] for i in range(reps) if "aicc" in res[(c, "F", i)]]
        picks = [min(r["aicc"], key=r["aicc"].get) for r in with_aicc]
        share = {m: picks.count(m) / len(picks) for m in ("S", "S+shift", "saturated")}
        gain = np.array([r["aicc"]["S"] - r["aicc"]["S+shift"] for r in with_aicc])
        print(f"   AICc on F data: chosen " + ", ".join(f"{m} {v:.3f}" for m, v in share.items())
              + f" over {len(picks)} replicates; AICc(S) - AICc(S+shift) median {np.median(gain):+.2f}", flush=True)
        row["aicc_choice"] = share
        rows[c] = row
    print(f"{time.time() - began:.0f} s on {os.cpu_count()} processes, {reps} replicates per case")
    (OUT / ("quick.json" if quick else "result.json")).write_text(json.dumps(rows, indent=1, default=float),
                                                                  encoding="utf-8")


if __name__ == "__main__":
    main()
