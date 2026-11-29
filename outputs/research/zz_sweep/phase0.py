import sys, math
sys.path.insert(0, "scripts/research")
import numpy as np, rate_convergence as rc, test_validity as tv, shots_to_distinguish as std, nonstationary_test as nst, simple_vs_full as svf
from scipy import optimize
from concurrent.futures import ProcessPoolExecutor
def probs(c, z, d, g, ph):
    s = svf.simple_curves(z, c["workload"], c["t"], c["times"]["echo"], c["times"]["t1"], dephase=d, g=g)
    return std.readout(tv.CURVE, s["coh"] * np.exp(1j*ph) * c["tls"], nst.SPAM)[c["keep"]]
def job(zz, xt, tls):
    r = tv.setup(zz, xt, tls); c, f = r["ctx"], r["fitted"]; n = c["shots"]
    def obj(x):
        p = probs(c, x[0], math.exp(x[1]), math.exp(x[2]), x[3])
        return math.inf if (p <= 0).any() or (p >= 1).any() else 2*n*std.kl(r["p_f"], p)
    best = None
    for ph0 in (-0.05, 0.0, 0.05):
        x0 = [f["zeta_rad_us"], math.log(f["m_decay_rate"]), math.log(f["n_t1_rate"]), ph0]
        sim = np.array([x0] + [list(np.array(x0) + np.eye(4)[i]*s) for i, s in enumerate((0.02*x0[0], .1, .1, .02))])
        o = optimize.minimize(obj, x0, method="Nelder-Mead", options={"initial_simplex": sim, "maxiter": 6000, "xatol": 1e-7, "fatol": 1e-6})
        if best is None or o.fun < best.fun: best = o
    return zz, xt, r["lambda"], best.fun, best.x[3], best.x[0]/c["zeta"]
if __name__ == "__main__":
    _, tls = rc.calibrate_density()
    cases = [(54.0, 0.014), (100.0, 0.014), (10.0, 0.045), (54.0, 0.045), (0.9, 0.045)]
    with ProcessPoolExecutor(5) as p:
        for zz, xt, lam, lph, ph, ratio in p.map(job, *zip(*cases), [tls]*len(cases)):
            print(f"ZZ {zz} xt {xt}: lambda S {lam:.2f} -> S+phase0 {lph:.2f}, phase0 {ph*1e3:+.2f} mrad, zeta ratio {ratio:.4f}", flush=True)
