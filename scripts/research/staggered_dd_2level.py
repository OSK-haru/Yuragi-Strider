"""Why does staggered DD fail at ZZ 54 kHz in F?  Separate the causes with two-level models.

staggered_dd.py (F: 3-level transmons, dressed drive, Lindblad) found, at crosstalk 0 and ZZ 54 kHz, the leakage
D of M's bit into N reaching 0.163 at 64 pulses with staggering, and D = 0 when N's pulse is made instantaneous.
Zhou et al., PRL 2023 (arXiv:2208.05978, App. "Analysis of Finite Pulse-Width Effects": "CR-XY4 is robust to finite
pulse-widths") and Hickman, Wu, Quiroz (arXiv:2506.18010) both say staggering survives finite pulses; both assume
LOCAL control, H_C = sum_i Omega_i(t)/2 (sigma_x,i cos phi + sigma_y,i sin phi), and ZZ (plus 1-local) errors.

Models here (M, N two-level, frame of each qubit's frequency with the other in |0>, as F's dressed frame):
  A  ZZ only + local finite pulse:  H = zeta n_M n_N + Omega(t)/2 sigma_x,N          (Zhou / Hickman setting)
  B  A + non-local drive:           drive term Omega(t)/2 sigma_x,N (1 + c n_M), c set so that the pulse's
                                    conditional x-rotation equals F's measured theta_0 + theta_dyn
Same protocol as staggered_dd.py: 38.4 us, N's CPMG with 4/16/64 pulses (40 ns Gaussian, truncated at 2 sigma, area
pi, phase 0), M's ideal instantaneous X (none / right after N's pulse / halfway), N's T1 283 us, T_phi of both from
T2 144 us, M without T1. D = trace distance of N's reduced state, M started in |0> vs |1>. Crosstalk 0 only.

Pre-registered (2026-11-27, before running): A's conditional y per pulse matches F's (6.37e-3 at 54 kHz) and its
conditional x is 0. If Zhou / Hickman hold for D, A's staggered D stays near its ideal-pulse value while N only grows;
if B then reproduces F's staggered failure, the cause is the non-local control (theta_0 + theta_dyn), outside both
frameworks. If neither does, the cause is in what both leave out (third level, DRAG).

Result of that run (2026-11-27): model A (ZZ only, LOCAL control) already reproduces F's staggered failure (64 pulses:
A 0.166, F 0.163), so the cause is NOT the non-local control. Suspected instead: N's pulses are all X (phase 0, as
F's CPMG and Qiskit's default "XX"), while Zhou et al.'s finite-width result is for XY4-type sequences. In the toggling
frame the in-pulse ZZ term gives sigma_z,M sigma_y,N with a sign that alternates pulse to pulse; staggering flips M
between pulses, so the two alternations multiply to a constant and the term adds up instead of cancelling.
Pre-registered second run (before running): with N's pulses alternating Xp Xm (Niu et al.'s X2pm) or X Y X Y (XY4),
staggered D at 64 pulses falls well below A's 0.166 in both models.

Result of the second run (2026-11-27, outputs/research/zz_sweep/staggered_dd_2level.log), ZZ 54 kHz, 64 pulses:
  X2pm  staggered falls (A 0.0165, B 0.0301) as predicted, BUT "N only" (M idle) rises to A 0.166: the failure moves
        to the other context. All-X fails when the neighbour flips between pulses, X2pm when it does not.
  XY4   every context <= 0.0006 (both models): consistent with Zhou et al.
        (2026-11-28 Codex C3, checked independently: "every context" means M static or flipping every interval; with
        M flipped ONCE inside the 4-pulse cycle, m = (+,+,-,-), XY4 keeps a first-order in-pulse error, slope 1.01,
        1.8e-3 rad per cycle at 5.4 kHz; outputs/research/codex_checks/C3/report.md)
Also: B reproduces F's all-X "N only" growth (B 0.0303, F 0.0319, A 0.0167), so the non-local control explains
that part. Not reproduced by A or B: F's sync D 0.056 at 16 pulses (A, B 0.001) and F's constant 0.0029 at ZZ 0.9
kHz "N only" (A, B ~0): outside the two-level models. N's initial state matters (scratchpad init_state_check.py):
all-X staggered D is 0.166 for N in |0> or |+x> but 0.002 for |+y>; X2pm "N only" 0.166 for |0>, |+x>, 0.0001 for |+y>.
The toggling-frame sign argument above is the suspected mechanism, not derived here.
X2pm's failure with an idle neighbour is a known result: S. T. Smith, M.Sc. thesis (Dartmouth 2007), "Bounded-strength
dynamical control of a qubit based on Eulerian cycles", Sec. 2.3, Eq. (2.9): for a qubit in a static field B_z,
same-phase XX has zeroth-order average Hamiltonian 0, while one opposite-phase pulse (X Xbar) gives
H^(0) = (2 B_z / pi)(tau / Delta t) sigma_y; only the 4-pulse supercycle X X Xbar Xbar cancels both H^(0), H^(1).
(Checked numerically, scratchpad superhahn_check.py: X Xbar error per cycle = 2 kappa delta tau_p to 0.5 %, slope 1
in the pulse width; X X Xbar Xbar and XY4 slope 2.) The DD survey (Ezzell et al. 2023) calls X f Xbar f
"super-Hahn" and lists it as pulse-width robust, which its own cited source (Smith) does not support for static Z.

Run from the repo root:  python scripts/research/staggered_dd_2level.py
"""

