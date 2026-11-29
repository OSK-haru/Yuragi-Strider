"""Question 2(b): the neighbour N starts and stops its DD. How do my qubit M's T2* (Ramsey) and T2E (echo) change?

Picture (decided 2026-11-26): while N runs DD, M's frequency is shifted by Delta; while N rests, it is not. N
switching its DD on and off is then telegraph noise on M's frequency with the two levels 0 and Delta.

  Delta = zeta/2 + d
    zeta/2  N's DD flips it every tau = 0.2 us, so N sits in |1> half the time and M's frequency moves by the mean
            ZZ shift. N rests in |0> when its DD is off (premise: idle after reset).
    d       the AC Stark drift N's pulses leave on M through drive crosstalk, from the full pulse model F
            (stark_check.py, ZZ 0.9 kHz, xt 4.5 %, an X every 1 us: 7.372e-4 rad/us; DD at tau 0.2 us is 5 X per
            us). It scales as xt^2 (stark_check.py: hand estimate = F within 1-7 % at ZZ 0.9 kHz), which gives xt 1.4 %.
            Check: Delta = zeta_fit / 2 with S's fitted ZZ of nonstationary_test.py (x2.285 and x1.136 at
            ZZ 0.9 kHz) -> 1.03 and 0.51 kHz, the same as below.
  At ZZ 54 kHz only xt = 0 is used: with crosstalk N's DD also entangles M and N (the cross-resonance beat of
  question 1), which is more than a frequency shift.

Switching: N's DD is on for a random time with mean T_on, then off for a random time with mean T_off (Poisson
switching, the simplest model with only these two time scales). M's experiment starts at a random point of that
pattern (N's state drawn from its long-run share). Exact two-state calculation, no Gaussian approximation; the
symmetric case is the one checked against Galperin et al., PRL 96, 097009 (2006), Eq. (6) in q3_mechanisms.py.

M's own decay: ibm_kingston medians T1 283 us, T2 144 us (rate_convergence.py), taken as exp(-t / 144 us) for
both Ramsey and echo (Markov baseline).

T2 is FITTED (decided 2026-11-26): A exp(-t/T2) by least squares on question 1's delay grids (rate_convergence.py:
Ramsey 33 delays, echo 17 delays, both 0-640 us). Reported with the worst |curve - fit| ("misfit"), because the
curve need not be exponential: with slow switching the Ramsey curve is a two-frequency beat, and its fitted T2 is
then not a decay time. The first 1/e time is kept in result.json for comparison.

Run from the repo root:  python scripts/research/q2b_dd_switching.py
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
from scipy.linalg import expm
from scipy.optimize import curve_fit

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs" / "research" / "q2b_dd_switching"

T2_BASE_US = 144.0
TAU_US = 0.2
D_XT045_RAD_PER_US = 7.372e-4 / 1.0 * (1.0 / TAU_US)      # F's drift per (X per us) x (X per us at tau 0.2 us)
TWO_PI = 2.0 * math.pi
RAMSEY_DELAYS = np.linspace(0.0, 640.0, 33)                 # rate_convergence.T2_DELAYS
ECHO_DELAYS = np.linspace(0.0, 640.0, 17)                   # rate_convergence.ECHO_DELAYS


def stark_drift_khz(xt: float) -> float:
    return D_XT045_RAD_PER_US * (xt / 0.045) ** 2 / TWO_PI * 1e3


CASES = [  # (label, ZZ kHz, crosstalk)
    ("ZZ 0.9 kHz, xt 1.4 %", 0.9, 0.014),
    ("ZZ 0.9 kHz, xt 4.5 %", 0.9, 0.045),
    ("ZZ 54 kHz, xt 0", 54.0, 0.0),
]
SYMMETRIC_US = (1.0, 10.0, 100.0, 1e3, 1e4, 1e6)            # T_on = T_off
SHOT_LIKE = [(5.0, 250.0), (20.0, 250.0)]                   # DD in N's idle windows, off over its rep delay (250 us)


def coherence(delta: float, t_on: float, t_off: float, t: float, echo: bool) -> float:
    """|<exp(i phi(t))>| times M's own decay; M's frequency is delta (rad/us) while N's DD is on, 0 while off."""
    k_up, k_down = 1.0 / t_off, 1.0 / t_on                  # off -> on, on -> off
    p_on = t_on / (t_on + t_off)

    def gen(sign: float) -> np.ndarray:                      # columns: (off, on)
        return np.array([[-k_up, k_down], [k_up, -k_down + 1j * sign * delta]])

    c = np.array([1.0 - p_on, p_on], dtype=complex)
    if echo:
        c = expm(gen(-1.0) * (t / 2)) @ (expm(gen(+1.0) * (t / 2)) @ c)
    else:
        c = expm(gen(+1.0) * t) @ c
    return abs(c.sum()) * math.exp(-t / T2_BASE_US)


