import sys, time
sys.path.insert(0, "scripts/research")
import rate_convergence as rc, test_validity as tv
from concurrent.futures import ProcessPoolExecutor
if __name__ == "__main__":
    _, tls = rc.calibrate_density()
    cases = [(54.0, 0.0), (54.0, 0.014), (0.9, 0.0), (0.9, 0.045)]
    t = time.time()
    with ProcessPoolExecutor(4) as p:
        for (zz, xt), r in zip(cases, p.map(tv.setup, *zip(*cases), [tls]*4)):
            print(f"ZZ {zz} xt {xt}: lambda {r['lambda']:.2f} power {r['power']:.3f} zeta ratio {r['fitted']['zeta_rad_us']/r['ctx']['zeta']:.4f}", flush=True)
    print(f"{time.time()-t:.0f} s")
