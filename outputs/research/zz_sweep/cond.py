import sys, math
sys.path.insert(0, "scripts/research")
import numpy as np, rate_convergence as rc, dd_spacing as dd
from core.attack_simulation.pulse_shape import PulseShape
from core.experimental_isolation_physics.transmon_cluster import ClusterDrive
shift = rc.detuning_shifts(workloads=dd.WORKLOADS)[0]
for zz, xt in ((54.0, 0.0), (54.0, 0.014), (54.0, 0.045), (10.0, 0.014), (0.9, 0.045)):
    ch = rc.Chain("adjacent", zz, xt, shift); ch.set_relaxation(); c = ch.cluster; cal = ch.calibration
    d = ClusterDrive(ch.n, 0.0, rc.STEP_US, cal.amplitude_scale*math.pi, PulseShape("gaussian"), drag_us=cal.drag_us)
    U = c.unitary(0.0, rc.STEP_US, (d,))
    L = ch.labels_with
    # N's 2x2 block for each M state (M=0,1), N levels 0,1
    blocks = [U[np.ix_([L(m,0), L(m,1)], [L(m,0), L(m,1)])] for m in (0, 1)]
    # relative N rotation between M branches: W = B1^dag B0 (unitary part), angle = 2 acos(|tr W|/2)
    W = blocks[1].conj().T @ blocks[0]
    rel = 2*math.acos(min(1.0, abs(np.trace(W))/2))
    D = rc.TWO_PI*((rc.ADJACENT["M"] + shift/1e3) - rc.ADJACENT["N"])*1e3   # rad/us
    j = rc.TWO_PI*ch.j_mhz; a = rc.TWO_PI*rc.ALPHA["M"]
    hand = 2 * xt * math.pi * (j/D) * (a/(D + a))     # difference of +-eps
    node = (math.pi / rel / 5) if rel else math.inf   # us, 5 pulses per us; overlap |cos(k rel/2)|
    print(f"ZZ {zz:5.1f} xt {xt}: J {ch.j_mhz:.3f} MHz  relative N angle per pulse sim {rel:.3e}, hand {abs(hand):.3e}  -> node at {node:.0f} us")
