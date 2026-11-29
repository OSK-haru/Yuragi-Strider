"""Where does the simple model S depart from the full pulse-level model F?  Step 1: the null test.

F  = Part A of rate_convergence.py: M coupled to the neighbour N (3-level transmons, Lindblad, calibrated 40 ns
     DRAG X pulses on N's line, optional drive crosstalk), M's coherence read from the dressed populations.
S  = the model a user would write down from the two numbers T_phi and ZZ:
     A1  M dephases at a constant rate 1/T_phi (M has no T1 of its own in F either; its TLS add one outside)
     A2  N is a classical 0/1 variable n(t)
     A3  N's X pulse flips n instantly, at the middle of the 40 ns pulse
     A4  N only shifts M's frequency by the static ZZ zeta (E11 - E10 - E01 + E00 of F's dressed energies);
         no |2>, no exchange
     A5  N's pulse does not drive M (no crosstalk)
     A6  one neighbour (product with the rest)
     N relaxes 1 -> 0 at 1/T1 (the same rate F gives N).
     S is computed exactly: v_k(t) = E[exp(i zeta int n dt) ; n(t) = k], dv1/dt = (i zeta - g) v1,
     dv0/dt = g v1, a flip swaps v0 and v1.  Sign: with N in |1>, rho[(0,1),(1,1)] ~ exp(+i zeta t).
     Echo: an ideal pi on M conjugates every v_k; F takes the conjugate at readout, so S does too.
     S runs on F's 40 ns grid as a 2 x 2 linear map, through the same evolve() as F.
Null test: on the Part A conditions, how far apart are the two curves, max |C_F - C_S|?  For a pulsed
neighbour F depends on the kick phase (fractional part of M-N detuning x period), which no device value fixes:
D is reported as the median and maximum over rc.detuning_shifts(), and the median of the first half as a check.
The F curves are noiseless; this measures model difference only, not what shots could resolve (step 2).

Run from the repo root:  python scripts/research/simple_vs_full.py [--quick]
"""

from __future__ import annotations

import json
import math
import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")   # one process per core: threaded BLAS would oversubscribe
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import rate_convergence as rc  # noqa: E402

OUT = rc.OUT.parent / "simple_vs_full"


class SimpleChain:
    """S as a two-component linear system on the same 40 ns grid, so F's evolve() drives it unchanged.

    v = (v0, v1), v_k = E[exp(i zeta int n dt) ; n = k]: dv1/dt = (i zeta - g) v1, dv0/dt = g v1 over a step;
    a pulse step is half a step, the instant flip (swap), half a step.  M's own dephasing is applied at readout.
    """

    def __init__(self, zeta: float, g: float = 1.0 / rc.T1_MEDIAN_US):

        def idle(tau):
            lam = 1j * zeta - g
            rot = np.exp(lam * tau)
            return np.array([[1.0, g * (rot - 1.0) / lam], [0.0, rot]], dtype=complex)

        half = idle(rc.STEP_US / 2)
        self.step = idle(rc.STEP_US)
        self.pulse = half @ np.array([[0.0, 1.0], [1.0, 0.0]]) @ half
        self._powers = rc.Chain._binary_powers(self.step)
        self._period_powers: dict[int, list[np.ndarray]] = {}

    _apply = staticmethod(rc.Chain._apply)
    _binary_powers = staticmethod(rc.Chain._binary_powers)
    advance = rc.Chain.advance
    periods = rc.Chain.periods


def simple_curves(zeta: float, workload: dict, t2_delays: np.ndarray, echo_delays: np.ndarray,
                  t1_delays: np.ndarray, dephase: float = 1.0 / rc.TPHI_US, g: float = 1.0 / rc.T1_MEDIAN_US) -> dict:
    """S's Ramsey, echo and T1 curves, averaged over the same start states and offsets as F; ``dephase`` is M's
    constant dephasing rate (1/us) and ``g`` N's relaxation rate, the device values unless a fit moves them."""
    chain = SimpleChain(zeta, g)
    n_levels = [0, 1] if workload.get("static_mixed") else [0]
    period = workload.get("period_us")
    offsets = workload.get("offsets_steps") or (  # a caller may fix the pulses' start steps
        [int(round(k * period / rc.STEP_US / rc.OFFSETS)) for k in range(rc.OFFSETS)] if period else [0])
    t2_steps = [int(round(t / rc.STEP_US)) for t in t2_delays]
    echo_half = [int(round(t / 2 / rc.STEP_US)) for t in echo_delays]
    coh = np.zeros(len(t2_steps), dtype=complex)
    echo = np.zeros(len(echo_half), dtype=complex)
    weight = 1.0 / (len(n_levels) * len(offsets))
    for n0 in n_levels:
        for off in offsets:
            schedule = (int(round(period / rc.STEP_US)), off) if period else None
            start = np.array([1.0 - n0, float(n0)], dtype=complex)
            v, t = start, 0
            for i, s in enumerate(t2_steps):
                v = rc.evolve(chain, v, schedule, t, s)
                t = s
                coh[i] += weight * v.sum() * math.exp(-dephase * s * rc.STEP_US)
            v, t = start, 0
            for i, h in enumerate(echo_half):
                v = rc.evolve(chain, v, schedule, t, h)
                t = h
                end = rc.evolve(chain, np.conj(v), schedule, h, 2 * h)
                echo[i] += weight * np.conj(end.sum()) * math.exp(-dephase * 2 * h * rc.STEP_US)
    return {"coh": coh, "echo": echo, "p1": np.ones(len(t1_delays))}


