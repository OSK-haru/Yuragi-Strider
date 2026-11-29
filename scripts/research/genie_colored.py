"""(G1) with colored aligned noise, and (G3) candidate C1 for the Rabi victim.

Part 1 (colored noise). Classical victim: x in {0,1}, ideal XX pulses at 7.5 + 15k T, T1_V = 100 us. Attacker A's coherence
sees the field h(t) = u_x(t) + w(t) + o(t): u_x = -zeta (n_V - 1/2), w white (aligned D[sqrt(g/2) Z], increments variance
2 g dt), o Ornstein-Uhlenbeck (rms s, correlation time tc). A starts in |+>, applies pi pulses (toggling sign y(t)):
coherence c_x = e^{-g t} e^{-1/2 int int y y' C_o} E_victim[exp(-i int y u_x)] (exact for Gaussian noise, classical victim).
Bound (shift divergence for Gaussian noise, synchronous coupling of the victim decays):
  KL <= E_tau [ 1/2 D^T Sigma^-1 D ],  D_k = Delta u_k dt,  Sigma = 2 g dt I + dt^2 C_o  (grid dt).
White-only bound: zeta^2 W / (4 g). Both must exceed the actual D(rho0||rho1); the Gaussian one should be tighter.
Part 2 (C1). Rabi victim (Omega = 2 pi / 60 T), pure secrets |0>,|1>: C1 with product joint state
  K_C1 = (1/4) int_0^t (1/2 - 2 a0 a1) ds   (K = KL g / zeta^2),  a_x = <n_V - 1/2>_x;  compare with measured K <= 51.

Run: python scripts/research/genie_colored.py
"""

from __future__ import annotations

import numpy as np

DT = 5.0           # grid, T = 40 ns
TMAX = 2500.0
G1 = 40 / 100e3
PULSES = 7.5 + 15.0 * np.arange(200)


def relent2(c0, c1):
    def r(c):
        return 0.5 * np.array([[1, c], [np.conj(c), 1]])
    def lg(m):
        w, v = np.linalg.eigh(m)
        return v @ np.diag(np.log(np.maximum(w, 1e-300))) @ v.conj().T
    a, b = r(c0), r(c1)
    return float(np.real(np.trace(a @ (lg(a) - lg(b)))))


def victim_sign(ts):
    return (-1.0) ** np.searchsorted(PULSES, ts)  # +1 before first pulse


def run(zeta, g, s_ou, tc, attacker_sync, n_t=None):
    ts = np.arange(0, TMAX, DT) + DT / 2  # midpoints
    n = len(ts)
    sv = victim_sign(ts)
    y = sv.copy() if attacker_sync else np.ones(n)
    C = s_ou**2 * np.exp(-np.abs(ts[:, None] - ts[None, :]) / tc) if s_ou > 0 else np.zeros((n, n))
    best_act, best_gauss, best_white = 0.0, 0.0, 0.0
    taus = ts  # decay time grid (decay of the excited branch)
    p_tau = G1 * np.exp(-G1 * taus) * DT
    for m in range(20, n + 1, 20):  # final times
        t = ts[m - 1] + DT / 2
        # actual: for x the victim n path is (1-x)... n_x(t) = x if sv=+1 else 1-x, until decay (only when n=1), then 0
        cs = []
        for x in (0, 1):
            nx = np.where(sv[:m] > 0, x, 1 - x).astype(float)
            # decay clock runs only while n=1; occupancy-time cumulative
            occ = np.cumsum(nx) * DT
            # survival prob that no decay yet up to each step: exp(-G1*occ_before)
            occ_before = occ - nx * DT
            phase_nodecay = np.cumsum(y[:m] * (-zeta) * (nx - 0.5) * DT)
            phase_decayed = np.cumsum(y[:m] * (-zeta) * (0 - 0.5) * DT)
            # decay at step k (while n=1): phases up to k from nx, after k from n=0
            ev = 0.0 + 0j
            surv_end = np.exp(-G1 * occ[-1])
            ev += surv_end * np.exp(-1j * phase_nodecay[-1])
            for k in np.nonzero(nx)[0]:
                pk = np.exp(-G1 * occ_before[k]) * (1 - np.exp(-G1 * DT))
                ph = phase_nodecay[k] + (phase_decayed[-1] - phase_decayed[k])
                ev += pk * np.exp(-1j * ph)
            chi = y[:m] @ C[:m, :m] @ y[:m] * DT**2
            cs.append(np.exp(-g * t) * np.exp(-0.5 * chi) * ev)
        best_act = max(best_act, relent2(cs[0], cs[1]))
        # bounds: synchronous coupling: Delta u = -zeta * (n0 - n1) = zeta * sv until tau, 0 after
        Sig = 2 * g * DT * np.eye(m) + DT**2 * C[:m, :m]
        Sinv = np.linalg.inv(Sig)
        kl_g, kl_w = 0.0, 0.0
        for k in range(m):
            d = np.where(np.arange(m) <= k, zeta * sv[:m], 0.0) * DT
            wgt = p_tau[k]
            kl_g += wgt * 0.5 * d @ Sinv @ d
            kl_w += wgt * 0.5 * (d @ d) / (2 * g * DT)
        d = zeta * sv[:m] * DT
        tail = np.exp(-G1 * t)
        kl_g += tail * 0.5 * d @ Sinv @ d
        kl_w += tail * 0.5 * (d @ d) / (2 * g * DT)
        best_gauss = max(best_gauss, kl_g)
        best_white = max(best_white, kl_w)
        if best_act / max(kl_g, 1e-300) > 1:
            print("   VIOLATION at t =", t)
    return best_act, best_gauss, best_white


if __name__ == "__main__":
    zeta = 2 * np.pi * 0.5e3 * 40e-9
    g_white = 40 / 300e3  # white T_phi = 300 us
    print("Part 1: classical XX victim, white T_phi = 300 us + OU noise; columns: D_actual, Gaussian bound, white-only bound")
    for s_ou, tc in ((0.0, 1.0), (np.sqrt(2) / 2500 * 1.0, 250.0), (np.sqrt(2) / 2500 * 1.0, 25.0), (np.sqrt(2) / 2500 * 3, 250.0)):
        for sync in (False, True):
            a, gb, wb = run(zeta, g_white, s_ou, tc, sync)
            print(f"   OU rms={s_ou:.2e}/T tc={tc * 0.04:5.1f} us  attacker {'sync' if sync else 'idle':4s}: "
                  f"{a:.3e}  {gb:.3e}  {wb:.3e}   ratio act/gauss {a / gb:.3f}")
    print("Part 2: C1 (product joint state) for the Rabi victim, K_C1 = (1/4) int (1/2 - 2 a0 a1) ds")
    om = 2 * np.pi / 60.0
    s = np.linspace(0, TMAX, 200001)
    # with T1: n_x(s) for Rabi + decay -> use V-only Bloch equations quickly
    from scipy.integrate import solve_ivp
    def bloch(t, r):
        x, yv, z = r
        return [-G1 / 2 * x, -G1 / 2 * yv - om * z, om * yv - G1 * (z - 1)]
    a = []
    for z0 in (1.0, -1.0):  # |0> has z = +1 (n = 0)
        sol = solve_ivp(bloch, (0, TMAX), [0, 0, z0], t_eval=s, rtol=1e-9, atol=1e-12)
        a.append(-sol.y[2] / 2)  # n - 1/2 = -z/2
    kc1 = 0.25 * np.trapezoid(0.5 - 2 * a[0] * a[1], s)
    print(f"   K_C1(t = 100 us) = {kc1:.1f} T   (measured max K = 51; int delta_a^2/4 = 162)")
