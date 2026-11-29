import sys, math
sys.path.insert(0, "scripts/research")
import numpy as np, rate_convergence as rc, dd_spacing as dd
from core.attack_simulation.pulse_shape import PulseShape
from core.experimental_isolation_physics.transmon_cluster import ClusterDrive
from concurrent.futures import ProcessPoolExecutor
def run(zz, xt):
    shift = rc.detuning_shifts(workloads=dd.WORKLOADS)[0]
    ch = rc.Chain("adjacent", zz, xt, shift); ch.set_relaxation(); c = ch.cluster; cal = ch.calibration
    d = ClusterDrive(ch.n, 0.0, rc.STEP_US, cal.amplitude_scale*math.pi, PulseShape("gaussian"), drag_us=cal.drag_us)
    u0 = c.unitary(0.0, rc.STEP_US, (d,))
    idle = c.unitary(0.0, 0.2 - rc.STEP_US, ())
    K = ch._k; tau = 0.2
    # pulse at t_k = k tau: diag(e^{-iK t}) u0 diag(e^{iK t}); in the frame w = e^{iK t} psi this is a fixed map
    f = np.exp(-1j*K*tau)
    # psi_{k+1} (drive frame) = e^{iK tau} idle_frame ... build lab-step: psi(t+tau) = U(t_k + tau ... ) use direct product
    L = ch.labels_with
    psi = np.zeros(ch.dim, complex); psi[L(0,0)] = psi[L(1,0)] = 1/math.sqrt(2)
    out = []
    for k in range(3200):
        t = k*tau
        ph = np.exp(-1j*K*t)
        psi = (ph[:, None]*u0/ph[None, :]) @ psi   # pulse at t
        psi = idle @ psi                            # idle to t + tau
        if (k+1) % 400 == 0:
            rho = np.outer(psi, psi.conj())
            coh = sum(2*rho[c.label_index([0]+list(l[1:])), i] for i, l in enumerate(c.labels) if l[0] == 1)
            out.append(((k+1)*tau, abs(coh)))
    return out
if __name__ == "__main__":
    cases = [(54.0, 0.0), (54.0, 0.014), (0.9, 0.0), (0.9, 0.045)]
    with ProcessPoolExecutor(4) as p:
        for case, rows in zip(cases, p.map(run, *zip(*cases))):
            print(case, " ".join(f"{t:.0f}us:{v:.3f}" for t, v in rows))
