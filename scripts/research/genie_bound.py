"""Any-strategy bound for the victim's Z-state secret when the attacker's coupled qubit A has pure dephasing (TB4-style genie).

Setting (ideal instantaneous pi pulses on V, V's secret x in the Z basis, coupling zeta (n_V - 1/2) n_A): V's population n_V(t)
is a classical jump process (flips by pulses, T1 jumps), independent of the attacker. A's dephasing D[sqrt(g_phi/2) Z_A] is
unravelled as a white-noise field along Z_A, so everything on A (+ any ancilla, any controls, adaptivity) depends only on the
path h(t) = -zeta (n_V(t) - 1/2) + noise. Genie reveals the path; Girsanov + joint convexity of KL over couplings give
  KL(any strategy, one run) <= zeta^2 W / (4 g_phi),  W = inf_coupling E int_0^t (n_V^0 - n_V^1)^2 dt
                                                       <= (1 - e^{-G t}) / G,  G = g_down + g_up (coupling: differ until first jump).
Check: quantum relative entropy of A's final states (any measurement's KL <= this) for victim static / XX DD, attacker idle or
with pi pulses synchronised to the victim, must stay below the bound.  Time unit T = 40 ns.

Result 2026-11-28 (outputs/research/zz_sweep/genie_bound.log): D(rho0||rho1)/bound <= 0.365 in all cases (1-100 kHz,
T_phi,A = 100/300 us, T1_V = 100 us); static victim and XX victim with a synchronised attacker give the SAME value (victim DD
does not change W); idle attacker vs XX victim ~ 0. The ratio ~0.37 is the qubit-readout loss (r artanh r factor), so the
bound is tight up to a constant. t -> infinity: KL <= zeta^2 T1_V T_phi,A / 4 (W <= T1_V); shots N >= 4 kl(beta||alpha) /
(zeta^2 T1_V T_phi,A): 1 kHz ~ 46 (100/100 us), ~5 (300/300 us); >= 10 kHz no guarantee. Caveat: g_phi must be the WHITE
(Markov) part of A's dephasing; low-frequency (1/f) dephasing can be refocused by the attacker and does not count.
Not covered: finite-width victim pulses (V leaves the Z basis during pulses), non-Z secrets, attacker-side T1 only.

Run: python scripts/research/genie_bound.py
"""

from __future__ import annotations

import numpy as np
from scipy.linalg import expm

I2 = np.eye(2)
X = np.array([[0, 1], [1, 0]], complex)
Z = np.diag([1.0, -1.0]).astype(complex)
N1 = np.diag([0.0, 1.0]).astype(complex)
SM = np.array([[0, 1], [0, 0]], complex)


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


def run(eps, g1, gphi, victim_dd, attacker_sync, n_cycles):
    ls = [np.kron(np.sqrt(g1) * SM, I2), np.kron(I2, np.sqrt(gphi / 2) * Z)]
    wait = expm(liou(eps * np.kron(N1 - 0.5 * I2, N1), ls) * 7.5)  # half slot
    pv, pa = usup(np.kron(X, I2)), usup(np.kron(I2, X))
    pulse = np.eye(16, dtype=complex)
    if victim_dd:
        pulse = pv @ pulse
    if attacker_sync:
        pulse = pa @ pulse
    cyc = np.linalg.matrix_power(wait @ pulse @ wait, 4)  # 4 slots of 15 T = 60 T
    plus = np.array([1, 1]) / np.sqrt(2)
    out = []
    s = np.eye(16, dtype=complex)
    for n in range(1, n_cycles + 1):
        s = cyc @ s
        rs = []
        for x in (0, 1):
            v = np.zeros(2); v[x] = 1
            psi = np.kron(v, plus)
            r = (s @ np.outer(psi, psi).reshape(-1, order="F")).reshape(4, 4, order="F")
            rs.append(np.einsum("iaib->ab", r.reshape(2, 2, 2, 2)))
        t = 60.0 * n
        bound = eps**2 * (1 - np.exp(-g1 * t)) / g1 / (4 * gphi)
        out.append((t, relent(rs[0], rs[1]), bound))
    return out


if __name__ == "__main__":
    g1 = 40 / 100e3  # T1_V = 100 us
    print("ZZ[kHz] Tphi_A[us] victim attacker | max over t<=100us of  D(rho0||rho1) / bound   (must be <= 1); bound at 100 us")
    for zz in (1.0, 10.0, 100.0):
        eps = 2 * np.pi * zz * 1e3 * 40e-9
        for tphi in (100.0, 300.0):
            gphi = 40 / (tphi * 1e3)
            for vd, asy, name in ((False, False, "static  idle"), (True, False, "XX      idle"),
                                  (True, True, "XX      synchronised"), (False, False, "")):
                if not name:
                    continue
                res = np.array(run(eps, g1, gphi, vd, asy, 41))
                ratio = res[:, 1] / res[:, 2]
                print(f"{zz:6.0f} {tphi:6.0f}  {name:22s} | {ratio.max():.3f}   (D={res[ratio.argmax(),1]:.3e} at t={res[ratio.argmax(),0]*0.04:.1f} us)"
                      f"   bound(100us)={res[-1,2]:.3e}")
        print()
