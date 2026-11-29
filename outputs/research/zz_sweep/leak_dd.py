"""Does DD increase leakage on the drive-cross-resonance path while it decreases it on the static-ZZ path?

Attacker N (transmon index chain.n) starts in |+>, victim M (index 0) holds a classical bit b in |0>/|1>.
Evolve a fixed total time T under n_p DD X-pulses on N (period tau = T/n_p; n_p=0 is free evolution).
Leakage = trace distance of N's reduced state between b=0 and b=1 (Helstrom: single-shot distinguish =
1/2 + D/2). Compare xt=0 (pure static ZZ, Farokhi) vs xt>0 (ZZ + unintended cross-resonance, ours).
"""
import sys, math
sys.path.insert(0, "scripts/research")
import numpy as np, rate_convergence as rc
from concurrent.futures import ProcessPoolExecutor

def reduced_N(vec, ch):
    rho = ch.to_lab(vec, 0.0).reshape(ch.dim, ch.dim, order="F")  # frame diag applied below via to_lab at end time
    return rho

def run(zz, xt, T_us, n_pulses):
    ch = rc.Chain("adjacent", zz, xt); ch.set_relaxation(); L = ch.labels_with
    nlev = 3
    out = []
    for b in (0, 1):
        vec = np.zeros(ch.dim, complex)
        amp = 1/math.sqrt(2)
        for i in (L(b,0), L(b,1)):
            pass
        rho = np.zeros((ch.dim, ch.dim), complex)
        psi = np.zeros(ch.dim, complex); psi[L(b,0)] = amp; psi[L(b,1)] = amp
        rho = np.outer(psi, psi.conj())
        vec = rho.flatten(order="F")
        total_steps = int(round(T_us / rc.STEP_US))
        if n_pulses == 0:
            vec = ch.advance(vec, total_steps)
            end_us = total_steps * rc.STEP_US
        else:
            period = max(1, int(round(total_steps / n_pulses)))
            vec = rc.evolve(ch, vec, (period, period-1), 0, n_pulses*period)  # pulse at end of each period
            end_us = n_pulses*period*rc.STEP_US
        lab = ch.to_lab(vec, end_us).reshape(ch.dim, ch.dim, order="F")
        # reduce to N (3x3): sum over M level
        red = np.zeros((nlev, nlev), complex)
        for nl in range(nlev):
            for nl2 in range(nlev):
                for m in range(nlev):
                    red[nl, nl2] += lab[L(m, nl), L(m, nl2)]
        out.append(red)
    d = 0.5 * np.sum(np.abs(np.linalg.eigvalsh(out[0]-out[1])))  # trace distance
    return d

def job(args):
    zz, xt, T, npl = args
    return (zz, xt, npl), run(zz, xt, T, npl)

if __name__ == "__main__":
    # T chosen per ZZ so the no-DD static-ZZ phase is O(1): Delta theta = zeta*T ~ 1.5 rad
    plan = []
    for zz, T in ((0.9, 260.0), (54.0, 4.4)):
        for xt in (0.0, 0.045):
            for npl in (0, 2, 4, 8, 16, 32):
                plan.append((zz, xt, T, npl))
    with ProcessPoolExecutor(12) as p:
        res = dict(p.map(job, plan))
    for zz, T in ((0.9, 260.0), (54.0, 4.4)):
        print(f"ZZ {zz} kHz, T {T} us  (zeta*T = {2*math.pi*zz/1e3*T:.2f} rad)")
        print("  n_pulses:        " + "".join(f"{n:8d}" for n in (0,2,4,8,16,32)))
        for xt in (0.0, 0.045):
            tag = "ZZ only (xt=0)" if xt == 0 else "ZZ+CR (xt=4.5%)"
            print(f"  {tag:16s} D " + "".join(f"{res[(zz,xt,n)]:8.4f}" for n in (0,2,4,8,16,32)))