from __future__ import annotations

import json
import math
import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import sys
from pathlib import Path

import numpy as np
from scipy.linalg import expm, logm

sys.path.insert(0, str(Path(__file__).resolve().parent))

import rate_convergence as rc  # noqa: E402
from core.attack_simulation.pulse_shape import PulseShape  # noqa: E402

TOTAL_STEPS, COUNTS, ZZS = 960, (4, 16, 64), (0.9, 54.0)
MODES = ("N only", "sync", "staggered")
STEP, SUB = rc.STEP_US, 400
F_LOG = {  # staggered_dd.log, crosstalk 0, median over kick phases (spread < 2 %)
    0.9: {"N only": (0.0029, 0.0029, 0.0029), "sync": (0.0002, 0.0008, 0.0028), "staggered": (0.0005, 0.0007, 0.0028)},
    54.0: {"N only": (0.0116, 0.0199, 0.0319), "sync": (0.0032, 0.0560, 0.0051), "staggered": (0.0022, 0.0381, 0.1631)},
}

I2, SX, SY = np.eye(2), np.array([[0, 1], [1, 0]], complex), np.array([[0, -1j], [1j, 0]])
SM = np.array([[0, 1], [0, 0]], complex)                  # lowering |0><1|
NUM = np.diag([0.0, 1.0]).astype(complex)
XPI = expm(-1j * math.pi / 2 * SX)
on_m = lambda a: np.kron(a, I2)                           # basis index 2 m + n
on_n = lambda a: np.kron(I2, a)
SHAPE = PulseShape("gaussian")


def liouvillian(h: np.ndarray, jumps: list[np.ndarray]) -> np.ndarray:
    d = h.shape[0]
    eye = np.eye(d)
    out = -1j * (np.kron(eye, h) - np.kron(h.T, eye))
    for a in jumps:
        ad = a.conj().T @ a
        out += np.kron(a.conj(), a) - 0.5 * (np.kron(eye, ad) + np.kron(ad.T, eye))
    return out


JUMPS = [math.sqrt(1 / rc.T1_MEDIAN_US) * on_n(SM),
         math.sqrt(1 / (2 * rc.TPHI_US)) * on_n(np.diag([1.0, -1.0])),
         math.sqrt(1 / (2 * rc.TPHI_US)) * on_m(np.diag([1.0, -1.0]))]


def hams(zeta: float, c: float, phase: float = 0.0):
    h0 = zeta * np.kron(NUM, NUM)
    axis = math.cos(phase) * SX + math.sin(phase) * SY
    hd = 0.5 * on_n(axis) @ (np.eye(4) + c * on_m(NUM))  # Omega(t) multiplies this
    return h0, hd


def omega(u: float) -> float:
    return math.pi / STEP * float(SHAPE.density(np.array([u]))[0])


def pulse_maps(zeta: float, c: float, relax: bool = True, phase: float = 0.0):
    """(superoperator, closed unitary) of one N pulse over one 40 ns step, midpoint slicing."""
    h0, hd = hams(zeta, c, phase)
    jumps = JUMPS if relax else []
    sup, u = np.eye(16, dtype=complex), np.eye(4, dtype=complex)
    dt = STEP / SUB
    for k in range(SUB):
        h = h0 + omega((k + 0.5) / SUB) * hd
        sup = expm(liouvillian(h, jumps) * dt) @ sup
        u = expm(-1j * h * dt) @ u
    return sup, u


def cond_vector(u: np.ndarray) -> np.ndarray:
    vecs = []
    for m in (0, 1):
        idx = [2 * m, 2 * m + 1]
        b = u[np.ix_(idx, idx)]
        r = (b / np.sqrt(np.linalg.det(b))) @ XPI.conj().T
        r = r if np.real(np.trace(r)) > 0 else -r
        h = 1j * logm(r)
        vecs.append(np.array([np.real(np.trace(h @ SX)), np.real(np.trace(h @ SY))]))
    return vecs[1] - vecs[0]


def f_cond_vector(zz: float) -> np.ndarray:
    import q1_xt_phase as qx
    import dd_spacing as dd
    shift = rc.detuning_shifts(workloads=dd.WORKLOADS)[0]
    return qx.cond_vector(zz, 0.0, shift)


