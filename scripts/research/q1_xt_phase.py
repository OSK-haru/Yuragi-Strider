"""Question 1: is the detection criterion about the correlation, not about ZZ?  Test it by turning the crosstalk.

q1_node.py found: S's goodness-of-fit test sees the neighbour iff N's two branches (M = 0, 1) beat faster than N
decoheres, omega_0 / (Gamma / 2) > 1 with omega_0 = theta_x / (2 tau), theta_x = the per-pulse conditional
x-rotation (the correlation DD does NOT cancel). ZZ itself (a conditional z phase) is echoed by N's DD.
theta_x = theta_xt + theta_0 + theta_dyn + theta_leak; only theta_xt depends on the crosstalk, and only on its
component along N's drive. So, pre-registered predictions at ZZ 54 kHz (2026-11-26, before running):
  real xt < 0       theta_xt cancels the rest near xt* = -(theta_0 + theta_dyn + theta_leak) / (theta_xt / xt)
                    = -0.40 %: crosstalk present, correlation ~ gone, S not rejected
  imaginary xt      S not rejected even at |xt| = 4.5 %, where real xt gives 1.0. (The mechanism written here before
                    the run, "a conditional y-rotation", was wrong: see the result below.)
The Stark shift of M (Q1's bias of the fitted ZZ) depends on |xt|^2 only, so it stays, silently.

Measured: test_validity.setup (question 1's exact test: ramsey_xy, 100 000 shots, kingston readout errors, TLS)
and the per-pulse conditional rotation vector of the calibrated pulse (x, y) from N's 2 x 2 blocks.

Result 2026-11-26 (outputs/research/zz_sweep/q1_xt_phase.log): every prediction held. Power 0.050 at xt -0.2/-0.4/
-0.6 % (fitted M decay x1.000 at -0.4 %, below xt = 0's x1.028); -1.4 % 0.088 against +1.4 % 0.625 (same |xt|);
imaginary 1.4 % and 4.5 % 0.051 against real 0.625 and 1.000. The measured per-pulse conditional x plus theta_leak
matches the prediction at every xt (e.g. -1.74e-3 vs -1.75e-3 at -1.4 %), so theta_x is linear in Re(xt) across
the sign. Imaginary crosstalk leaves both the conditional x and y unchanged: the quadrature part of N's drive
element (r_m - i x e_m) TILTS N's drive axis by a branch-dependent angle, and for a pi pulse an axis tilt is a
z-rotation error, i.e. a conditional phase like ZZ, which N's DD echoes away. Only the in-phase part changes the
rotation ANGLE, the one correlation DD accumulates. The Stark shift of M (fitted ZZ x1.02 at 4.5 % either phase)
stays, silently.

Run from the repo root:  python scripts/research/q1_xt_phase.py
"""

from __future__ import annotations

import json
import math
import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy.linalg import expm, logm

sys.path.insert(0, str(Path(__file__).resolve().parent))

import dd_spacing as dd  # noqa: E402
import q1_node as qn  # noqa: E402
import rate_convergence as rc  # noqa: E402
import test_validity as tv  # noqa: E402
from core.attack_simulation.pulse_shape import PulseShape  # noqa: E402
from core.experimental_isolation_physics.transmon_cluster import ClusterDrive  # noqa: E402

ZZ = 54.0
XTS = [0.0, 0.014, 0.045, -0.014, -0.045, -0.004, -0.002, -0.006, 0.014j, 0.045j]
SX = np.array([[0, 1], [1, 0]], complex)
SY = np.array([[0, -1j], [1j, 0]])
XPI = expm(-1j * math.pi / 2 * SX)