def task(zz: float, xt: float, shift: float, names: tuple[str, ...], keep_curves: bool = False,
         chain: rc.Chain | None = None, workloads: dict | None = None) -> dict:
    """One chain (one setup and calibration), every listed workload: F against S, max |difference| of each curve
    (and both sets of curves with ``keep_curves``); ``workloads`` maps names to workloads (default rc.WORKLOADS)."""
    if chain is None:                                           # a caller may pass the calibrated chain
        chain = rc.Chain("adjacent", zz, xt, shift)
        chain.set_relaxation()
    zeta = rc.TWO_PI * chain.zz_mn_khz / 1e3                     # rad / us
    t2 = rc.beat_safe_grid(chain.zz_mn_khz, rc.T2_DELAYS[-1], len(rc.T2_DELAYS), rc.STEP_US)
    ec = rc.beat_safe_grid(chain.zz_mn_khz, rc.ECHO_DELAYS[-1], len(rc.ECHO_DELAYS), 2 * rc.STEP_US)
    out = {}
    for name in names:
        workload = (workloads or dict(rc.WORKLOADS))[name]
        f = rc.curves(chain, workload, rc.T1_DELAYS, t2, ec)
        s = simple_curves(zeta, workload, f["t2_delays"], f["echo_delays"], f["t1_delays"])
        out[name] = {"ramsey": float(np.max(np.abs(f["coh"] - s["coh"]))),
                     "echo": float(np.max(np.abs(f["echo"] - s["echo"]))),
                     "t1": float(np.max(np.abs(f["p1"] - s["p1"]))), "zz_mn_khz": chain.zz_mn_khz}
        if keep_curves:
            out[name].update(F=f, S=s, zeta=zeta)
    return out


def main() -> None:
    quick = "--quick" in sys.argv
    sweep = "--xt-sweep" in sys.argv          # crosstalk across and beyond the measured 0.16-4.5 %
    OUT.mkdir(parents=True, exist_ok=True)
    xts = (0.0016, 0.005, 0.01, 0.02, 0.045, 0.1, 0.2) if sweep else (0.0, rc.CROSSTALK)
    shifts = rc.detuning_shifts()
    pulsed = tuple(n for n, w in rc.WORKLOADS if "period_us" in w and not (quick and w["period_us"] == 1.0))
    still = tuple(n for n, w in rc.WORKLOADS if "period_us" not in w)
    jobs = {}
    began = time.time()
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as pool:
        for zz in rc.ZZ_KHZ:
            for xt in xts:
                if not xt:                                  # crosstalk only acts while N is driven
                    jobs[(zz, xt, None)] = pool.submit(task, zz, xt, 0.0, still)
                for k, shift in enumerate(shifts):          # no pulse, no kick phase: one shift is enough
                    jobs[(zz, xt, k)] = pool.submit(task, zz, xt, shift, pulsed)
        results = {key: job.result() for key, job in jobs.items()}
    rows = []
    for zz in rc.ZZ_KHZ:
        for xt in xts:
            for name in (still if not xt else ()) + pulsed:
                keys = [(zz, xt, None)] if name in still else [(zz, xt, k) for k in range(len(shifts))]
                per = [results[key][name] for key in keys]
                d = {q: [p[q] for p in per] for q in ("ramsey", "echo", "t1")}
                half = max(1, len(per) // 2)
                row = {"position": "adjacent", "zz_khz": round(per[0]["zz_mn_khz"], 4), "crosstalk": xt,
                       "workload": name, "kick_phases": len(per),
                       **{f"D_{q}_median": float(np.median(v)) for q, v in d.items()},
                       **{f"D_{q}_max": float(np.max(v)) for q, v in d.items()},
                       **{f"D_{q}_median_first_half": float(np.median(v[:half])) for q, v in d.items()},
                       "D_per_phase": d}
                rows.append(row)
                print(f"  ZZ={row['zz_khz']:7.3f} kHz xt={xt:.4f} {name:24s} median [max] over "
                      f"{row['kick_phases']:2d} phases: D_ramsey={row['D_ramsey_median']:.2e} "
                      f"[{row['D_ramsey_max']:.2e}] (first half {row['D_ramsey_median_first_half']:.2e})  "
                      f"D_echo={row['D_echo_median']:.2e} [{row['D_echo_max']:.2e}]  "
                      f"D_T1={row['D_t1_median']:.2e} [{row['D_t1_max']:.2e}]", flush=True)
    print(f"{time.time() - began:.0f} s on {os.cpu_count()} processes")
    name = "crosstalk_sweep.json" if sweep else "null_test.json"
    (OUT / name).write_text(json.dumps(rows, indent=1), encoding="utf-8")
    print("written", OUT / name)


if __name__ == "__main__":
    main()
