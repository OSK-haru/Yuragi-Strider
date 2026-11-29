"""Was Tripathi et al.'s "the instantaneous pulse approximation works remarkably well" in the blind zone of agreement?

Tripathi et al., Phys. Rev. Applied 18, 024068 (arXiv:2108.04530), Fig. 1 (main text): main qubit in |+>, XY4 on all
spectators, pulses back to back (tau = 71.1 ns peak to peak, "we spaced them without any delay"), two-qubit-model
crosstalk J/2pi = 51.55 kHz (Ourense) and 52.63 kHz (Yorktown) with H = J ZZ, so a spectator's frequency moves by
4J between the main qubit's states (their Eq. for omega_eig = omega_q +- 2J). Drive frame: Ourense calibrated with
spectators in |+> (omega_d = omega_q, detuning +-2J), Yorktown with spectators in |0> (omega_d = omega_q - 2J).
Their App. G: the spectator DD pulses cannot be resonant for both main-qubit states, yet "the agreement between our
simulations and the experimental results shows that the instantaneous pulse approximation works remarkably well";
the agreement is "qualitative" (App. C).

Here (q1_node.py's criterion): N = a spectator running the DD, M = the main qubit. Per DD cycle, N's two branches
(M = 0, 1) differ by a rotation of angle phi; the branch overlap beats at omega_0 = phi / (2 t_cycle), damped by
Gamma = 1/T_phi,N + 1/(2 T1,N) with N's T1, T2 from their Table (SM). omega_0 / (Gamma/2) <= 1: no node, the effect
is extra decay Gamma/2 - sqrt(Gamma^2/4 - omega_0^2)
(~ omega_0^2 / Gamma for omega_0 << Gamma/2), which a fit absorbs. Models (two-level, closed system, as staggered_dd_2level):
  A  ZZ only, local finite pulse (Gaussian, 2 sigma, area pi; IBM's DRAG Gaussian has sigma = duration / 4 too)
  B  A + non-local drive c n_M, c = (theta_0 + theta_dyn) / pi, theta_0 from q1_node's formula with the exchange J
     solved from their ZZ and the table's frequencies (anharmonicity -330 MHz assumed: not in the paper);
     theta_dyn = theta_0 (EMPIRICAL, from our F at 0.9-54 kHz, not derived)
Drive crosstalk unknown: left out (it adds to or cancels theta, see q1_xt_phase.py).
Assumption: each spectator carries the fitted two-qubit-model ZZ (the paper fits one J to the multi-spectator data).

Result 2026-11-27 (outputs/research/zz_sweep/tripathi_ratio.log): their Fig. 1 setting (XY4) is in the blind zone.
  Ourense XY4: ratio 0.004-0.033 (both models; the +-2J frame makes the branches' second-order errors equal), extra
  decay ~0. Yorktown XY4: 0.22-0.61 (A and B alike), extra decay 1.7-5.2 % (exact slow root; 1.7-4.6 % with the omega0^2/Gamma approximation) of the main qubit's 1/T2 per spectator.
  So the qualitative agreement could not have revealed the finite-pulse effect, and in this model the effect is small.
  pure-X: model A still <= 0.011 at Ourense but 1.60 at Yorktown Q2 (node); model B gives 2.8-17.7 everywhere (nodes).
  Their Fig. 4 (Yorktown 7/7/21, Lima) reports XY4 and XX performing equally where dephasing and ZZ dominate, which is
  in tension with B's pure-X nodes: B rests on theta_dyn (empirical), alpha = -330 MHz (assumed), one fitted ZZ per
  spectator, and no drive crosstalk. Not checked against their plotted data.

Run from the repo root:  python scripts/research/tripathi_ratio.py
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy.linalg import expm

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core.attack_simulation.pulse_shape import PulseShape  # noqa: E402

TWO_PI = 2 * math.pi
T_PULSE = 0.0711                       # us, back to back
ALPHA = -330.0                         # MHz, assumed
SUB = 600
SHAPE = PulseShape("gaussian")
I2, SX, SY = np.eye(2), np.array([[0, 1], [1, 0]], complex), np.array([[0, -1j], [1j, 0]])
NUM, SZ = np.diag([0.0, 1.0]).astype(complex), np.diag([1.0, -1.0]).astype(complex)
on_m = lambda a: np.kron(a, I2)
on_n = lambda a: np.kron(I2, a)
PATTERNS = {"XY4 (their Fig. 1)": (0.0, math.pi / 2, 0.0, math.pi / 2), "pure-X": (0.0, 0.0)}

# Table in their SM (accessed 01/18/2021 Ourense, 01/19/2021 Yorktown): freq GHz, T1 us, T2 us
DEVICES = {
    "Ourense": {"J_khz": 51.55, "frame": "plus", "main": ("Q1", 4.8902, 96.3, 29.6),
                "spectators": [("Q0", 4.8203, 117.7, 79.4), ("Q2", 4.7166, 117.1, 114.5), ("Q3", 4.7891, 138.4, 106.7)]},
    "Yorktown": {"J_khz": 52.63, "frame": "zero", "main": ("Q3", 5.2923, 59.3, 43.8),
                 "spectators": [("Q2", 5.0335, 63.1, 87.6), ("Q4", 5.0785, 47.0, 32.0)]},
}


def exchange_mhz(zz_mhz: float, delta_mhz: float) -> float:
    """J from the full ZZ shift zeta = J^2 [1/(Delta - a) - 1/(Delta + a)] (equal anharmonicities a; Delta = w_M - w_N)."""
    k = 1.0 / (delta_mhz - ALPHA) - 1.0 / (delta_mhz + ALPHA)
    return math.sqrt(abs(zz_mhz / k))


def theta0(j_mhz: float, delta_mhz: float) -> float:
    """q1_node.terms' static dressing term (dimensionless; frequencies in the same units)."""
    return math.pi * j_mhz ** 2 * (2.0 / (delta_mhz * (delta_mhz - ALPHA)) - 1.0 / (delta_mhz + ALPHA) ** 2
                                   - 1.0 / (delta_mhz - ALPHA) ** 2)