def flip_m(vec: np.ndarray) -> np.ndarray:
    x = on_m(SX)
    rho = vec.reshape(4, 4, order="F")
    return (x @ rho @ x).flatten(order="F")


def run(step_map, pulse_map, n: int, mode: str, m_level: int) -> np.ndarray:
    """pulse_map: one superoperator, or a list cycled through N's pulses (phase patterns)."""
    pulses = pulse_map if isinstance(pulse_map, list) else [pulse_map]
    count = 0
    period = TOTAL_STEPS // n
    n_pulses = [period // 2 + k * period for k in range(n)]
    m_flips = ([s + 1 for s in n_pulses] if mode == "sync" else
               [(k + 1) * period for k in range(n)] if mode == "staggered" else [])
    events = sorted([(s, "N") for s in n_pulses] + [(s, "M") for s in m_flips], key=lambda e: (e[0], e[1] == "N"))
    psi = np.zeros(4, complex)
    psi[2 * m_level] = 1.0
    vec, t = np.outer(psi, psi.conj()).flatten(order="F"), 0
    for step, who in events:
        vec = np.linalg.matrix_power(step_map, step - t) @ vec
        t = step
        if who == "N":
            vec = pulses[count % len(pulses)] @ vec
            count += 1
            t += 1
        else:
            vec = flip_m(vec)
    vec = np.linalg.matrix_power(step_map, TOTAL_STEPS - t) @ vec
    rho = vec.reshape(4, 4, order="F")
    red = np.zeros((2, 2), complex)
    for m in (0, 1):
        red += rho[np.ix_([2 * m, 2 * m + 1], [2 * m, 2 * m + 1])]
    return red


def leak(step_map, pulse_map) -> dict:
    out = {}
    for mode in MODES:
        out[mode] = []
        for n in COUNTS:
            diff = run(step_map, pulse_map, n, mode, 0) - run(step_map, pulse_map, n, mode, 1)
            out[mode].append(float(0.5 * np.sum(np.abs(np.linalg.eigvalsh(diff)))))
    return out


def main() -> None:
    rows = []
    for zz in ZZS:
        zeta = rc.TWO_PI * zz / 1e3
        f_vec = f_cond_vector(zz)
        _, u_a = pulse_maps(zeta, 0.0, relax=False)
        a_vec = cond_vector(u_a)
        c = (f_vec[0] - a_vec[0]) / math.pi                 # first guess, then one secant correction
        _, u_b = pulse_maps(zeta, c, relax=False)
        b_vec = cond_vector(u_b)
        c *= (f_vec[0] - a_vec[0]) / (b_vec[0] - a_vec[0])
        _, u_b = pulse_maps(zeta, c, relax=False)
        b_vec = cond_vector(u_b)
        step_map = expm(liouvillian(hams(zeta, 0.0)[0], JUMPS) * STEP)
        print(f"\nZZ {zz} kHz: conditional rotation per pulse (x, y) rad   F {f_vec[0]:+.3e} {f_vec[1]:+.3e}"
              f" | A {a_vec[0]:+.3e} {a_vec[1]:+.3e} | B {b_vec[0]:+.3e} {b_vec[1]:+.3e} (c = {c:.3e})")
        res = {}
        for name, cc in (("A", 0.0), ("B", c)):
            res[name] = leak(step_map, pulse_maps(zeta, cc)[0])
        ideal = leak(step_map, np.kron(np.eye(4), np.eye(4)) @ np.kron(on_n(SX).conj(), on_n(SX)))
        res["ideal"] = ideal
        print("  D at n = " + "/".join(map(str, COUNTS)))
        for mode in MODES:
            cells = [f"F {'/'.join(f'{v:.4f}' for v in F_LOG[zz][mode])}"]
            cells += [f"{k} {'/'.join(f'{v:.4f}' for v in res[k][mode])}" for k in ("A", "B", "ideal")]
            print(f"  {mode:9s}  " + "   ".join(cells))
        patterns = {"Xp Xm (X2pm)": (0.0, math.pi), "X Y X Y (XY4)": (0.0, math.pi / 2, 0.0, math.pi / 2)}
        res["patterns"] = {}
        for label, phases in patterns.items():
            for name, cc in (("A", 0.0), ("B", c)):
                r = leak(step_map, [pulse_maps(zeta, cc, phase=ph)[0] for ph in phases])
                res["patterns"][f"{label} {name}"] = r
                print(f"  N {label:14s} model {name}: " + "   ".join(
                    f"{mode} {'/'.join(f'{v:.4f}' for v in r[mode])}" for mode in MODES))
        rows.append({"zz_khz": zz, "cond_F": f_vec.tolist(), "cond_A": a_vec.tolist(), "cond_B": b_vec.tolist(),
                     "c": c, "F": F_LOG[zz], **res})
    out = rc.OUT.parent / "zz_sweep"
    (out / "staggered_dd_2level.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
