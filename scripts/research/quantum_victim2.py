"""Untested strategy classes for the genie-type bound KL <= zeta^2 W / (4 g_phi) (continuation of quantum_victim.py).

Same units (T = 40 ns), T1_V = 100 us, attacker A with white pure dephasing g_phi (T_phi,A = 25/100/400 us), V secret x (|x>).
Statistic: K = D * g_phi / c^2 (c = coupling in 1/T), D = quantum relative entropy of the attacker's final cq state
(record + A), maximised over the final time t <= 100 us; bounded K as g_phi -> 0 is what the bound requires.
(1) adaptive: Rabi victim, A |+> with matched pi pulses; at t1 measure A in the Y basis, record the outcome, re-prepare |+>
    (outcome-dependent unitary), continue with matched pulses. t1 scanned.
(2) back-action: Rabi victim; A held in |1> (or |0>) for t1 (V is detuned by +-zeta/2 depending on A), then A -> |+> and
    matched pulses.  t1 scanned.
(3) exchange coupling H = (J/2)(X_V X_A + Y_V Y_A) instead of ZZ, static victim, A starts in |0>, resonant and detuned by
    Delta/2pi = 1 MHz; K with J in place of zeta. Here the attacker's coupling operator is NOT along its dephasing axis.

Result 2026-11-28 (outputs/research/zz_sweep/quantum_victim2.log), K at T_phi,A = 25 / 100 / 400 us
(reference, matched pulses, no adaptivity: 15.4 / 40.7 / 50.7; int delta_a^2 / 4 = 162):
  (1) adaptive (Y-measure at t1, re-prepare |+>): t1 = 12 us 23.1 / 39.2 / 40.4, t1 = 40 us 18.3 / 49.2 / 30.5
      -> beats the non-adaptive reference by up to ~1.5x (resets the dephasing) but stays bounded and below 162.
  (2) back-action (A held in |1> or |0> first): 8.4-38.9, never above the reference.
  (3) exchange: resonant J: Chernoff slope 2 in J; K = 2300 / 1120 / 351 -> still ~1/g_phi-limited and bounded as
      g_phi -> 0, but the constant exceeds the ZZ-form bound (W <= t_max = 2500 T gives W/4 <= 625) at strong dephasing
      (Zeno-type incoherent transfer ~ 4 J^2 t / g_phi with a dark output x = 0). Detuned 1 MHz: K < 0.2.
  => no strategy breaks the structure KL <= c^2 C / g_phi_A with C = O(t); the constant C depends on the coupling type
     (ZZ: W/4 with W <= T1_V; exchange: up to ~4 t). Not a proof; quantum W_Q not defined yet.

Run: python scripts/research/quantum_victim2.py
"""

from __future__ import annotations

import numpy as np
from scipy.linalg import expm

I2 = np.eye(2)
X = np.array([[0, 1], [1, 0]], complex)
Y = np.array([[0, -1j], [1j, 0]], complex)
Z = np.diag([1.0, -1.0]).astype(complex)
N1 = np.diag([0.0, 1.0]).astype(complex)
SM = np.array([[0, 1], [0, 0]], complex)
G1 = 40 / 100e3
OMEGA = 2 * np.pi / 60.0
STEP = 5.0
TMAX = 2500.0


def liou(h, ls):
    e = np.eye(h.shape[0])
    out = -1j * (np.kron(e, h) - np.kron(h.T, e))
    for l in ls:
        ld = l.conj().T @ l
        out += np.kron(l.conj(), l) - 0.5 * np.kron(e, ld) - 0.5 * np.kron(ld.T, e)
    return out


def sup(u):
    return np.kron(u.conj(), u)


def vec(r):
    return r.reshape(-1, order="F").astype(complex)


def mat(v):
    return v.reshape(4, 4, order="F")


def ptA(r):
    return np.einsum("iaib->ab", r.reshape(2, 2, 2, 2))


def relent_unnorm(blocks0, blocks1):
    """D( sum_k |k><k| (x) A0_k || sum_k |k><k| (x) A1_k ) for block-diagonal unnormalised blocks."""
    tot = 0.0
    for a, b in zip(blocks0, blocks1):
        def lg(m):
            w, v = np.linalg.eigh((m + m.conj().T) / 2)
            return v @ np.diag(np.log(np.maximum(w, 1e-300))) @ v.conj().T
        tot += float(np.real(np.trace(a @ (lg(a) - lg(b)))))
    return tot


def gen(coupling, c, gphi, rabi=True, delta=0.0):
    if coupling == "zz":
        h = c * np.kron(N1 - 0.5 * I2, N1)
    else:
        h = c / 2 * (np.kron(X, X) + np.kron(Y, Y)) + delta / 2 * np.kron(I2, Z)
    if rabi:
        h = h + OMEGA / 2 * np.kron(X, I2)
    ls = [np.sqrt(G1) * np.kron(SM, I2), np.sqrt(gphi / 2) * np.kron(I2, Z)]
    return expm(liou(h, ls) * STEP)


PA = sup(np.kron(I2, X))
HAD = sup(np.kron(I2, expm(-1j * np.pi / 4 * Y)))  # |0> -> |+>, |1> -> |->