def cycle_unitary(zeta: float, frame: str, c: float, phases) -> np.ndarray:
    hzz = 0.25 * zeta * np.kron(SZ, SZ) if frame == "plus" else zeta * np.kron(NUM, NUM)
    u = np.eye(4, dtype=complex)
    dt = T_PULSE / SUB
    for ph in phases:
        hd = 0.5 * on_n(math.cos(ph) * SX + math.sin(ph) * SY) @ (np.eye(4) + c * on_m(NUM))
        for k in range(SUB):
            om = math.pi / T_PULSE * float(SHAPE.density(np.array([(k + 0.5) / SUB]))[0])
            u = expm(-1j * (hzz + om * hd) * dt) @ u
    return u


def branch_angle(u: np.ndarray) -> float:
    b0, b1 = u[np.ix_([0, 1], [0, 1])], u[np.ix_([2, 3], [2, 3])]
    r = b1 @ b0.conj().T
    r = r / np.sqrt(np.linalg.det(r))
    return 2.0 * math.acos(min(1.0, abs(np.trace(r)) / 2.0))


def main() -> None:
    rows = []
    for dev, d in DEVICES.items():
        zz_mhz = 4.0 * d["J_khz"] / 1e3
        zeta = TWO_PI * zz_mhz
        name_m, f_m, t1_m, t2_m = d["main"]
        print(f"\n{dev}: main {name_m}, ZZ = 4J = {zz_mhz * 1e3:.0f} kHz, frame '{d['frame']}', pulses {T_PULSE * 1e3:.1f} ns"
              f" back to back; main qubit 1/T2 = {1 / t2_m:.4f}/us")
        for name_n, f_n, t1_n, t2_n in d["spectators"]:
            delta = 1e3 * (f_m - f_n)
            j = exchange_mhz(zz_mhz, delta)
            th0 = theta0(j, delta)
            gamma = (1.0 / t2_n - 0.5 / t1_n) + 0.5 / t1_n            # 1/T_phi + 1/(2 T1) = 1/T2
            for pname, ph in PATTERNS.items():
                for model, c in (("A", 0.0), ("B", 2.0 * th0 / math.pi)):
                    u = cycle_unitary(zeta, d["frame"], c, ph)
                    phi = branch_angle(u)
                    t_cyc = len(ph) * T_PULSE
                    w0 = phi / (2.0 * t_cyc)
                    ratio = w0 / (gamma / 2.0)
                    # slow root of c'' + Gamma c' + w0^2 c = 0 (exact); ~ w0^2 / Gamma only when w0 << Gamma/2
                    extra = gamma / 2.0 - math.sqrt(gamma ** 2 / 4.0 - w0 ** 2) if ratio <= 1 else float("nan")
                    rows.append({"device": dev, "spectator": name_n, "delta_mhz": delta, "J_exchange_mhz": j,
                                 "theta0": th0, "pattern": pname, "model": model, "phi_cycle": phi,
                                 "omega0": w0, "gamma": gamma, "ratio": ratio, "extra_decay": extra})
                    print(f"  {name_n} (Delta {delta:+6.1f} MHz, J {j:4.2f} MHz, theta_0 {th0:.2e})  {pname:18s} {model}:"
                          f" phi/cycle {phi:.2e}  omega0 {w0:.3e}/us  Gamma {gamma:.4f}/us  ratio {ratio:6.3f}"
                          + (f"  extra decay {extra:.2e}/us = {extra * t2_m * 100:.1f} % of main 1/T2" if ratio <= 1
                             else "  -> NODE (underdamped)"))
    out = Path(__file__).resolve().parents[2] / "outputs" / "research" / "zz_sweep" / "tripathi_ratio.json"
    out.write_text(json.dumps(rows, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
