"""Does the kappa = 2 (background) behaviour survive when the victim is NOT classically representable?

Victim V: continuous Rabi drive H_V = (Omega/2) X_V (n_V(t) does not commute with itself at different times -> no classical
noise representation, Szanskowski-Cywinski 2003.09688; Gu-Franco 1904.12977), T1_V = 100 us. Secret x: V starts in |x>.
Coupling zeta (n_V - 1/2) n_A. Attacker A has white pure dephasing g_phi; optional noiseless ancilla R.
Strategies: (s1) A |+>, idle; (s2) A |+>, ideal pi_x on A every half Rabi period (matched filter); (s3) A,R Bell pair, idle;
(s4) Bell pair + pi pulses on A as in (s2).  Reference: classical victim (ideal XX pulses every 15 T, same T1).
Diagnostics, max over t <= 100 us of D(rho0||rho1) (quantum relative entropy; upper-bounds any measured KL):
  slope in zeta (2 -> background-type, kappa = 2; 1 -> dark-port-type) and  K = D * g_phi / zeta^2  vs g_phi
  (bounded / constant as g_phi -> 0 is what a genie-type bound KL <= zeta^2 W_Q / (4 g_phi) would require).
Time unit T = 40 ns.

Result 2026-11-28 (outputs/research/zz_sweep/quantum_victim.log), T_phi,A = 100 us unless stated:
  Rabi (non-classical) victim: slope in zeta 2.00 for every strategy (background-type, kappa = 2, no dark port);
  K = D g_phi / zeta^2 for the matched-pulse attacker 15.4 / 40.7 / 50.7 (T_phi = 25 / 100 / 400 us) -> stays bounded as
  g_phi -> 0, and below int delta_a^2 / 4 = 162 T. Pulse timing matters (offset scan: max at the sign changes of delta_a).
  Noiseless Bell ancilla adds nothing (identical values). Classical XX victim: K = 35.8 / 86.1 / 100 < 270.
  => no counterexample to a genie-type bound KL <= zeta^2 W_Q / (4 g_phi) with W_Q ~ int delta_a^2 for this quantum victim;
  strategies tested: idle / matched pi pulses, with / without Bell ancilla. NOT tested: adaptive (mid-run measurement),
  strategies exploiting back-action (A held in |1> to detune V first), exchange (XY) coupling.

Run: python scripts/research/quantum_victim.py
"""

from __future__ import annotations

import numpy as np
from scipy.linalg import expm

I2 = np.eye(2)
X = np.array([[0, 1], [1, 0]], complex)
Z = np.diag([1.0, -1.0]).astype(complex)
N1 = np.diag([0.0, 1.0]).astype(complex)
SM = np.array([[0, 1], [0, 0]], complex)
G1 = 40 / 100e3
OMEGA = 2 * np.pi / 60.0  # Rabi period 60 T = 2.4 us


def k3(a, b, c):
    return np.kron(np.kron(a, b), c)


def liou(h, ls):
    e = np.eye(h.shape[0])
    out = -1j * (np.kron(e, h) - np.kron(h.T, e))
    for l in ls:
        ld = l.conj().T @ l
        out += np.kron(l.conj(), l) - 0.5 * np.kron(e, ld) - 0.5 * np.kron(ld.T, e)
    return out


def relent(a, b):
    def lg(m):
        w, v = np.linalg.eigh((m + m.conj().T) / 2)
        return v @ np.diag(np.log(np.maximum(w, 1e-300))) @ v.conj().T
    return float(np.real(np.trace(a @ (lg(a) - lg(b)))))


