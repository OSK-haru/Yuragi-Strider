import sys
sys.path.insert(0, "scripts/research")
import numpy as np, rate_convergence as rc, simple_vs_full as svf, dd_spacing as dd
from concurrent.futures import ProcessPoolExecutor
def curve(zz, xt):
    shift = rc.detuning_shifts(workloads=dd.WORKLOADS)[0]
    r = svf.task(zz, xt, shift, ("dd",), keep_curves=True, workloads={"dd": {"period_us": 0.2}})["dd"]
    return r["F"]["t2_delays"], r["F"]["coh"], r["S"]["coh"]
if __name__ == "__main__":
    cases = [(54.0, 0.0), (54.0, 0.014), (0.9, 0.0), (0.9, 0.045)]
    with ProcessPoolExecutor(4) as p: res = dict(zip(cases, p.map(curve, *zip(*cases))))
    np.save(sys.argv[1] + "/ratio.npy", {str(k): v for k, v in res.items()}, allow_pickle=True)
    for zz, xt in ((54.0, 0.014), (0.9, 0.045)):
        t, c1, _ = res[(zz, xt)]; _, c0, _ = res[(zz, 0.0)]
        q = c1 / c0
        print(f"ZZ {zz} xt {xt}: t = {len(t)} points to {t[-1]:.0f} us")
        idx = np.linspace(1, len(t)-1, 10).astype(int)
        print("  t     " + " ".join(f"{t[i]:7.0f}" for i in idx))
        print("  |c1|/|c0|-1 " + " ".join(f"{abs(q[i])-1:+.1e}" for i in idx))
        print("  phase  " + " ".join(f"{np.angle(q[i]):+.1e}" for i in idx))
        print("  |c0|  " + " ".join(f"{abs(c0[i]):7.3f}" for i in idx))