def matched_pulse(t):
    return abs((t - 15.0) % 30.0) < 1e-9


def adaptive(c, gphi, t1):
    step = gen("zz", c, gphi)
    plus = np.array([1, 1]) / np.sqrt(2)
    # branches: list of (vec state x=0, vec state x=1) unnormalised, one per record
    br = [[vec(np.kron(np.outer(v, v), np.outer(plus, plus))) for v in (np.array([1, 0]), np.array([0, 1]))]]
    ip, im = np.array([1, 1j]) / np.sqrt(2), np.array([1, -1j]) / np.sqrt(2)
    projs = [np.kron(I2, np.outer(s, s.conj())) for s in (ip, im)]  # Y-basis measurement
    sdg = np.diag([1, -1j])  # |+i> -> |+>
    fix = [np.kron(I2, sdg), np.kron(I2, np.diag([1, 1j]))]  # |-i> -> |+>
    best = 0.0
    t = 0.0
    while t < TMAX - 1e-9:
        t += STEP
        br = [[step @ s for s in b] for b in br]
        if matched_pulse(t):
            br = [[PA @ s for s in b] for b in br]
        if abs(t - t1) < 1e-9:
            new = []
            for b in br:
                for p, f in zip(projs, fix):
                    new.append([vec(f @ p @ mat(s) @ p.conj().T @ f.conj().T) for s in b])
            br = new
        if int(round(t / STEP)) % 2 == 0:
            best = max(best, relent_unnorm([ptA(mat(b[0])) for b in br], [ptA(mat(b[1])) for b in br]))
    return best


def backaction(c, gphi, t1, hold):
    step = gen("zz", c, gphi)
    a0 = np.array([0, 1.0]) if hold == 1 else np.array([1.0, 0])
    st = [vec(np.kron(np.outer(v, v), np.outer(a0, a0))) for v in (np.array([1.0, 0]), np.array([0, 1.0]))]
    best, t = 0.0, 0.0
    while t < TMAX - 1e-9:
        t += STEP
        st = [step @ s for s in st]
        if abs(t - t1) < 1e-9:
            st = [HAD @ s for s in st]
        if t > t1 and matched_pulse(t):
            st = [PA @ s for s in st]
        if int(round(t / STEP)) % 2 == 0 and t > t1:
            best = max(best, relent_unnorm([ptA(mat(st[0]))], [ptA(mat(st[1]))]))
    return best


def exchange(c, gphi, delta):
    step = gen("xy", c, gphi, rabi=False, delta=delta)
    st = [vec(np.kron(np.outer(v, v), np.diag([1.0, 0]))) for v in (np.array([1.0, 0]), np.array([0, 1.0]))]
    best, t = 0.0, 0.0
    while t < TMAX - 1e-9:
        t += STEP
        st = [step @ s for s in st]
        a, b = ptA(mat(st[0])), ptA(mat(st[1]))
        # x = 0 keeps A in |0>: D(rho1||rho0) is infinite (dark port); use D(rho0||rho1) and the Z-readout Chernoff info
        p0, p1 = a[1, 1].real, b[1, 1].real
        s_ = np.linspace(1e-3, 1 - 1e-3, 199)
        cher = -np.log(min((max(p0, 1e-300) ** s * p1 ** (1 - s) + (1 - p0) ** s * (1 - p1) ** (1 - s)) for s in s_))
        best = max(best, cher)
    return best


if __name__ == "__main__":
    gps = [40 / 25e3, 40 / 100e3, 40 / 400e3]
    zeta = 2 * np.pi * 0.5e3 * 40e-9
    print("K = D g_phi / c^2 at T_phi,A = 25 / 100 / 400 us   (reference: matched pulses, no adaptivity: 15.4 / 40.7 / 50.7)")
    for t1 in (300.0, 1000.0):
        ks = [adaptive(zeta, g, t1) * g / zeta**2 for g in gps]
        print(f"(1) adaptive, Y-measure + re-prepare at t1 = {t1 * 0.04:.0f} us: " + " ".join(f"{k:.3g}" for k in ks))
    for hold in (1, 0):
        for t1 in (300.0, 1000.0):
            ks = [backaction(zeta, g, t1, hold) * g / zeta**2 for g in gps]
            print(f"(2) A held in |{hold}> for {t1 * 0.04:.0f} us, then read: " + " ".join(f"{k:.3g}" for k in ks))
    for delta_mhz in (0.0, 1.0):
        delta = 2 * np.pi * delta_mhz * 1e6 * 40e-9
        js = [2 * np.pi * f * 1e3 * 40e-9 for f in (0.25, 0.5, 1.0)]
        d = [exchange(j, gps[1], delta) for j in js]
        sl = np.diff(np.log(d)) / np.diff(np.log(js))
        ks = [exchange(js[1], g, delta) * g / js[1] ** 2 for g in gps]
        print(f"(3) exchange, Delta = {delta_mhz} MHz: Chernoff slope in J {np.round(sl, 3)};  K (Chernoff) "
              + " ".join(f"{k:.3g}" for k in ks))
