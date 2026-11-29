import sys, math
sys.path.insert(0, "scripts/research")
import numpy as np, rate_convergence as rc
from core.attack_simulation.pulse_shape import PulseShape
from core.experimental_isolation_physics.transmon_cluster import ClusterDrive
for zz in (0.9, 54.0):
  for xt in (0.014, 0.045):
    ch = rc.Chain("adjacent", zz, xt); ch.set_relaxation(); c = ch.cluster; cal = ch.calibration
    d = ClusterDrive(ch.n, 0.0, rc.STEP_US, cal.amplitude_scale*math.pi, PulseShape("gaussian"), drag_us=cal.drag_us)
    U = c.unitary(0.0, rc.STEP_US, (d,))
    # tilt: M 0->1 amplitude, N starting in 0 (ends mostly in 1)
    a00, a10 = ch.labels_with(0,0), ch.labels_with(1,0); a01, a11 = ch.labels_with(0,1), ch.labels_with(1,1)
    tilt = math.hypot(abs(U[a11, a00]), abs(U[a10, a00]))
    # hand: first order, |c| = (xt/2)|int (Omega + i beta dOmega) e^{i Delta t} dt|, Delta = 2pi*100 MHz
    T = rc.STEP_US; u = np.linspace(0, 1, 200001); t = u*T; sh = PulseShape("gaussian")
    om = cal.amplitude_scale*math.pi*sh.density(u)/T; dom = cal.amplitude_scale*math.pi*sh.slope(u)/T**2
    D = rc.TWO_PI*(rc.ADJACENT["M"]-rc.ADJACENT["N"])*1e3
    I = np.trapezoid((om + 1j*cal.drag_us*dom)*np.exp(1j*D*t), t)
    I0 = np.trapezoid(om*np.exp(1j*D*t), t)
    edge = om[1]*2/D  # two edges, each ~ Omega_edge/Delta
    print(f"ZZ {zz} xt {xt}: sim tilt {tilt:.3e}  hand {xt/2*abs(I):.3e} (no DRAG {xt/2*abs(I0):.3e}, edge bound {xt/2*edge:.3e})")
