import sys
sys.path.insert(0, "scripts/research")
import numpy as np, rate_convergence as rc, dd_spacing as dd
from concurrent.futures import ProcessPoolExecutor
def run(zz, xt):
    shift = rc.detuning_shifts(workloads=dd.WORKLOADS)[0]
    ch = rc.Chain("adjacent", zz, xt, shift); ch.set_relaxation()
    t2 = rc.beat_safe_grid(ch.zz_mn_khz, rc.T2_DELAYS[-1], len(rc.T2_DELAYS), rc.STEP_US)
    out = []
    for off in range(5):  # period 0.2 us = 5 steps; offsets used are round(k*5/8)
        f = rc.curves(ch, {"period_us": 0.2, "offsets_steps": [off]}, rc.T1_DELAYS, t2, rc.ECHO_DELAYS[:2])
        out.append(f["coh"])
    return f["t2_delays"], out, shift
if __name__ == "__main__":
    cases = [(54.0, 0.0), (54.0, 0.014)]
    with ProcessPoolExecutor(2) as p: (t, c0, sh), (_, c1, _) = list(p.map(run, *zip(*cases)))
    print("M shift MHz", sh, " offsets used:", sorted({int(round(k*5/8)) for k in range(8)}))
    idx = [1, 30, 60, 90, 120, 150, 200, 281]
    print("t", [round(t[i]) for i in idx])
    for off in range(5):
        q = c1[off]/c0[off]
        # fit phase slope
        ph = np.unwrap(np.angle(q)); slope = np.polyfit(t, ph, 1)[0]
        print(f"off {off}: |q|-1 " + " ".join(f"{abs(q[i])-1:+.1e}" for i in idx) + f" | phase slope {slope*1e3:.3f} mrad/us = {slope/(2*np.pi)*1e3:.4f} kHz")
