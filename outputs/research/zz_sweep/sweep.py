import sys, time, json
sys.path.insert(0, "scripts/research")
import numpy as np, rate_convergence as rc, test_validity as tv, shots_to_distinguish as std
from concurrent.futures import ProcessPoolExecutor
def job(zz, xt, tls):
    r = tv.setup(zz, xt, tls)
    n = r["ctx"]["shots"]
    lam_shift = tv.fit_shift(r["ctx"], r["p_f"], r["fitted"])  # 2n min KL with free shift, from F's exact probabilities
    return zz, xt, r["lambda"], r["power"], r["fitted"]["zeta_rad_us"]/r["ctx"]["zeta"], lam_shift
if __name__ == "__main__":
    _, tls = rc.calibrate_density()
    cases = [(z, x) for x in (0.014, 0.045) for z in (0.3, 1, 3, 10, 20, 54, 100)]
    t = time.time(); out = []
    with ProcessPoolExecutor(12) as p:
        for zz, xt, lam, pw, ratio, ls in p.map(job, *zip(*cases), [tls]*len(cases)):
            print(f"xt {xt} ZZ {zz:6.1f} kHz: ratio {ratio:.3f}  lambda {lam:8.2f} power {pw:.3f}  lambda(S+shift) {ls:8.2f}", flush=True)
            out.append(dict(zz=zz, xt=xt, ratio=ratio, lam=lam, power=pw, lam_shift=ls))
    json.dump(out, open(f"{sys.argv[1]}/sweep.json", "w"), indent=1)
    print(f"{time.time()-t:.0f} s")
