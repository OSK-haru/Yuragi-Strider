"""Secret-bit leakage from a DD'd victim V to an idle attacker A when V has T1 / dephasing (Lindblad, TC follow-up).

Same model as tc_third_order.py (time unit = pulse width T; slot = 7 wait + Gaussian pi pulse + 7 wait; coupling
zeta (n_V - 1/2) n_A; V in |x>, A in |+>, A noiseless). V noise: D[sqrt(g_dn) sigma-], D[sqrt(g_up) sigma+],
D[sqrt(g_phi/2) Z]. Delta(eps) = rho_A(0, eps) - rho_A(1, eps), split into odd/even parts in eps:
  a1 = ||Delta_odd||_1/2 / eps   at eps -> 0  (first-order secret leakage)
  a2 = ||Delta_even||_1/2 / eps^2 at eps -> 0
Linear-response check: a1_pred = (1/4) |int (<z>_0(t) - <z>_1(t)) dt| from V alone (A's phase difference / 2).

Result 2026-11-28 (outputs/research/zz_sweep/tc_dissipation.log; a1 at eps = 1e-4 also contains a3 eps^2 ~ 0.89e-8,
the linear-response value 'pred' is the clean first-order coefficient):
  * linear response holds: a1 = (1/4)|int (<z>_0 - <z>_1) dt| matches the Lindblad value (e.g. 7.9929e-4 vs 7.9928e-4).
  * T1 brings back FIRST-order secret leakage for XX, XXbar, XY4 alike, a1 ~ 823 g^2 per cycle (T units; ~ n for n cycles),
    i.e. quadratic in g: the toggling sign s(t) of these slots has zero 0th and 1st moments, a1 ~ (g^2/4)|int t^2 s dt|
    (ideal-pulse value 843.75 g^2). Static: a1 = t/2 (= 30 per 60 T).
  * equal up/down damping gives the SAME a1 as down-only at equal total rate: X_V-invariant noise does not remove the first
    order; the odd-order rule allows it. Down-only T1 additionally breaks the covariance and adds an eps^2 term ~ 0.44 g
    per cycle (equal up/down: none).
  * pure dephasing D[Z]: first order ~ 0.435 g_phi^2 per cycle (finite pulses only, ~2000x smaller than T1), covariance kept.
  * XY4: closed eps^2 term (a2 ~ 0.06) unchanged; T1 adds the same first-order a1.
"""

from __future__ import annotations

import numpy as np
from scipy.linalg import expm

I2 = np.eye(2)
X = np.array([[0, 1], [1, 0]], complex)
Y = np.array([[0, -1j], [1j, 0]], complex)
Z = np.diag([1.0, -1.0]).astype(complex)
N1 = np.diag([0.0, 1.0]).astype(complex)
SM = np.array([[0, 1], [0, 0]], complex)  # sigma- = |0><1| (|1> decays to |0>)
SLICES = 400
WAIT = 7.0
s_ = (np.arange(SLICES) + 0.5) / SLICES
_g = np.exp(-0.5 * ((s_ - 0.5) / (1 / 6)) ** 2)
ANGLES = np.pi * _g / _g.sum()
SEQ = {"static": [None] * 4, "XX": [X, X, X, X], "XXbar": [X, -X, X, -X], "XY4": [X, Y, X, Y]}


def liou(h: np.ndarray, ls: list[np.ndarray]) -> np.ndarray:
    d = h.shape[0]
    e = np.eye(d)
    out = -1j * (np.kron(e, h) - np.kron(h.T, e))  # column-stacking vec
    for l in ls:
        ld = l.conj().T @ l
        out += np.kron(l.conj(), l) - 0.5 * np.kron(e, ld) - 0.5 * np.kron(ld.T, e)
    return out


def v_ops(noise: dict, with_a: bool) -> list[np.ndarray]:
    ops = []
    if noise.get("dn"):
        ops.append(np.sqrt(noise["dn"]) * SM)
    if noise.get("up"):
        ops.append(np.sqrt(noise["up"]) * SM.conj().T)
    if noise.get("phi"):
        ops.append(np.sqrt(noise["phi"] / 2) * Z)
    return [np.kron(o, I2) for o in ops] if with_a else ops