def one_over_e(delta: float, t_on: float, t_off: float, echo: bool) -> float:
    target = math.exp(-1.0)
    grid = np.linspace(0.0, 2.0 * T2_BASE_US, 801)          # M's own decay guarantees a crossing before 144 us
    prev = 0.0
    for t in grid[1:]:
        if coherence(delta, t_on, t_off, t, echo) <= target:
            lo, hi = prev, t
            for _ in range(60):
                mid = 0.5 * (lo + hi)
                if coherence(delta, t_on, t_off, mid, echo) <= target:
                    hi = mid
                else:
                    lo = mid
            return hi
        prev = t
    raise RuntimeError("no 1/e crossing")


def fitted_t2(delta: float, t_on: float, t_off: float, echo: bool) -> tuple[float, float, float]:
    """(T2, amplitude A, worst |curve - fit|) of A exp(-t/T2) fitted to the curve on question 1's delays."""
    delays = ECHO_DELAYS if echo else RAMSEY_DELAYS
    curve = np.array([coherence(delta, t_on, t_off, t, echo) for t in delays])
    model = lambda t, a, t2: a * np.exp(-t / t2)
    (a, t2), _ = curve_fit(model, delays, curve, p0=(1.0, T2_BASE_US), bounds=([0.0, 1.0], [2.0, 1e5]))
    return float(t2), float(a), float(np.max(np.abs(curve - model(delays, a, t2))))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    result = []
    for label, zz, xt in CASES:
        delta_khz = zz / 2.0 + stark_drift_khz(xt)
        delta = TWO_PI * delta_khz * 1e-3
        rows = []
        patterns = [("symmetric", t, t) for t in SYMMETRIC_US] + [("shot-like", a, b) for a, b in SHOT_LIKE]
        for kind, t_on, t_off in patterns:
            row = {"pattern": kind, "t_on_us": t_on, "t_off_us": t_off}
            for key, echo in (("T2star", False), ("T2echo", True)):
                t2, amp, misfit = fitted_t2(delta, t_on, t_off, echo)
                row.update({f"{key}_fit_us": t2, f"{key}_ratio": t2 / T2_BASE_US, f"{key}_amplitude": amp,
                            f"{key}_misfit": misfit, f"{key}_one_over_e_us": one_over_e(delta, t_on, t_off, echo)})
            rows.append(row)
        result.append({"case": label, "zz_khz": zz, "xt": xt, "stark_drift_khz": stark_drift_khz(xt),
                       "delta_khz": delta_khz, "rows": rows})
    (OUT / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")

    print(f"M's own T2 = {T2_BASE_US} us; fitted T2 / {T2_BASE_US} us, misfit = worst |curve - fit|")
    for r in result:
        print(f"\n=== {r['case']}: Delta = zeta/2 {r['zz_khz'] / 2:.3f} + Stark {r['stark_drift_khz']:.3f}"
              f" = {r['delta_khz']:.3f} kHz")
        print("  pattern    T_on[us]  T_off[us]   T2* fit[us] (ratio, misfit)     T2E fit[us] (ratio, misfit)")
        for row in r["rows"]:
            print(f"  {row['pattern']:9s} {row['t_on_us']:9.0f} {row['t_off_us']:9.0f}"
                  f"   {row['T2star_fit_us']:7.1f} ({row['T2star_ratio']:.3f}, {row['T2star_misfit']:.3f})"
                  f"   {row['T2echo_fit_us']:7.1f} ({row['T2echo_ratio']:.3f}, {row['T2echo_misfit']:.3f})")


if __name__ == "__main__":
    main()
