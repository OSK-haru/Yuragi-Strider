"""Which victim basis leaks into the attacker N, and does it need crosstalk / grow with DD?
N runs DD X-pulses on itself (normal operation). Victim M prepared in |0>,|1>,|+>,|->.
Leakage(basis pair) = trace distance of N's reduced 3x3 state between the two victim preparations.
Compare xt=0 (static ZZ only) vs xt=4.5% (adds drive cross-resonance)."""
import sys, math
sys.path.insert(0, "scripts/research")
import numpy as np, rate_convergence as rc
from concurrent.futures import ProcessPoolExecutor

def prep(ch, kind):
    L = ch.labels_with; psi = np.zeros(ch.dim, complex)
    if kind == "0": psi[L(0,0)] = 1
    elif kind == "1": psi[L(1,0)] = 1
    elif kind == "+": psi[L(0,0)] = psi[L(1,0)] = 1/math.sqrt(2)
    elif kind == "-": psi[L(0,0)] = 1/math.sqrt(2); psi[L(1,0)] = -1/math.sqrt(2)
    return np.outer(psi, psi.conj()).flatten(order="F")

def redN(ch, vec, end_us):
    lab = ch.to_lab(vec, end_us).reshape(ch.dim, ch.dim, order="F"); L = ch.labels_with
    red = np.zeros((3,3), complex)
    for a in range(3):
        for b in range(3):
            for m in range(3): red[a,b] += lab[L(m,a), L(m,b)]
    return red

def run(zz, xt, T_us, n_pulses):
    ch = rc.Chain("adjacent", zz, xt); ch.set_relaxation()
    reds = {}
    total = int(round(T_us/rc.STEP_US))
    for k in ("0","1","+","-"):
        vec = prep(ch, k)
        if n_pulses == 0:
            vec = ch.advance(vec, total); end = total*rc.STEP_US
        else:
            period = max(1, int(round(total/n_pulses)))
            vec = rc.evolve(ch, vec, (period, period-1), 0, n_pulses*period); end = n_pulses*period*rc.STEP_US
        reds[k] = redN(ch, vec, end)
    td = lambda a,b: 0.5*np.sum(np.abs(np.linalg.eigvalsh(reds[a]-reds[b])))
    return td("0","1"), td("+","-")

def job(a): zz,xt,T,n = a; return (zz,xt,n), run(zz,xt,T,n)

if __name__ == "__main__":
    plan = [(zz,xt,T,n) for zz,T in ((0.9,260.0),(54.0,4.4)) for xt in (0.0,0.045) for n in (0,2,4,8,16,32,64)]
    with ProcessPoolExecutor(12) as p: res = dict(p.map(job, plan))
    for zz,T in ((0.9,260.0),(54.0,4.4)):
        print(f"ZZ {zz} kHz, T {T} us")
        print("  n_pulses:            " + "".join(f"{n:8d}" for n in (0,2,4,8,16,32,64)))
        for xt in (0.0,0.045):
            tag = "xt=0" if xt==0 else "xt=4.5%"
            print(f"  {tag:8s} D(|0>,|1>) " + "".join(f"{res[(zz,xt,n)][0]:8.4f}" for n in (0,2,4,8,16,32,64)))
            print(f"  {tag:8s} D(|+>,|->) " + "".join(f"{res[(zz,xt,n)][1]:8.4f}" for n in (0,2,4,8,16,32,64)))
