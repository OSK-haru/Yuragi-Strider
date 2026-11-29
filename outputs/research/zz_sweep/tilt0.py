import sys, math
sys.path.insert(0, "scripts/research")
import numpy as np, rate_convergence as rc
from core.attack_simulation.pulse_shape import PulseShape
from core.experimental_isolation_physics.transmon_cluster import ClusterDrive
def amp(zz, xt):
    ch = rc.Chain("adjacent", zz, xt); ch.set_relaxation(); c = ch.cluster; cal = ch.calibration
    d = ClusterDrive(ch.n, 0.0, rc.STEP_US, cal.amplitude_scale*math.pi, PulseShape("gaussian"), drag_us=cal.drag_us)
    U = c.unitary(0.0, rc.STEP_US, (d,))
    return U[ch.labels_with(1,1), ch.labels_with(0,0)], U[ch.labels_with(1,0), ch.labels_with(0,0)], ch.j_mhz
for zz in (0.9, 10.0, 54.0):
    j0 = amp(zz, 0.0); j1 = amp(zz, 0.014); j2 = amp(zz, 0.045)
    print(f"ZZ {zz}: J {j0[2]:.3f} MHz | xt0 |M flip| {abs(j0[0]):.2e},{abs(j0[1]):.2e} | xt.014 {abs(j1[0]):.2e} | xt.045 {abs(j2[0]):.2e} | xt-part .014 {abs(j1[0]-j0[0]):.2e} .045 {abs(j2[0]-j0[0]):.2e}")
