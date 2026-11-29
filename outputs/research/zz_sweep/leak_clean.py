"""Clean CPMG test: fixed total time, pulses centered in each interval. Does the victim's computational
bit leak into attacker N, growing with DD pulses, only when crosstalk is on?
Accessible leakage = optimal single-shot advantage from measuring N's qubit = trace distance of N's
qubit-block reduced state between victim |0> and |1> (Helstrom)."""
import sys, math
sys.path.insert(0, "scripts/research")
import numpy as np, rate_convergence as rc
from concurrent.futures import ProcessPoolExecutor

def prep(ch, b):
    L = ch.labels_with; psi = np.zeros(ch.dim, complex); psi[L(b,0)] = 1.0
    return np.outer(psi, psi.conj()).flatten(order="F")

def redN(ch, vec, end_us):
    lab = ch.to_lab(vec, end_us).reshape(ch.dim, ch.dim, order="F"); L = ch.labels_with
    red = np.zeros((3,3), complex)
    for a in range(3):
        for b in range(3):
            for m in range(3): red[a,b] += lab[L(m,a), L(m,b)]
    return red

def run(zz, xt, total_steps, n_pulses):
    ch = rc.Chain("adjacent", zz, xt); ch.set_relaxation()
    reds = []
    for b in (0, 1):
        vec = prep(ch, b)
        if n_pulses == 0:
            vec = ch.advance(vec, total_steps)
        else:
            period = total_steps // n_pulses
            off = period // 2                       # CPMG: pulse centered in each period
            vec = rc.evolve(ch, vec, (period, off), 0, total_steps)
        reds.append(redN(ch, vec, total_steps*rc.STEP_US))
    D = 0.5*np.sum(np.abs(np.linalg.eigvalsh(reds[0]-reds[1])))
    return D

def job(a): zz,xt,ts,n = a; return (zz,xt,n), run(zz,xt,ts,n)

if __name__ == "__main__":
    TS = 960                                        # 38.4 us, divisible by all n below
    ns = (0,1,2,4,8,16,32,64)
    plan = [(zz,xt,TS,n) for zz in (0.9,54.0) for xt in (0.0,0.045) for n in ns]
    with ProcessPoolExecutor(12) as p: res = dict(p.map(job, plan))
    for zz in (0.9,54.0):
        print(f"ZZ {zz} kHz, total {TS*rc.STEP_US:.1f} us")
        print("  n_pulses:        " + "".join(f"{n:8d}" for n in ns))
        for xt in (0.0,0.045):
            tag = "xt=0 (ZZ)" if xt==0 else "xt=4.5% (CR)"
            print(f"  {tag:12s} D " + "".join(f"{res[(zz,xt,n)]:8.4f}" for n in ns))
