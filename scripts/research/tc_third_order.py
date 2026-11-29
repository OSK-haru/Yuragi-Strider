"""Leading order of the secret-bit leakage from a DD'd victim qubit V to an idle attacker qubit A (closed system).

Question (TC follow-up, 2026-11-28): under the X_V covariance of TC, rho_A(x=1, zeta) = rho_A(x=0, -zeta), so the secret
difference is odd in zeta. Is the third-order coefficient nonzero for finite-pulse DD, i.e. does the secret leak at
order 3 while the coupling's existence leaks at order 2?

Model (time unit = pulse width T): H = H_ctrl(t) on V + zeta (n_V - 1/2) n_A  (centred coupling, as in TC).
Slot = 7 wait + 1 Gaussian pi pulse (sigma = 1/6 of the width, truncated, area normalised to pi) + 7 wait  (tau = 15 T,
as in C3/TA). Sequences on V: XX (x,x,x,x), XXbar (x,-x,x,-x), XY4 (x,y,x,y); ideal = instantaneous pulses.
V starts in |x>, A starts in |+> (free Ramsey) and is read after n cycles. Outputs:
  D_plus = trace distance between the two attacker states (A input |+>),
  D_choi = trace distance between the two attacker channels' Choi states (A maximally entangled with an ancilla),
  E_plus = trace distance between attacker states with and without coupling (existence), x = 0,
and the local slopes d log D / d log eps.

Result 2026-11-28 (outputs/research/zz_sweep/tc_third_order.log), closed system, eps = zeta T = 1e-4..1e-2:
  XX finite:    secret D ~ eps^3 (D/eps^3 = 0.890 per cycle, 3.56 for 4 cycles: grows ~n); existence E ~ eps^3.
  XXbar finite: secret D ~ eps^3 (same 0.890, 3.56); existence E ~ eps^2 (grows ~n^2: 1.21e-9 -> 1.94e-8 at eps 1e-4).
  XY4 finite:   X_V covariance BROKEN (|rho(1,e) - rho(0,-e)| ~ D), secret D ~ eps^2 and existence E ~ eps^2.
  ideal pulses (XX, XY4): D = E = 0 to machine precision (TC's all-order cancellation).
  Choi (entangled ancilla) distance equals the |+> distance in every case.
  => With the odd-order selection rule (TC) as upper bound and these nonzero values as lower bound, the secret's leading
  order is exactly 3 for finite-pulse XX and XXbar; for XXbar the existence leaks at order 2, so there is a gap
  (existence ~eps^-4 shots, secret ~eps^-6 with a background). XY4 with finite pulses has no gap (both order 2).
  Not checked: dissipation (victim T1 breaks the covariance), attacker controls other than free Ramsey.

Run: python scripts/research/tc_third_order.py
"""

from __future__ import annotations

import numpy as np
from scipy.linalg import expm

I2 = np.eye(2)
X = np.array([[0, 1], [1, 0]], complex)
Y = np.array([[0, -1j], [1j, 0]], complex)
Z = np.diag([1.0, -1.0]).astype(complex)
N1 = np.diag([0.0, 1.0]).astype(complex)  # n = |1><1|
SLICES = 400
WAIT = 7.0


def shape() -> np.ndarray:
    s = (np.arange(SLICES) + 0.5) / SLICES
    g = np.exp(-0.5 * ((s - 0.5) / (1 / 6)) ** 2)
    return np.pi * g / g.sum()  # rotation angle per slice, sums to pi


ANGLES = shape()


def h_int(zeta: float) -> np.ndarray:
    return zeta * np.kron(N1 - 0.5 * I2, N1)


def slot_unitary(axis: np.ndarray | None, zeta: float, ideal: bool) -> np.ndarray:
    hi = h_int(zeta)
    wait = expm(-1j * hi * WAIT)
    if axis is None:
        return expm(-1j * hi * (2 * WAIT + 1))
    if ideal:
        pulse = np.kron(expm(-1j * np.pi / 2 * axis), I2)
        half = expm(-1j * hi * (WAIT + 0.5))
        return half @ pulse @ half
    u = wait
    dt = 1.0 / SLICES
    for a in ANGLES:
        h = np.kron(a / dt / 2 * axis, I2) + hi
        u = expm(-1j * h * dt) @ u
    return wait @ u


