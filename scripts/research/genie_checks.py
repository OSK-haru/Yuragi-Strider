"""Edge checks for the genie bound KL <= zeta^2 W / (4 g_phi,A) (see genie_bound.py), before handing it to Codex.

(1) finite-width Gaussian pi pulses on V (V leaves the Z basis during pulses; attacker idle or ideal pi at the pulse centre)
(2) A's dephasing quasi-static (1/f-like) instead of white: offset delta ~ N(0, s^2), Ramsey T_phi = sqrt(2)/s; an attacker
    whose pi pulses echo the offset is NOT limited by g_phi = 1/T_phi  -> expected violation (shows the "white part" condition)
(3) thermal excitation on V (g_up > 0): bound with G = g_down + g_up
(4) two victims, one attacker: secrets (00 vs 11), (01 vs 10), Bell |Phi+> vs classical mixture of 00/11;
    bound KL <= E int (sum_j zeta_j dn_j)^2 / (4 g_phi) with per-victim synchronous coupling.
Time unit T = 40 ns; slot = 15 T, cycle = 4 slots = 60 T; t <= 100 us.  Quantity: max over t of D(rho0||rho1) / bound.

Result 2026-11-28 (outputs/research/zz_sweep/genie_checks.log), max D/bound:
  (1) finite-width victim pulses: idle 0.000, synchronised 0.357 (1 kHz), 0.288 (10 kHz) -> bound still holds here.
  (2) quasi-static attacker noise, g_phi taken from the Ramsey T_phi: synchronised attacker 2.657 (1 kHz), 0.723 (10 kHz)
      -> VIOLATED: only the white (Markov) part of A's dephasing may enter the bound (condition is necessary).
  (3) thermal excitation, G = g_dn + g_up: 0.29-0.37 -> holds.
  (4) two victims + one attacker: 00v11 0.388, 01v10 0.000 (equal zeta) / 0.251 (zeta 1 vs 0.5) -> holds with the coherent
      sum E int (sum_j zeta_j dn_j)^2; Bell |Phi+> vs classical 00/11 mixture: identical A states (2e-16) -> victim
      entanglement invisible through ZZ when V's populations evolve classically.

Run: python scripts/research/genie_checks.py
"""

from __future__ import annotations

import numpy as np
from scipy.linalg import expm

I2 = np.eye(2)
X = np.array([[0, 1], [1, 0]], complex)
Z = np.diag([1.0, -1.0]).astype(complex)
N1 = np.diag([0.0, 1.0]).astype(complex)
SM = np.array([[0, 1], [0, 0]], complex)
G1 = 40 / 100e3      # T1_V = 100 us
GPHI = 40 / 100e3    # T_phi,A = 100 us (white)
NCYC = 41


def op(m, k, n):
    out = np.array([[1.0 + 0j]])
    for i in range(n):
        out = np.kron(out, m if i == k else I2)
    return out


def liou(h, ls):
    e = np.eye(h.shape[0])
    out = -1j * (np.kron(e, h) - np.kron(h.T, e))
    for l in ls:
        ld = l.conj().T @ l
        out += np.kron(l.conj(), l) - 0.5 * np.kron(e, ld) - 0.5 * np.kron(ld.T, e)
    return out


def usup(u):
    return np.kron(u.conj(), u)


def relent(a, b):
    def lg(m):
        w, v = np.linalg.eigh((m + m.conj().T) / 2)
        return v @ np.diag(np.log(np.maximum(w, 1e-300))) @ v.conj().T
    return float(np.real(np.trace(a @ (lg(a) - lg(b)))))


