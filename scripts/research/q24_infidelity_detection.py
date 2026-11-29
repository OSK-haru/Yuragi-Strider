"""Questions 2 and 4 from question 1: the same neighbour that changes my T2 / costs me fidelity, how hard is it to notice?

My qubit M idles for time t with white pure dephasing (T_phi,white; kappa = 2/T_phi along n_M). Coupling c (n_N - 1/2) n_M,
i.e. M sees the field c a(t). Hypotheses: neighbour present (c > 0) vs absent (c = 0).
  coherent neighbour : a(t) = +1/2 constant (a mean; e.g. a resting neighbour in |1>) -> pure phase phi = c t / 2.
  incoherent neighbour: a(t) = +-1/2 symmetric telegraph, flip rate G each way, stationary start (zero mean; e.g. a neighbour
                       running DD with symmetrised T1). C(u,v) = (1/4) exp(-2 G |u - v|).
Quantities (all exact for these classical fields):
  coherence factor of M from the neighbour: coherent e^{-i phi}; telegraph lambda(t) = e^{-G t}[cosh(mu t) + (G/mu) sinh(mu t)],
    mu = sqrt(G^2 - (c/2)^2) (Paladino et al.; complex mu allowed)  -> T2 change (question 2).
  average gate infidelity of M's idle caused by the neighbour (question 4): coherent r = (2/3) sin^2(phi/2); telegraph
    r = (1 - lambda)/3 (relative to the no-neighbour idle; mean already zero, so nothing to recalibrate).
  detection (question 1): actual relative entropy of M's final state, Ramsey from |+> (any single-qubit measurement's KL is
    below it), and the any-strategy bounds: coherent KL <= c^2 int a^2 / (2 kappa) (R3); telegraph KL <= c^4 J / (4 kappa^2)
    with J = int int C^2 (R4 = Codex TH-2, leading order).
  shots: N = kl(beta||1-alpha) / KL with alpha = beta = 0.01 (kl = 4.50).
Result 2026-11-28 (outputs/research/zz_sweep/q24_infidelity_detection.log; t = 50 us, white T_phi = 300 us, telegraph
correlation time 100 us): at small r, d log N / d log r = -1.000 (coherent, bound and Ramsey) and -2.00 (telegraph, bound
-2.001, Ramsey -1.996). Same infidelity r = 1e-3: coherent N_bound = 500 (Ramsey 1.4e3), telegraph N_bound = 5.5e4
(Ramsey 4.0e5): a fluctuating neighbour that costs the same fidelity needs ~100x more shots to notice even for the best
strategy; r = 1e-4: 5e3 vs 5.5e6 (~1000x). Bounds are leading order: meaningless once r >~ 0.1 (N_bound < 1).

Run: python scripts/research/q24_infidelity_detection.py
"""

from __future__ import annotations

import numpy as np

KL99 = 0.01 * np.log(0.01 / 0.99) + 0.99 * np.log(0.99 / 0.01)


def relent_qubit(r0, r1):
    """D(rho(r0) || rho(r1)) for Bloch vectors r0, r1 (numpy 3-vectors)."""
    def rho(r):
        x, y, z = r
        return 0.5 * np.array([[1 + z, x - 1j * y], [x + 1j * y, 1 - z]])
    def lg(m):
        w, v = np.linalg.eigh(m)
        return v @ np.diag(np.log(np.maximum(w, 1e-300))) @ v.conj().T
    a, b = rho(r0), rho(r1)
    return float(np.real(np.trace(a @ (lg(a) - lg(b)))))


def telegraph_lambda(c, g, t):
    mu = np.sqrt(complex(g**2 - (c / 2) ** 2))
    if abs(mu) < 1e-14:
        return float(np.exp(-g * t) * (1 + g * t))
    return float(np.real(np.exp(-g * t) * (np.cosh(mu * t) + g / mu * np.sinh(mu * t))))


def J_telegraph(g, t):
    # int_0^t int_0^t (1/16) exp(-4 g |u - v|) du dv
    k = 4 * g
    return (1 / 16) * 2 * (t / k - (1 - np.exp(-k * t)) / k**2)


def case(c, t, tphi, g):
    gphi = 1 / tphi
    kappa = 2 * gphi
    d = np.exp(-gphi * t)  # Bloch length from my own dephasing
    base = np.array([d, 0, 0])
    # coherent
    phi = c * t / 2
    r_coh = (2 / 3) * np.sin(phi / 2) ** 2
    kl_coh = relent_qubit(np.array([d * np.cos(phi), d * np.sin(phi), 0]), base)
    bnd_coh = c**2 * (t / 4) / (2 * kappa)
    # telegraph
    lam = telegraph_lambda(c, g, t)
    r_tel = (1 - lam) / 3
    kl_tel = relent_qubit(np.array([d * lam, 0, 0]), base)
    bnd_tel = c**4 * J_telegraph(g, t) / (4 * kappa**2)
    return r_coh, kl_coh, bnd_coh, lam, r_tel, kl_tel, bnd_tel


if __name__ == "__main__":
    tphi, g = 300.0, 1 / 200.0   # us; white T_phi of M = 300 us; neighbour flips every 200 us (correlation time 100 us)
    t = 50.0                     # idle time, us
    print(f"M idles t = {t} us, white T_phi = {tphi} us, neighbour telegraph flip rate {g} /us (corr. time {1 / (2 * g)} us)")
    print(" ZZ[kHz] | coherent: r      N_Ramsey   N_bound(any) | telegraph: T2 factor  r        N_Ramsey   N_bound(any)")
    rows = []
    for zz in np.geomspace(0.1, 20, 12):
        c = 2 * np.pi * zz * 1e-3  # rad/us
        r_c, k_c, b_c, lam, r_t, k_t, b_t = case(c, t, tphi, g)
        rows.append((r_c, KL99 / k_c, KL99 / b_c, r_t, KL99 / k_t, KL99 / b_t))
        print(f" {zz:6.2f}  | {r_c:9.2e} {KL99 / k_c:10.3g} {KL99 / b_c:10.3g}   |   {lam:8.5f}     {r_t:9.2e} "
              f"{KL99 / k_t:10.3g} {KL99 / b_t:10.3g}")
    rows = np.array(rows)
    small = rows[:6]
    s_coh = np.polyfit(np.log(small[:, 0]), np.log(small[:, 2]), 1)[0]
    s_tel = np.polyfit(np.log(small[:, 3]), np.log(small[:, 5]), 1)[0]
    s_coh_a = np.polyfit(np.log(small[:, 0]), np.log(small[:, 1]), 1)[0]
    s_tel_a = np.polyfit(np.log(small[:, 3]), np.log(small[:, 4]), 1)[0]
    print(f"\nslope d log N / d log r (small r): coherent bound {s_coh:.3f}, Ramsey {s_coh_a:.3f};"
          f" telegraph bound {s_tel:.3f}, Ramsey {s_tel_a:.3f}")
    # same infidelity comparison
    for r_target in (1e-4, 1e-3, 1e-2):
        def n_at(rcol, ncol):
            return float(np.exp(np.interp(np.log(r_target), np.log(rows[:, rcol]), np.log(rows[:, ncol]))))
        print(f"at r = {r_target:.0e}: coherent N_bound = {n_at(0, 2):.3g} (Ramsey {n_at(0, 1):.3g});"
              f" telegraph N_bound = {n_at(3, 5):.3g} (Ramsey {n_at(3, 4):.3g})")