SEQ = {"XX": [X, X, X, X], "XXbar": [X, -X, X, -X], "XY4": [X, Y, X, Y]}


def cycle(name: str, zeta: float, ideal: bool) -> np.ndarray:
    u = np.eye(4, dtype=complex)
    for ax in SEQ[name]:
        u = slot_unitary(ax, zeta, ideal) @ u
    return u


def attacker_state(u: np.ndarray, x: int, a_in: np.ndarray) -> np.ndarray:
    v = np.zeros(2, complex)
    v[x] = 1
    psi = u @ np.kron(v, a_in)
    rho = np.outer(psi, psi.conj()).reshape(2, 2, 2, 2)
    return np.einsum("iaib->ab", rho)


def attacker_choi(u: np.ndarray, x: int) -> np.ndarray:
    """Choi state of the attacker channel (A half of a Bell pair with ancilla R), V traced out."""
    v = np.zeros(2, complex)
    v[x] = 1
    bell = np.array([1, 0, 0, 1], complex) / np.sqrt(2)  # A,R
    psi = np.kron(u, I2) @ np.kron(v, bell)  # order V, A, R
    rho = np.outer(psi, psi.conj()).reshape(2, 4, 2, 4)
    return np.einsum("iaib->ab", rho)


def tdist(a: np.ndarray, b: np.ndarray) -> float:
    return 0.5 * np.abs(np.linalg.eigvalsh(a - b)).sum()


def run(name: str, n_cycles: int, ideal: bool, eps_list: np.ndarray) -> None:
    plus = np.array([1, 1], complex) / np.sqrt(2)
    rows = []
    for e in eps_list:
        u = np.linalg.matrix_power(cycle(name, e, ideal), n_cycles)
        u0 = np.linalg.matrix_power(cycle(name, 0.0, ideal), n_cycles)
        r0, r1 = attacker_state(u, 0, plus), attacker_state(u, 1, plus)
        rm = attacker_state(np.linalg.matrix_power(cycle(name, -e, ideal), n_cycles), 0, plus)
        d_plus = tdist(r0, r1)
        sym = np.abs(r1 - rm).max()  # checks rho_A(1, eps) = rho_A(0, -eps)
        d_choi = tdist(attacker_choi(u, 0), attacker_choi(u, 1))
        e_plus = tdist(r0, attacker_state(u0, 0, plus))
        rows.append((e, d_plus, d_choi, e_plus, sym))
    rows = np.array(rows)
    sl = lambda col: np.diff(np.log(np.maximum(rows[:, col], 1e-300))) / np.diff(np.log(rows[:, 0]))
    tag = "ideal" if ideal else "finite"
    print(f"\n{name} {tag} pulses, {n_cycles} cycle(s)")
    print("   eps        D_plus       D_choi     E_plus(exist)  max|rho(1,e)-rho(0,-e)|")
    for r in rows:
        print(f"  {r[0]:.1e}  {r[1]:.4e}  {r[2]:.4e}  {r[3]:.4e}   {r[4]:.1e}")
    print("  slopes D_plus", np.round(sl(1), 3), " D_choi", np.round(sl(2), 3), " E_plus", np.round(sl(3), 3))
    print("  D_plus/eps^3 =", np.round(rows[:, 1] / rows[:, 0] ** 3, 4), "  D_choi/eps^3 =", np.round(rows[:, 2] / rows[:, 0] ** 3, 4))


if __name__ == "__main__":
    eps = np.geomspace(1e-4, 1e-2, 5)
    for nm in ("XX", "XXbar", "XY4"):
        for n in (1, 4):
            run(nm, n, False, eps)
    for nm in ("XX", "XY4"):
        run(nm, 1, True, eps)
