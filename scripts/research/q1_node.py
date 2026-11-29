"""Question 1: the first coherence node of M under the neighbour's DD, by hand, and when it is visible to S's test.

Picture: under N's DD (X every tau = 0.2 us), N's pulse turns N by an angle that depends on M's state, so N's two
branches (M = 0, 1) drift apart by theta per pulse; M's coherence is the overlap of the two branches.

Per-pulse conditional x-rotation, terms found 2026-11-26 (Delta = w_M - w_N, T = 40 ns pulse, zeta = ZZ in rad/us):
  theta_xt   crosstalk cross-resonance: 2 pi xt (J/Delta) alpha_M / (Delta + alpha_M)
  theta_0    static dressing (no crosstalk needed): pi (r_1 - r_0), N's own line element on its 0-1 transition with
             M in m, r_1 - r_0 = J^2 [2/(Delta (Delta - alpha_N)) - 1/(Delta + alpha_M)^2 - 1/(Delta - alpha_N)^2]
             (equals the cluster's exact static element, transmon_cluster.drive_element, to 0.1 %)
  theta_dyn  the pulse dynamics add the same again: measured 0.95-1.05 x theta_0 at ZZ 0.9-54 kHz, independent of
             the pulse length over 40-160 ns. EMPIRICAL: not derived.
  theta_leak during the pulse the ZZ detunes N in branch M = 1, which leaves a y error eps_y = kappa zeta T
             (kappa = (1/T) int sin(theta(t)) dt = 0.4731 for this Gaussian, 2/pi for a square pulse); DD cancels a
             y error, but the ZZ precession zeta (tau - T) between pulses turns half of it into x:
             theta_leak = eps_y zeta (tau - T) / 2
  (a second-order off-resonance term 0.149 (zeta T)^2 is below 1 % here and left out)
Checked on N's 2 x 2 blocks: blocks + precession between pulses reproduce the closed 9-level node exactly; without
the precession the node is 6 % later at ZZ 54 kHz (theta_leak).

Closed node: pi tau / theta. With N's decoherence (T1, T_phi) the branch overlap is a damped oscillator,
  c'' + Gamma c' + omega_0^2 c = 0,  omega_0 = theta / (2 tau),  Gamma = 1/T_phi,N + 1/(2 T1,N)
(N's dephasing damps the branch difference; under DD, N's T1 acts symmetrically), so the first zero is at
  t = [pi - atan(2 omega' / Gamma)] / omega',  omega' = sqrt(omega_0^2 - Gamma^2 / 4),
and there is NO node when omega_0 <= Gamma / 2 (overdamped): the beat becomes plain extra decay, which S can absorb.
Checked: the dissipative 2 x 2 model gives 284 us at ZZ 54 kHz / 1.4 %, F with relaxation 284 us, this formula 280.

Run from the repo root:  python scripts/research/q1_node.py
"""

from __future__ import annotations

import json
import math
import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import dd_spacing as dd  # noqa: E402
import rate_convergence as rc  # noqa: E402

TAU = 0.2
KAPPA = 0.4731
SWEEP = Path(rc.OUT.parent / "zz_sweep" / "sweep.json")
CLOSED = {(54.0, 0.014): 196.0, (54.0, 0.045): 72.0, (10.0, 0.014): 540.0, (10.0, 0.045): 180.0, (0.9, 0.045): 608.0}


def terms(zz: float, xt: float, shift: float) -> dict:
    ch = rc.Chain("adjacent", zz, xt, shift)
    delta = rc.TWO_PI * ((rc.ADJACENT["M"] + shift / 1e3) - rc.ADJACENT["N"]) * 1e3
    j, am, an = rc.TWO_PI * ch.j_mhz, rc.TWO_PI * rc.ALPHA["M"], rc.TWO_PI * rc.ALPHA["N"]
    zeta, t = rc.TWO_PI * ch.zz_mn_khz / 1e3, rc.STEP_US
    th_xt = 2.0 * math.pi * xt * (j / delta) * am / (delta + am)
    th_0 = math.pi * j * j * (2.0 / (delta * (delta - an)) - 1.0 / (delta + am) ** 2 - 1.0 / (delta - an) ** 2)
    th_leak = KAPPA * zeta * t * zeta * (TAU - t) / 2.0
    return {"th_xt": th_xt, "th_0": th_0, "th_leak": th_leak}


def node(theta: float, gamma: float) -> tuple[float, float]:
    """(closed node, damped node or inf if overdamped) in us."""
    closed = math.pi * TAU / abs(theta)
    w0 = abs(theta) / (2.0 * TAU)
    if w0 <= gamma / 2.0:
        return closed, math.inf
    w = math.sqrt(w0 * w0 - gamma * gamma / 4.0)
    return closed, (math.pi - math.atan(2.0 * w / gamma)) / w


def main() -> None:
    shift = rc.detuning_shifts(workloads=dd.WORKLOADS)[0]
    gamma = 1.0 / rc.TPHI_US + 0.5 / rc.T1_MEDIAN_US
    sweep = json.loads(SWEEP.read_text(encoding="utf-8"))
    print(f"N's damping Gamma = 1/T_phi + 1/(2 T1) = {gamma:.3e}/us; overdamped (no node) when theta < "
          f"{gamma * TAU:.2e} rad per pulse")
    print("  xt     ZZ[kHz]  theta: old (xt only)  derived (xt+0+leak)  +empirical dyn | closed node: derived  +dyn  sim"
          " | damped node (+dyn)  omega0/(Gamma/2) | S power (sweep)")
    rows = []
    for r in sweep:
        zz, xt = float(r["zz"]), float(r["xt"])
        t = terms(zz, xt, shift)
        derived = t["th_xt"] + t["th_0"] + t["th_leak"]
        full = derived + t["th_0"]                       # theta_dyn ~ theta_0 (empirical)
        c_der, _ = node(derived, gamma)
        c_full, damped = node(full, gamma)
        ratio = (abs(full) / (2 * TAU)) / (gamma / 2)
        sim = CLOSED.get((zz, xt))
        rows.append({"zz_khz": zz, "xt": xt, **t, "theta_derived": derived, "theta_full": full,
                     "closed_node_derived_us": c_der, "closed_node_full_us": c_full, "closed_node_sim_us": sim,
                     "damped_node_us": damped, "underdamping_ratio": ratio, "power": r["power"]})
        print(f"  {xt:.3f}  {zz:6.1f}   {t['th_xt']:.3e}           {derived:.3e}            {full:.3e}   |"
              f" {c_der:7.0f} {c_full:7.0f} {sim if sim else '':>6} | {damped:9.0f}         {ratio:5.2f}"
              f"            | {r['power']:.3f}")
    (rc.OUT.parent / "zz_sweep" / "q1_node.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
