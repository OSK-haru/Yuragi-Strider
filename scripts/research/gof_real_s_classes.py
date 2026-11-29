"""With Q1's real S: which class of neighbour effect does the goodness-of-fit test actually see?

Conjecture checked (Claude's 直感, 2026-11-29): Q1's S already models the neighbour as a classical, non-steerable
two-state source (ZZ zeta, N's T1 rate g, DD flips) plus M's exponential dephasing, so after fitting it absorbs
classical neighbour effects and the GOF test should see mainly back-action / entanglement (a steerable neighbour).

Engine: Q1's own S (simple_vs_full.simple_curves) and fit (shots_to_distinguish.fit_s, ramsey_xy readout, no SPAM),
same 40 ns grid, DD period, start offsets and delays. The truth is a small linear system on the same grid:
X = <0_M| rho |1_M>, an operator on N (2x2, vectorised), dX/dt = i zeta X n_N (+ i delta X: M frequency shift)
+ D_N(X) (N's T1 rate g, optional N pure dephasing); M's coherence = Tr X times M's own dephasing at readout.
N's pulse (DD, every period): X -> U_0 X U_1^dag with U_m = Rx(pi + s_m) (half step idle, pulse, half step idle,
as in S).  Classes of truth (all with the device zeta, g):
  V0  S itself (U_0 = U_1 = Rx(pi))                                      -> sanity: KL_gof = KL_known = 0
  V1  M frequency shift delta (a mean, e.g. a Stark shift)               -> classical, non-steerable
  V2  N's flip fails at random with probability p = sin^2(theta/4), independent of M (classical, non-steerable;
      the same flip error as V3 without the back-action)
  V3  N's rotation depends on M: U_0 = Rx(pi - theta/2), U_1 = Rx(pi + theta/2) (steerable / entangling; the
      unintended cross-resonance of Q1's condition B)
  V4  a second, independent slow classical fluctuator on M (+-sigma telegraph, correlation time tau_f), not of
      S's type (classical, non-steerable)
Reported (sums over the curve's points, per shot per point pair):
  KL_known = KL(F || S at the device values)     (most powerful test that S with the right values is wrong)
  KL_gof   = min over S's parameters KL(F || S)  (what the fitted GOF test sees; lambda = 2 n KL_gof)
  R = KL_gof / KL_known, and the GOF power at 100 000 shots per curve (Q1's budget).
Result 2026-11-29 (outputs/research/gof_real_s_classes/run.log; ZZ 0.9 and 54 kHz, DD 0.2 us, 1e5 shots/curve):
  V0 sanity: KL_known ~ 1e-15, KL_gof ~ 1e-11 (fit tolerance) -> engine reproduces S exactly.
  V1 mean shift: fully absorbed (zeta_fit = zeta + 2 delta: 1.4, 3.0), R 2e-11..4e-5, power = alpha.
  V2 classical flip failure (same flip error as V3, no back-action): the effect itself is negligible under DD
     (KL_known <= 6.5e-5) and absorbed; power = alpha.
  V3 steerable (+-theta/2 conditional rotation of N): R = 0.17-0.21 for theta 1e-4 .. 0.1 and both ZZ (0.12-0.14
     with N dephasing) — a fixed fraction that does not vanish at weak steering; GOF power at 1e5 shots 0.05
     (theta 1e-4, 3e-4), 0.35 (1e-3), 1.0 (>= 0.02). Multi-start fits (v3 check, scratchpad) agree with the
     single fit (theta 1e-4: 5.36e-7 vs 5.38e-7; 0.02: 0.709 vs 0.714); the odd zeta_fit values (up to 89x,
     -16x) only mean S cannot follow the beat.
  V4 independent classical fluctuator (not of S's type, non-steerable): fast (5 us) mostly absorbed R 1.5e-3
     (ZZ 0.9) / 5.5e-3 (54); slow R 0.09-0.24, power up to 0.84 (ZZ 0.9, tau 2000 us) and 1.0 (ZZ 54).
  => the conjecture "the GOF test sees only steerable neighbours" is FALSE as stated: in these examples it sees
     the steerable case AND slow classical effects of a type S does not contain (R ~ 0.1-0.2); it misses means
     and fast classical effects.
  Codex TJ corrections (outputs/research/codex_checks/TJ/report.md): steerable is NOT always outside S (a
     CNOT-type neighbour gives M the channel (rho + Z rho Z)/2, representable by a classical random phase), so
     the right criterion is rank[B, v] > rank B for the fixed experiment, not classical vs quantum; R ~ 0.2 is
     the geometry of this v and S, not a back-action constant; V2 vs V3 is not a fair comparison (failure
     probability starts at second order in the angle, the conditional rotation at first); the V2 rows with
     R = 70 and 1.8 (and V0's R) are below the minimiser's precision and meaningless (0 <= R <= 1); V1 is strong
     numerical absorption (zeta_fit/zeta 3.051 vs 3.000 at 54 kHz), not proof of exact closure.

Run: python scripts/research/gof_real_s_classes.py
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import rate_convergence as rc  # noqa: E402
import shots_to_distinguish as std  # noqa: E402
import simple_vs_full as svf  # noqa: E402

CURVE = "ramsey_xy"
PERIOD = 0.2                                   # us, N's DD period (Q1's tau)
WORKLOAD = {"period_us": PERIOD}
G = 1.0 / rc.T1_MEDIAN_US                      # N's T1 rate, device value
DEPHASE = 1.0 / rc.TPHI_US                     # M's dephasing, device value (as S's default)
OUT = Path(__file__).resolve().parents[2] / "outputs" / "research" / "gof_real_s_classes"

N_OP = np.diag([0.0, 1.0]).astype(complex)
LOWER = np.array([[0.0, 1.0], [0.0, 0.0]], dtype=complex)


def rx(angle: float) -> np.ndarray:
    c, s = math.cos(angle / 2), math.sin(angle / 2)
    return np.array([[c, -1j * s], [-1j * s, c]])


def superop_left_right(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Matrix of X -> a X b on column-stacked vec(X)."""
    return np.kron(b.T, a)