def cond_vector(zz: float, xt: complex, shift: float) -> np.ndarray:
    ch = rc.Chain("adjacent", zz, xt, shift)
    ch.set_relaxation()
    c, cal, L = ch.cluster, ch.calibration, ch.labels_with
    d = ClusterDrive(ch.n, 0.0, rc.STEP_US, cal.amplitude_scale * math.pi, PulseShape("gaussian"), drag_us=cal.drag_us)
    u = c.unitary(0.0, rc.STEP_US, (d,))
    vecs = []
    for m in (0, 1):
        b = u[np.ix_([L(m, 0), L(m, 1)], [L(m, 0), L(m, 1)])]
        r = (b / np.sqrt(np.linalg.det(b))) @ XPI.conj().T
        r = r if np.real(np.trace(r)) > 0 else -r
        h = 1j * logm(r)
        vecs.append(np.array([np.real(np.trace(h @ SX)), np.real(np.trace(h @ SY))]))
    return vecs[1] - vecs[0]


def job(args):
    xt, tls = args
    shift = rc.detuning_shifts(workloads=dd.WORKLOADS)[0]
    v = cond_vector(ZZ, xt, shift)
    r = tv.setup(ZZ, xt, tls)
    return {"xt_re": float(np.real(xt)), "xt_im": float(np.imag(xt)), "cond_x": float(v[0]), "cond_y": float(v[1]),
            "power": r["power"], "lambda": r["lambda"], "zeta_ratio": r["fitted"]["zeta_rad_us"] / r["ctx"]["zeta"],
            "decay_ratio": r["fitted"]["m_decay_rate"] / (1 / rc.TPHI_US + 0.5 * tls)}


def predict(xt: complex, shift: float) -> dict:
    t = qn.terms(ZZ, float(np.real(xt)), shift)
    t_im = qn.terms(ZZ, float(np.imag(xt)), shift)["th_xt"]           # the y-part, same size per unit crosstalk
    zeta = rc.TWO_PI * ZZ / 1e3
    leak_im = t_im * zeta * (qn.TAU - rc.STEP_US) / 2.0
    lo, hi = sorted((t["th_xt"] + 2 * t["th_0"] + t["th_leak"] - abs(leak_im),
                     t["th_xt"] + 2 * t["th_0"] + t["th_leak"] + abs(leak_im)))
    gamma = 1.0 / rc.TPHI_US + 0.5 / rc.T1_MEDIAN_US
    ratio = [abs(x) / (2 * qn.TAU) / (gamma / 2) for x in (lo, hi)]
    return {"theta_x_pred": [lo, hi], "ratio_pred": sorted(ratio) if lo * hi > 0 else [0.0, max(ratio)]}


def main() -> None:
    _, tls = rc.calibrate_density()
    shift = rc.detuning_shifts(workloads=dd.WORKLOADS)[0]
    with ProcessPoolExecutor(max_workers=len(XTS)) as pool:
        res = list(pool.map(job, [(xt, tls) for xt in XTS]))
    rows = []
    print(f"ZZ {ZZ} kHz, DD tau 0.2 us; prediction: theta_x and omega0/(Gamma/2) (range when the y-leak sign is open)")
    print("  crosstalk        pred theta_x            pred ratio     | sim cond x   sim cond y  | S power  fitted ZZ  decay")
    for xt, r in zip(XTS, res):
        p = predict(xt, shift)
        rows.append({**r, **p})
        label = f"{np.real(xt) * 100:+.1f}%" if not np.imag(xt) else f"{np.imag(xt) * 100:.1f}% x i"
        th = p["theta_x_pred"]
        th_s = f"{th[0]:+.2e}" if abs(th[1] - th[0]) < 1e-12 else f"{th[0]:+.2e}..{th[1]:+.2e}"
        rt = p["ratio_pred"]
        print(f"  {label:12s}  {th_s:22s}  {rt[0]:.2f}..{rt[1]:.2f}     | {r['cond_x']:+.3e}  {r['cond_y']:+.3e} |"
              f" {r['power']:.3f}   x{r['zeta_ratio']:.3f}   x{r['decay_ratio']:.3f}")
    out = rc.OUT.parent / "zz_sweep"
    (out / "q1_xt_phase.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