def a_state(s, rho0, n):
    """Attacker (last qubit) reduced state."""
    d = 2**n
    r = (s @ rho0.reshape(-1, order="F")).reshape(d, d, order="F")
    r = r.reshape(d // 2, 2, d // 2, 2)
    return np.einsum("iaib->ab", r)


def system(n_v, zetas, g_dn, g_up, gphi, extra_h=0.0):
    n = n_v + 1
    h = sum(z * op(N1 - 0.5 * I2, j, n) @ op(N1, n_v, n) for j, z in enumerate(zetas))
    h = h + extra_h * op(Z, n_v, n) / 2
    ls = []
    for j in range(n_v):
        if g_dn:
            ls.append(np.sqrt(g_dn) * op(SM, j, n))
        if g_up:
            ls.append(np.sqrt(g_up) * op(SM.conj().T, j, n))
    if gphi:
        ls.append(np.sqrt(gphi / 2) * op(Z, n_v, n))
    return n, h, ls


def cycle_ideal(n_v, zetas, g_dn, g_up, gphi, victim_dd, attacker_sync, extra_h=0.0):
    n, h, ls = system(n_v, zetas, g_dn, g_up, gphi, extra_h)
    half = expm(liou(h, ls) * 7.5)
    p = np.eye(4**n, dtype=complex)
    if victim_dd:
        for j in range(n_v):
            p = usup(op(X, j, n)) @ p
    if attacker_sync:
        p = usup(op(X, n_v, n)) @ p
    return np.linalg.matrix_power(half @ p @ half, 4)


def cycle_finite(zeta, attacker_sync, slices=200):
    n, h, ls = system(1, [zeta], G1, 0.0, GPHI)
    wait = expm(liou(h, ls) * 7.0)
    s_ = (np.arange(slices) + 0.5) / slices
    g = np.exp(-0.5 * ((s_ - 0.5) / (1 / 6)) ** 2)
    ang = np.pi * g / g.sum()
    dt = 1.0 / slices
    slot = wait
    for k, a in enumerate(ang):
        slot = expm(liou(h + a / dt / 2 * op(X, 0, n), ls) * dt) @ slot
        if attacker_sync and k == slices // 2 - 1:
            slot = usup(op(X, 1, n)) @ slot
    slot = wait @ slot
    return np.linalg.matrix_power(slot, 4)


def ratio_series(cyc, rho_pair, n, bound_fn):
    s = np.eye(cyc.shape[0], dtype=complex)
    best = 0.0
    for k in range(1, NCYC + 1):
        s = cyc @ s
        t = 60.0 * k
        a, b = (a_state(s, r, n) for r in rho_pair)
        best = max(best, relent(a, b) / bound_fn(t))
    return best


def prod_state(vs, plus=True):
    a = np.array([1, 1]) / np.sqrt(2)
    psi = np.array([1.0 + 0j])
    for v in vs:
        e = np.zeros(2); e[v] = 1
        psi = np.kron(psi, e)
    psi = np.kron(psi, a)
    return np.outer(psi, psi.conj())


def w1(t, gam):
    return (1 - np.exp(-gam * t)) / gam


def zeta_of(khz):
    return 2 * np.pi * khz * 1e3 * 40e-9


if __name__ == "__main__":
    print("(1) finite-width victim pulses, T1_V = T_phi,A = 100 us: max D/bound")
    for khz in (1.0, 10.0):
        e = zeta_of(khz)
        bf = lambda t: e**2 * w1(t, G1) / (4 * GPHI)
        for sync in (False, True):
            r = ratio_series(cycle_finite(e, sync), (prod_state([0]), prod_state([1])), 2, bf)
            print(f"   {khz:5.0f} kHz  attacker {'synchronised' if sync else 'idle':12s}  {r:.3f}")

    print("(2) quasi-static attacker noise, Ramsey T_phi = 100 us (+ white T_phi 10 ms), bound with g_phi = 1/T_phi(Ramsey)")
    s = np.sqrt(2) / 2500.0
    nodes, weights = np.polynomial.hermite_e.hermegauss(24)
    weights = weights / weights.sum()
    g_white = 40 / 10e6
    for khz in (1.0, 10.0):
        e = zeta_of(khz)
        for sync in (False, True):
            cycs = [cycle_ideal(1, [e], G1, 0.0, g_white, True, sync, extra_h=s * x) for x in nodes]
            ss = [np.eye(16, dtype=complex) for _ in nodes]
            best = 0.0
            for k in range(1, NCYC + 1):
                ss = [c @ m for c, m in zip(cycs, ss)]
                t = 60.0 * k
                st = [sum(w * a_state(m, prod_state([x]), 2) for w, m in zip(weights, ss)) for x in (0, 1)]
                best = max(best, relent(st[0], st[1]) / (e**2 * w1(t, G1) / (4 * GPHI)))
            print(f"   {khz:5.0f} kHz  XX victim, attacker {'synchronised' if sync else 'idle':12s}  {best:.3f}")

    print("(3) thermal excitation on V (g_dn = g_up = G1/2, and g_dn = 0.8 G1, g_up = 0.2 G1), bound with G = g_dn + g_up")
    for gd, gu in ((G1 / 2, G1 / 2), (0.8 * G1, 0.2 * G1)):
        for khz in (1.0, 10.0):
            e = zeta_of(khz)
            bf = lambda t: e**2 * w1(t, gd + gu) / (4 * GPHI)
            for vd, sync in ((False, False), (True, True)):
                r = ratio_series(cycle_ideal(1, [e], gd, gu, GPHI, vd, sync), (prod_state([0]), prod_state([1])), 2, bf)
                print(f"   g_dn={gd/G1:.1f}G1 g_up={gu/G1:.1f}G1 {khz:5.0f} kHz  {'static/idle' if not vd else 'XX/sync':12s} {r:.3f}")

    print("(4) two victims (both XX), one attacker: max D/bound")
    bell = np.zeros(8, complex); bell[[1, 7]] = 1 / np.sqrt(2)  # |0,0,+>,|1,1,+> components set below
    phi = (np.kron(np.array([1, 0, 0, 1]) / np.sqrt(2), np.array([1, 1]) / np.sqrt(2)))
    rho_bell = np.outer(phi, phi.conj())
    rho_mix = 0.5 * (prod_state([0, 0]) + prod_state([1, 1]))
    for khz1, khz2 in ((1.0, 1.0), (1.0, 0.5)):
        z1, z2 = zeta_of(khz1), zeta_of(khz2)
        for sync in (False, True):
            cyc = cycle_ideal(2, [z1, z2], G1, 0.0, GPHI, True, sync)
            # 00 vs 11: same-sign differences until each decays (independent): cross term int e^{-2 G1 t}
            b_same = lambda t: (z1**2 * w1(t, G1) + z2**2 * w1(t, G1) + 2 * z1 * z2 * w1(t, 2 * G1)) / (4 * GPHI)
            b_opp = lambda t: (z1**2 * w1(t, G1) + z2**2 * w1(t, G1) - 2 * z1 * z2 * w1(t, 2 * G1)) / (4 * GPHI)
            r1 = ratio_series(cyc, (prod_state([0, 0]), prod_state([1, 1])), 3, b_same)
            r2 = ratio_series(cyc, (prod_state([0, 1]), prod_state([1, 0])), 3, b_opp)
            s_ = np.eye(64, dtype=complex)
            dmax = 0.0
            for k in range(NCYC):
                s_ = cyc @ s_
                dmax = max(dmax, np.abs(a_state(s_, rho_bell, 3) - a_state(s_, rho_mix, 3)).max())
            print(f"   zeta {khz1:.1f}/{khz2:.1f} kHz attacker {'sync' if sync else 'idle'}: 00v11 {r1:.3f}  01v10 {r2:.3f}"
                  f"  Bell-vs-mixture max|diff| {dmax:.1e}")
