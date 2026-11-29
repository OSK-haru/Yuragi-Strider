import sys
sys.path.insert(0, "scripts/research")
import numpy as np, rate_convergence as rc, test_validity as tv
_, tls = rc.calibrate_density()
r = tv.setup(54.0, 0.014, tls); c, f = r["ctx"], r["fitted"]
z, d, g = f["zeta_rad_us"], f["m_decay_rate"], f["n_t1_rate"]
base = tv.s_probabilities(c, z, d, g, 0.0)
for dz in (0.01, 0.03):
    a = tv.s_probabilities(c, z + 2*dz, d, g, 0.0); b = tv.s_probabilities(c, z, d, g, dz)
    print(f"dz {dz}: |S(z+2dz)-S(shift dz)| max {np.abs(a-b).max():.2e}, change vs base {np.abs(a-base).max():.2e}")
# residual structure F - S
res = r["p_f"] - base; n = c["shots"]
print("points", len(res), "shots/pt", n, "max |res|", np.abs(res).max(), "stat err", np.sqrt(0.25/n))
t = c["t"][c["t"] > 0]
half = len(res)//2
for name, rr in (("x", res[:half]), ("y", res[half:])):
    idx = np.linspace(0, half-1, 8).astype(int)
    print(name, " ".join(f"{t[i]:.0f}us:{rr[i]*1e3:+.2f}" for i in idx), "(x1e-3)")
