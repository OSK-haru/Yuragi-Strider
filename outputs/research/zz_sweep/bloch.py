import sys
sys.path.insert(0, "scripts/research")
import numpy as np, rate_convergence as rc, dd_spacing as dd
from concurrent.futures import ProcessPoolExecutor
def run(zz, xt):
    shift = rc.detuning_shifts(workloads=dd.WORKLOADS)[0]
    ch = rc.Chain("adjacent", zz, xt, shift); ch.set_relaxation()
    steps = np.arange(0, 16001, 250)  # to 640 us
    vec, t, rows = ch.initial("plus", 0), 0, []
    for s in steps:
        vec = rc.evolve(ch, vec, (5, 0), t, s); t = s
        rho = ch.to_lab(vec, s*rc.STEP_US).reshape(ch.dim, ch.dim, order="F")
        p1, coh = ch.readout(ch.to_lab(vec, s*rc.STEP_US))
        pn1 = sum(rho[i, i].real for i, l in enumerate(ch.cluster.labels) if l[ch.n] == 1)
        rows.append((s*rc.STEP_US, p1, abs(coh), pn1))
    return rows
if __name__ == "__main__":
    cases = [(54.0, 0.0), (54.0, 0.014), (0.9, 0.0), (0.9, 0.045)]
    with ProcessPoolExecutor(4) as p:
        for case, rows in zip(cases, p.map(run, *zip(*cases))):
            print(case)
            print("  t   " + " ".join(f"{r[0]:6.0f}" for r in rows[::8]))
            print("  p1  " + " ".join(f"{r[1]:6.3f}" for r in rows[::8]))
            print("  |c| " + " ".join(f"{r[2]:6.3f}" for r in rows[::8]))
            print("  pN1 " + " ".join(f"{r[3]:6.3f}" for r in rows[::8]))