def run(eps, gphi, victim, pulses_on_a, bell, tmax=2500, offset=15.0):
    """Max over t (5 T grid) of D(rho_AR^0 || rho_AR^1). Attacker pi pulses at offset + 30 k (Rabi) / with victim (XX)."""
    hint = eps * k3(N1 - 0.5 * I2, N1, I2)
    ls = [np.sqrt(G1) * k3(SM, I2, I2), np.sqrt(gphi / 2) * k3(I2, Z, I2)]
    hv = OMEGA / 2 * k3(X, I2, I2) if victim == "rabi" else 0 * hint
    step = expm(liou(hint + hv, ls) * 5.0)
    uv, ua = k3(X, I2, I2), k3(I2, X, I2)
    pv, pa = np.kron(uv.conj(), uv), np.kron(ua.conj(), ua)
    ar = np.array([1, 0, 0, 1]) / np.sqrt(2) if bell else np.kron(np.array([1, 1]) / np.sqrt(2), np.array([1, 0]))
    states = []
    for x in (0, 1):
        v = np.zeros(2); v[x] = 1
        psi = np.kron(v, ar)
        states.append(np.outer(psi, psi.conj()).reshape(-1, order="F").astype(complex))
    best = 0.0
    for k in range(1, int(tmax / 5) + 1):
        t = 5.0 * k
        for i in range(2):
            states[i] = step @ states[i]
            if victim != "rabi" and abs((t - 7.5) % 15) < 1e-9:
                pass
            if victim != "rabi" and (t % 15) == 10.0:  # victim pulse at 7.5+15k approximated on 5T grid: 10+15k
                states[i] = pv @ states[i]
                if pulses_on_a:
                    states[i] = pa @ states[i]
            if victim == "rabi" and pulses_on_a and abs((t - offset) % 30) < 1e-9:
                states[i] = pa @ states[i]
        if k % 2 == 0:
            rs = [np.einsum("iaib->ab", s.reshape(8, 8, order="F").reshape(2, 4, 2, 4)) for s in states]
            best = max(best, relent(rs[0], rs[1]))
    return best


def w_mean(victim, tmax=2500):
    """int_0^tmax delta_a(t)^2 dt for V alone (Jensen lower bound on any classical W)."""
    ls = [np.sqrt(G1) * SM]
    hv = OMEGA / 2 * X if victim == "rabi" else 0 * X
    step = expm(liou(hv, ls) * 0.5)
    pv = np.kron(X.conj(), X)
    r = np.array([1, 0, 0, -1], complex)
    tot = 0.0
    for k in range(1, int(tmax / 0.5) + 1):
        r = step @ r
        if victim != "rabi" and (0.5 * k) % 15 == 10.0:
            r = pv @ r
        da = -(r[3].real)  # <n>_0 - <n>_1 = rho0_11 - rho1_11 ; r = rho0 - rho1
        tot += 0.5 * da**2
    return tot


if __name__ == "__main__":
    strategies = [("A|+> idle", False, False), ("A|+> + pi (matched)", True, False),
                  ("Bell(A,R) idle", False, True), ("Bell(A,R) + pi", True, True)]
    zetas = [2 * np.pi * f * 1e3 * 40e-9 for f in (0.25, 0.5, 1.0)]
    for victim in ("rabi", "classical XX"):
        wm = w_mean(victim)
        print(f"victim: {victim}   W_mean/4 = int delta_a^2 / 4 = {wm / 4:.1f} T  (classical genie bound needs W/4 >= K)")
        if victim == "rabi":
            offs = {o: run(zetas[1], 40 / 100e3, victim, True, False, offset=o) for o in (0.0, 5.0, 10.0, 15.0, 20.0, 25.0)}
            print("   pulse-offset scan (D):", {k: f"{v:.3e}" for k, v in offs.items()})
        for name, pa, bell in strategies:
            d = [run(e, 40 / 100e3, victim, pa, bell) for e in zetas]
            slope = np.diff(np.log(d)) / np.diff(np.log(zetas))
            ks = [run(zetas[1], gp, victim, pa, bell) * gp / zetas[1] ** 2 for gp in (40 / 400e3, 40 / 100e3, 40 / 25e3)]
            print(f"   {name:20s} slope {np.round(slope, 3)}   K = D g_phi/zeta^2 at T_phi = 400,100,25 us: "
                  f"{ks[0]:.3g} {ks[1]:.3g} {ks[2]:.3g}")