def cycle_super(name: str, zeta: float, noise: dict, with_a: bool = True) -> np.ndarray:
    emb = (lambda m: np.kron(m, I2)) if with_a else (lambda m: m)
    hi = zeta * np.kron(N1 - 0.5 * I2, N1) if with_a else np.zeros((2, 2), complex)
    ls = v_ops(noise, with_a)
    wait = expm(liou(hi, ls) * WAIT)
    dt = 1.0 / SLICES
    s = np.eye(wait.shape[0], dtype=complex)
    for ax in SEQ[name]:
        s = wait @ s
        if ax is None:
            s = expm(liou(hi, ls) * 1.0) @ s
        else:
            for a in ANGLES:
                s = expm(liou(emb(a / dt / 2 * ax) + hi, ls) * dt) @ s
        s = wait @ s
    return s


def attacker(sup: np.ndarray, x: int) -> np.ndarray:
    v = np.zeros(2, complex)
    v[x] = 1
    psi = np.kron(v, np.array([1, 1]) / np.sqrt(2))
    rho = (sup @ np.outer(psi, psi.conj()).reshape(-1, order="F")).reshape(4, 4, order="F")
    return np.einsum("iaib->ab", rho.reshape(2, 2, 2, 2))


def tn(m: np.ndarray) -> float:
    return 0.5 * np.abs(np.linalg.eigvalsh((m + m.conj().T) / 2)).sum()


def delta(name, eps, noise, n):
    sp = np.linalg.matrix_power(cycle_super(name, eps, noise), n)
    sm = np.linalg.matrix_power(cycle_super(name, -eps, noise), n)
    dp = attacker(sp, 0) - attacker(sp, 1)
    dm = attacker(sm, 0) - attacker(sm, 1)
    sym = np.abs(attacker(sp, 1) - attacker(sm, 0)).max()
    return tn(dp), tn((dp - dm) / 2), tn((dp + dm) / 2), sym


def z_integral(name: str, noise: dict, n: int, sub: int = 40) -> float:
    """int (<z>_0 - <z>_1) dt for V alone (trapezoid, `sub` steps per unit time in waits, per slice in pulses)."""
    ls = v_ops(noise, False)
    zero = np.zeros((2, 2), complex)
    w_step = expm(liou(zero, ls) * (1.0 / sub))
    dt = 1.0 / SLICES
    r = np.array([1, 0, 0, -1], complex)  # rho_0 - rho_1, vec
    zv = lambda r: (r[0] - r[3]).real
    total = 0.0

    def adv(r, prop, h):
        nonlocal total
        r2 = prop @ r
        total += 0.5 * h * (zv(r) + zv(r2))
        return r2

    for _ in range(n):
        for ax in SEQ[name]:
            for _ in range(int(WAIT * sub)):
                r = adv(r, w_step, 1.0 / sub)
            if ax is None:
                for _ in range(sub):
                    r = adv(r, w_step, 1.0 / sub)
            else:
                for a in ANGLES:
                    r = adv(r, expm(liou(a / dt / 2 * ax, ls) * dt), dt)
            for _ in range(int(WAIT * sub)):
                r = adv(r, w_step, 1.0 / sub)
    return total


def report(name, noise, n, eps_list):
    rows = np.array([delta(name, e, noise, n) for e in eps_list])
    sl = np.diff(np.log(np.maximum(rows[:, 0], 1e-300))) / np.diff(np.log(eps_list))
    a1 = rows[0, 1] / eps_list[0]
    a2 = rows[0, 2] / eps_list[0] ** 2
    pred = 0.25 * abs(z_integral(name, noise, n))
    tag = ", ".join(f"{k}={v:g}" for k, v in noise.items() if v) or "closed"
    print(f"{name:6s} n={n} [{tag:22s}] slopes D {np.round(sl, 2)}  a1={a1:.4e} (pred {pred:.4e})  "
          f"a2={a2:.3e}  sym={rows[:, 3].max():.1e}")


if __name__ == "__main__":
    eps = np.geomspace(1e-4, 1e-2, 5)
    cases = [{}]
    for g in (1e-5, 1e-4, 1e-3):
        cases += [{"dn": g}, {"dn": g / 2, "up": g / 2}, {"phi": g}]
    for nm in ("static", "XX", "XXbar", "XY4"):
        for n in (1, 4):
            for c in cases:
                report(nm, c, n, eps)
            print()
