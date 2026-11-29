"""Which part of a neighbour's effect does a goodness-of-fit test of a fitted independence model actually see?

Known statistics (lit log 137-138): with a fitted model family S, the deviance GOF test is noncentral chi-square with
noncentrality lambda = 2 n min_{s in S} KL(F || s); it sees only the part of the truth F that S's parameters cannot
absorb. Here: a minimal, mechanism-free version, to check the conjectured classification
  mean shift          -> absorbed exactly by a frequency parameter          -> invisible
  fast zero-mean      -> looks exponential, absorbed by a decay parameter   -> residual ~ (tau_c / T)^2
  slow zero-mean      -> non-exponential decay shape                       -> visible (order 1)
by comparing the GOF noncentrality with the presence-detection KL of the SAME experiment.

Experiment: M Ramsey, K delays in (0, T], shots split between x and y readout, P(+x) = (1 + Re C)/2,
P(+y) = (1 + Im C)/2, white background dephasing of M (rate g0). Truth F: M sees c a(t), a = m + s(t),
s = symmetric telegraph +-sigma with flip rate g each way (correlation time tau_c = 1/(2g)), stationary start.
  C_F(t) = e^{-g0 t} e^{-i c m t} <e^{-i c int s}>  (exact, 2x2 matrix exponential).
S (independence / Markov model, 2 free parameters): C_S(t) = e^{-i w t} e^{-G t}, w and G fitted.
S0 (no neighbour): C_0(t) = e^{-g0 t}.
Reported per shot (averaged over points and bases):
  KL_presence = KL(F || S0)            (what this experiment could use to tell "neighbour there")
  KL_gof      = min_S KL(F || S)       (what the GOF test sees: lambda = 2 n K KL_gof)
  R = KL_gof / KL_presence             (fraction of the neighbour's signal visible to the GOF test)
Result 2026-11-29 (outputs/research/gof_absorption/run.log; T = 100 us, K = 32, background T_phi = 300 us):
  mean only: KL_gof = 0 to machine precision (fitted w = c m exactly) at every strength: R = 0, invisible.
  zero-mean telegraph: R nearly independent of c (c sigma T = 0.2 and 0.5 differ by up to 5.3 % over the 21 points,
    Codex TJ; "~2 %" was wrong), the leading-order value being a geometric quantity (Codex TJ-1: R -> sin^2 of the
    angle between the change and S's tangent space); fast fluctuation R ~ (tau_c/T)^1.93 (4.5e-5 at tau_c/T = 0.003); R rises through tau_c ~ T and
    saturates at R ~ 0.12 for quasi-static noise: even the slow, non-exponential case shows only ~1/9 of the
    presence information to the GOF test (the Gaussian-shaped decay is partly absorbed by the exponential).
  mean + fluctuation: KL_gof is set by the fluctuation alone (mean adds nothing; slightly lowers it), while
    KL_presence is dominated by the mean (5.9e-2 vs 1e-4..1e-3).
  design dependence (inline check, c sigma T = 0.2): T = 30/100/300 us, K = 16/64 -> saturated R 0.106-0.147,
    R(tau_c/T = 1) 0.083-0.117, R(tau_c/T = 0.01) 3e-4..9e-4. Hand estimate: Gaussian t^2 fitted by a t on [0, T]
    with flat weights leaves 1/16 of the signal; Fisher weights from the background raise it to ~0.1.
  Caveat: S here is a minimal 2-parameter family (frequency + exponential decay). Q1's S also models N's telegraph
    (rate g, DD flips), so fluctuations of that type are inside its span; the principle (only the part outside S's
    tangent space is visible) carries over, the numbers do not. Steerable / entangling neighbours are not modelled.

Run: python scripts/research/gof_absorption.py
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from scipy import optimize
from scipy.linalg import expm

T = 100.0          # us, longest delay
K = 32             # delays
G0 = 1 / 300.0     # background white dephasing of M (1/us)
TIMES = np.linspace(T / K, T, K)
OUT = Path(__file__).resolve().parents[2] / "outputs" / "research" / "gof_absorption"


def telegraph_char(c_sigma: float, g: float, times: np.ndarray) -> np.ndarray:
    """<exp(-i c int_0^t s)> for s = +-sigma symmetric telegraph, flip rate g, stationary start."""
    gen = np.array([[-g - 1j * c_sigma, g], [g, -g + 1j * c_sigma]])
    out = []
    for t in times:
        out.append(0.5 * np.ones(2) @ expm(gen * t) @ np.ones(2))
    return np.array(out)


def bern_kl(p: np.ndarray, q: np.ndarray) -> np.ndarray:
    return p * np.log(p / q) + (1 - p) * np.log((1 - p) / (1 - q))


def kl_per_shot(c_true: np.ndarray, c_model: np.ndarray) -> float:
    px, py = (1 + c_true.real) / 2, (1 + c_true.imag) / 2
    qx, qy = (1 + c_model.real) / 2, (1 + c_model.imag) / 2
    if np.any(qx <= 0) or np.any(qx >= 1) or np.any(qy <= 0) or np.any(qy >= 1):
        return math.inf
    return float(np.mean(0.5 * (bern_kl(px, qx) + bern_kl(py, qy))))


def truth(c: float, m: float, sigma: float, g: float) -> np.ndarray:
    base = np.exp(-G0 * TIMES) * np.exp(-1j * c * m * TIMES)
    if sigma == 0:
        return base
    return base * telegraph_char(c * sigma, g, TIMES)


def fit_s(c_true: np.ndarray) -> tuple[float, float, float]:
    """min over (w, G) of KL(F || S); several starts (the Ramsey phase can wrap)."""
    phase = np.unwrap(np.angle(c_true))
    w0 = -np.polyfit(TIMES, phase, 1)[0]
    mag = np.clip(np.abs(c_true), 1e-12, None)
    g_start = max(-np.polyfit(TIMES, np.log(mag), 1)[0], 1e-6)
    best = (math.inf, w0, g_start)
    for gs in (g_start, G0, 2 * g_start):
        def obj(x):
            return kl_per_shot(c_true, np.exp(-1j * x[0] * TIMES - math.exp(x[1]) * TIMES))
        r = optimize.minimize(obj, [w0, math.log(gs)], method="Nelder-Mead",
                              options={"xatol": 1e-10, "fatol": 1e-16, "maxiter": 4000})
        if r.fun < best[0]:
            best = (float(r.fun), float(r.x[0]), float(math.exp(r.x[1])))
    return best


def row(c: float, m: float, sigma: float, g: float) -> dict:
    f = truth(c, m, sigma, g)
    kp = kl_per_shot(f, np.exp(-G0 * TIMES))
    kg, w, gfit = fit_s(f)
    return {"kl_presence": kp, "kl_gof": kg, "R": kg / kp if kp > 0 else float("nan"), "w": w, "G": gfit}


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    lines = [f"M Ramsey (x,y), T = {T} us, K = {K}, background T_phi = {1 / G0:.0f} us;"
             " R = KL_gof / KL_presence (fraction of the neighbour's signal the GOF test sees)"]
    # (1) mean shift only
    for cm in (0.002, 0.01, 0.05):
        r = row(1.0, cm, 0.0, 1.0)
        lines.append(f"mean only, c m = {cm} rad/us: KL_presence {r['kl_presence']:.3e}, KL_gof {r['kl_gof']:.2e},"
                     f" R {r['R']:.1e}, fitted w {r['w']:.5f}")
    # (2) zero-mean telegraph, sweep the correlation time, two coupling strengths
    for cs in (0.002, 0.005):
        lines.append(f"\nzero-mean telegraph, c sigma = {cs} rad/us (c sigma T = {cs * T:.2f}):")
        lines.append("   tau_c/T     KL_presence   KL_gof      R          fitted G - G0 [1/us]")
        rows = []
        for tc_over_t in np.geomspace(0.003, 30, 21):
            g = 1 / (2 * tc_over_t * T)
            r = row(1.0, 0.0, cs, g)
            rows.append((tc_over_t, r["R"]))
            lines.append(f"  {tc_over_t:8.4f}   {r['kl_presence']:.3e}   {r['kl_gof']:.3e}   {r['R']:.3e}"
                         f"   {r['G'] - G0:.3e}")
        rows = np.array(rows)
        fast = rows[rows[:, 0] < 0.03]
        slope = np.polyfit(np.log(fast[:, 0]), np.log(fast[:, 1]), 1)[0]
        lines.append(f"  slope d log R / d log (tau_c/T), tau_c/T < 0.03: {slope:.3f}; max R {rows[:, 1].max():.3f}"
                     f" at tau_c/T = {rows[np.argmax(rows[:, 1]), 0]:.3g}")
    # (3) mean + fluctuation together
    lines.append("\nmean + fluctuation (c m = 0.01, c sigma = 0.005):")
    for tc_over_t in (0.01, 0.3, 10):
        r_both = row(1.0, 0.01, 0.005, 1 / (2 * tc_over_t * T))
        r_fl = row(1.0, 0.0, 0.005, 1 / (2 * tc_over_t * T))
        lines.append(f"  tau_c/T {tc_over_t}: KL_gof both {r_both['kl_gof']:.3e} vs fluctuation alone"
                     f" {r_fl['kl_gof']:.3e}; KL_presence both {r_both['kl_presence']:.3e}")
    text = "\n".join(lines)
    print(text)
    (OUT / "run.log").write_text(text + "\n", encoding="utf-8")