class TruthChain:
    """Same interface as svf.SimpleChain (step, pulse, advance, periods) for rc.evolve."""

    def __init__(self, zeta: float, delta: float = 0.0, s0: float = 0.0, s1: float = 0.0, flip_fail: float = 0.0,
                 n_dephase: float = 0.0, fluct: tuple[float, float] | None = None):
        eye = np.eye(2, dtype=complex)
        gen = 1j * zeta * superop_left_right(eye, N_OP) + 1j * delta * np.eye(4)
        gen += G * superop_left_right(LOWER, LOWER.conj().T)
        ndn = LOWER.conj().T @ LOWER
        gen -= 0.5 * G * (superop_left_right(ndn, eye) + superop_left_right(eye, ndn))
        if n_dephase:                                       # D[sqrt(n_dephase/2) Z_N]
            z = np.diag([1.0, -1.0]).astype(complex)
            gen += 0.5 * n_dephase * (superop_left_right(z, z) - np.eye(4))
        if flip_fail:                                        # classical: flip with prob 1-p, N dephased by the pulse
            swap = superop_left_right(rx(math.pi), rx(math.pi).conj().T)
            keep = np.eye(4)
            diag_proj = np.diag([1.0, 0.0, 0.0, 1.0]).astype(complex)  # keep only X00, X11
            kick = ((1 - flip_fail) * swap + flip_fail * keep) @ diag_proj
        else:
            kick = superop_left_right(rx(math.pi + s0), rx(math.pi + s1).conj().T)
        if fluct is not None:                               # independent +-sigma telegraph on M, flip rate gf
            sigma, gf = fluct
            k4 = gen.shape[0]
            big = np.zeros((2 * k4, 2 * k4), dtype=complex)
            for f, sign in enumerate((1.0, -1.0)):
                sl = slice(f * k4, (f + 1) * k4)
                big[sl, sl] = gen + 1j * sign * sigma * np.eye(k4) - gf * np.eye(k4)
            big[0:k4, k4:] += gf * np.eye(k4)
            big[k4:, 0:k4] += gf * np.eye(k4)
            gen = big
            kick = np.kron(np.eye(2), kick)
        self.dim = gen.shape[0]
        w, v = np.linalg.eig(gen)
        vinv = np.linalg.inv(v)

        def idle(tau):
            return (v * np.exp(w * tau)) @ vinv

        half = idle(rc.STEP_US / 2)
        self.step = idle(rc.STEP_US)
        self.pulse = half @ kick @ half
        self._powers = rc.Chain._binary_powers(self.step)
        self._period_powers: dict[int, list[np.ndarray]] = {}
        self.fluct = fluct is not None

    _apply = staticmethod(rc.Chain._apply)
    _binary_powers = staticmethod(rc.Chain._binary_powers)
    advance = rc.Chain.advance
    periods = rc.Chain.periods

    def start(self) -> np.ndarray:
        x = np.zeros(4, dtype=complex)
        x[0] = 1.0                                           # N in |0>, M |+> coherence normalised to 1
        if self.fluct:
            return np.concatenate([0.5 * x, 0.5 * x])        # stationary fluctuator start
        return x

    def coherence(self, vec: np.ndarray) -> complex:
        if self.fluct:
            vec = vec[:4] + vec[4:]
        return complex(vec[0] + vec[3])                      # Tr X


