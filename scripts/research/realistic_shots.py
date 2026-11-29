"""Leakage of the victim's Z-state bit x to a neighbouring idle qubit A at near-hardware values (defender's view).

Model = tc_dissipation.py (time unit T = 40 ns pulse; slot = 7 T wait + Gaussian pi + 7 T wait, pulse spacing 15 T = 0.6 us;
coupling zeta (n_V - 1/2) n_A, zeta = 2 pi * ZZ). Victim V: T1 (down-only) + pure dephasing T_phi = 200 us; controls static,
XX, XY4 (finite pulses). A: starts in |+>, waits n cycles (60 T = 2.4 us each), pure dephasing T2_A applied as the exact
factor exp(-t/T2_A) on A's coherence (A's dephasing commutes with the coupling).

(a) passive Ramsey reader: single-shot Helstrom projective measurement of A; per-shot mutual information I(x; outcome)
    (uniform prior) and shots N = ln(1/(2 eta)) / C (classical Chernoff information C of the two outcome distributions,
    eta = 0.01). Best over waiting times t <= 100 us.
(b) any strategy (TD, first order in zeta): one-shot trace distance <= (zeta/2) int |delta a| dt; with population-swapping
    pulses |delta a(t)| = exp(-t/T1), so the bound is (zeta/2) T1 (1 - e^{-t/T1}) for static AND DD victims alike (attacker
    noise ignored, i.e. most favourable to the attacker). N shots of independent runs: error >= (1 - N D)/2, so any strategy
    needs N >= (1 - 2 eta)/D_max. Only meaningful where the first-order bound is < 1.

Result 2026-11-28 (outputs/research/zz_sweep/realistic_shots.log; waits on a 2.4 us grid, t <= 100 us):
  passive reader, shots for 99%:  static 1 kHz ~ 8e2-4e3, 10 kHz ~ 18-49, 100 kHz ~ 3.5-5 (0.7-0.8 bit/shot);
  XX victim: 1 kHz ~ 1e13-1e16, 10 kHz ~ 1e12-1e14, 100 kHz ~ 3e8-1e9;  XY4 victim: ~ 2-10x fewer shots than XX.
  any-strategy first-order bound: D_max = 0.20-0.27 at 1 kHz (N >= 4-5), >= 1 (no information) at 10 and 100 kHz.
  The bound is the same for static and DD victims and is loose (1/D, no background), so it gives no guarantee
  that victim DD protects against non-passive strategies.

Run: python scripts/research/realistic_shots.py
"""

from __future__ import annotations

import numpy as np

from tc_dissipation import attacker, cycle_super

T_NS = 40.0
CYC = 60  # T per cycle
ETA = 0.01


def bern_chernoff(p: float, q: float) -> float:
    s = np.linspace(1e-3, 1 - 1e-3, 999)
    v = p**s * q ** (1 - s) + (1 - p) ** s * (1 - q) ** (1 - s)
    return float(-np.log(v.min()))


def mutual_info(p: float, q: float) -> float:
    h = lambda z: 0.0 if z <= 0 or z >= 1 else -z * np.log2(z) - (1 - z) * np.log2(1 - z)
    return h((p + q) / 2) - (h(p) + h(q)) / 2


def passive(seq: str, zz_khz: float, t1_us: float, t2a_us: float, max_us: float = 100.0):
    eps = 2 * np.pi * zz_khz * 1e3 * T_NS * 1e-9
    noise = {"dn": T_NS / (t1_us * 1e3), "phi": T_NS / 200e3}  # D[sqrt(g/2) Z]: coherence decays at g = T/T_phi
    sup = cycle_super(seq, eps, noise)
    best = (0.0, np.inf, 0.0, 0)
    s = np.eye(sup.shape[0], dtype=complex)
    for n in range(1, int(max_us * 1e3 / (CYC * T_NS)) + 1):
        s = sup @ s
        t_us = n * CYC * T_NS / 1e3
        rs = []
        for x in (0, 1):
            r = attacker(s, x).copy()
            r[0, 1] *= np.exp(-t_us / t2a_us)
            r[1, 0] *= np.exp(-t_us / t2a_us)
            rs.append(r)
        w, v = np.linalg.eigh(rs[0] - rs[1])
        proj = np.outer(v[:, -1], v[:, -1].conj())
        p, q = (float(np.real(np.trace(proj @ r))) for r in rs)
        c = bern_chernoff(min(max(p, 1e-15), 1 - 1e-15), min(max(q, 1e-15), 1 - 1e-15))
        shots = np.log(1 / (2 * ETA)) / c if c > 0 else np.inf
        if shots < best[1]:
            best = (mutual_info(p, q), shots, t_us, n)
    return best


def any_strategy_floor(zz_khz: float, t1_us: float, max_us: float = 100.0):
    zeta = 2 * np.pi * zz_khz * 1e3  # rad/s
    t1 = t1_us * 1e-6
    d = 0.5 * zeta * t1 * (1 - np.exp(-max_us * 1e-6 / t1))
    return d, (1 - 2 * ETA) / d if d < 1 else 1.0


if __name__ == "__main__":
    print("ZZ[kHz] T1V[us] T2A[us] | victim | bits/shot  shots(99%)  best wait[us] || any-strategy 1st-order D_max, N_min")
    for zz in (1.0, 10.0, 100.0):
        for t1 in (100.0, 300.0):
            dmax, nmin = any_strategy_floor(zz, t1)
            for t2a in (50.0, 100.0):
                for seq in ("static", "XX", "XY4"):
                    i, n, t, _ = passive(seq, zz, t1, t2a)
                    print(f"{zz:6.0f} {t1:6.0f} {t2a:6.0f} | {seq:6s} | {i:9.2e}  {n:10.3g}  {t:6.1f}"
                          f" || {dmax:8.3g} {nmin:8.3g}")
            print()