def truth_curve(chain: TruthChain, t2: np.ndarray) -> np.ndarray:
    period = int(round(PERIOD / rc.STEP_US))
    offsets = [int(round(k * PERIOD / rc.STEP_US / rc.OFFSETS)) for k in range(rc.OFFSETS)]
    steps = [int(round(t / rc.STEP_US)) for t in t2]
    coh = np.zeros(len(steps), dtype=complex)
    for off in offsets:
        v, t = chain.start(), 0
        for i, s in enumerate(steps):
            v = rc.evolve(chain, v, (period, off), t, s)
            t = s
            coh[i] += chain.coherence(v) * math.exp(-DEPHASE * s * rc.STEP_US) / len(offsets)
    return coh


def evaluate(zz_khz: float, chain_kwargs: dict) -> dict:
    zeta = rc.TWO_PI * zz_khz / 1e3
    t2 = rc.beat_safe_grid(zz_khz, rc.T2_DELAYS[-1], len(rc.T2_DELAYS), rc.STEP_US)
    keep = np.tile(t2 > 0, 2)
    shots = std.SHOTS_PER_CURVE // int(keep.sum())
    times = {"t1": rc.T1_DELAYS, "t2": t2, "echo": rc.ECHO_DELAYS}
    coh = truth_curve(TruthChain(zeta, **chain_kwargs), t2)
    p_f = std.readout(CURVE, coh)[keep]
    s_dev = svf.simple_curves(zeta, WORKLOAD, t2, rc.ECHO_DELAYS, rc.T1_DELAYS, dephase=DEPHASE, g=G)
    p_dev = std.readout(CURVE, s_dev["coh"])[keep]
    kl_known = std.kl(p_f, p_dev)
    kl_gof, params = std.fit_s(CURVE, WORKLOAD, zeta, times, p_f, keep, G, shots)
    power, _ = std.fitted_test(kl_gof, int(keep.sum()), 3, shots)
    return {"kl_known": kl_known, "kl_gof": kl_gof, "R": kl_gof / kl_known if kl_known > 0 else float("nan"),
            "power": power, "zeta_fit_ratio": params["zeta_rad_us"] / zeta, "shots": shots}


def fmt(name: str, r: dict) -> str:
    return (f"  {name:44s} KL_known {r['kl_known']:.3e}  KL_gof {r['kl_gof']:.3e}  R {r['R']:.3e}"
            f"  power@1e5 {r['power']:.3f}  zeta_fit/zeta {r['zeta_fit_ratio']:.3f}")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    lines = []
    for zz in (0.9, 54.0):
        zeta = rc.TWO_PI * zz / 1e3
        lines.append(f"ZZ {zz} kHz (zeta {zeta:.5f} rad/us), DD period {PERIOD} us, ramsey_xy, 1e5 shots/curve:")
        lines.append(fmt("V0 S itself", evaluate(zz, {})))
        for delta in (0.2 * zeta, 1.0 * zeta):
            lines.append(fmt(f"V1 mean shift delta = {delta / zeta:.1f} zeta", evaluate(zz, {"delta": delta})))
        for theta in (0.02, 0.05, 0.1):
            p = math.sin(theta / 4) ** 2
            lines.append(fmt(f"V2 classical flip failure p = {p:.1e} (theta {theta})",
                             evaluate(zz, {"flip_fail": p})))
            lines.append(fmt(f"V3 steerable +-theta/2, theta = {theta}",
                             evaluate(zz, {"s0": -theta / 2, "s1": theta / 2})))
            lines.append(fmt(f"V3 + N dephasing (T_phi,N = {rc.TPHI_US:.0f} us)",
                             evaluate(zz, {"s0": -theta / 2, "s1": theta / 2, "n_dephase": DEPHASE})))
        for tau_f in (5.0, 100.0, 2000.0):
            sigma = 0.5 * zeta
            lines.append(fmt(f"V4 independent fluctuator +-{sigma / zeta:.1f} zeta, tau {tau_f:.0f} us",
                             evaluate(zz, {"fluct": (sigma, 1 / (2 * tau_f))})))
        lines.append("")
        print("\n".join(lines[-14:]), flush=True)
    (OUT / "run.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
