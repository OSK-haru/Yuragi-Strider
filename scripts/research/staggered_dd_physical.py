"""Staggered DD with a real pulse on M: does the victim's own DD still stop the drive-crosstalk leakage?

staggered_dd.py gave M ideal instantaneous X pulses. Here M's X is a calibrated 40 ns DRAG pulse on M's own line,
like N's, and M's line leaks onto N with the same crosstalk as N's line onto M (both directions, premise: equal).
M's pulse runs at M's carrier, so in N's drive frame (the Chain's) it is not one fixed matrix: each M pulse is the
cluster's propagator at its own start time, taken to and from the drive frame. Check: the same route for N's
pulse reproduces Chain.pulse.

Modes (n of N's CPMG pulses in 38.4 us, each centred in its interval of P steps, as staggered_dd.py):
  N only      M idle
  sync        M's pulse in the same 40 ns step as N's (both drives in one propagator)
  staggered   M's pulse at the start of each interval, i.e. halfway between N's pulses (Niu et al.)
each with M's pulse "ideal" (instantaneous pi, as staggered_dd.py, at the same times) and "physical".
Leakage D = Helstrom trace distance of N's reduced state, M = |0> vs |1>; median [min, max] over KICKS kick phases.

Run from the repo root:  python scripts/research/staggered_dd_physical.py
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

sys.path.insert(0, str(Path(__file__).resolve().parent))

import rate_convergence as rc  # noqa: E402
import staggered_dd as sd  # noqa: E402
from core.attack_simulation.pulse_shape import PulseShape  # noqa: E402
from core.experimental_isolation_physics.pulse_calibration import calibrate_pulse  # noqa: E402
from core.experimental_isolation_physics.transmon_cluster import (  # noqa: E402
    ClusterDrive, TransmonCluster, TransmonSpec, exchange_from_zz,
)
from core.pulse_transmon_network import TransmonExchangeCoupling  # noqa: E402

OUT = rc.OUT.parent / "staggered_dd"
COUNTS = (4, 16, 64)
KICKS = 4
MODES = ("N only", "sync", "staggered")
ZZS, XTS = (0.9, 54.0), (0.0, 0.045)
SHAPE = PulseShape("gaussian")


class TwoLineChain(rc.Chain):
    """rc.Chain (adjacent M - N) with crosstalk both ways and a calibrated X pulse on M's line too."""

    def __init__(self, zz_khz: float, crosstalk: float, m_shift_mhz: float = 0.0):
        freqs = dict(rc.ADJACENT)
        freqs["M"] += m_shift_mhz / 1e3
        names = list(freqs)
        specs = [TransmonSpec(freqs[n], rc.ALPHA[n], 3) for n in names]
        j_mhz = exchange_from_zz((TransmonSpec(freqs["M"], rc.ALPHA["M"], 3),
                                  TransmonSpec(rc.ADJACENT["N"], rc.ALPHA["N"], 3)), zz_khz)
        couplings = [TransmonExchangeCoupling(0, 1, rc.TWO_PI * j_mhz)]
        self.n = 1
        transfers = [(1, 0, complex(crosstalk)), (0, 1, complex(crosstalk))] if crosstalk else []
        self.cluster = TransmonCluster(specs, couplings, transfers)
        self.j_mhz = j_mhz
        self.zz_mn_khz = 1e3 * self.cluster.zz_rad_per_us(0, 1) / rc.TWO_PI
        self.dim = self.cluster.dimension
        self.specs = specs
        self._relax = None
        self._powers = []

    def set_relaxation(self):
        super().set_relaxation()
        self.cal_m = calibrate_pulse(self.cluster, 0, math.pi, rc.STEP_US, SHAPE)
        self.cal_n = self.calibration

    def _drive(self, line: int, step: int) -> ClusterDrive:
        cal = self.cal_m if line == 0 else self.cal_n
        return ClusterDrive(line, step * rc.STEP_US, rc.STEP_US, cal.amplitude_scale * math.pi, SHAPE,
                            drag_us=cal.drag_us)

    def pulse_step(self, vec: np.ndarray, step: int, lines: tuple[int, ...]) -> np.ndarray:
        """One 40 ns grid step starting at ``step`` with the given lines pulsed, in the drive frame."""
        t0, t1 = step * rc.STEP_US, (step + 1) * rc.STEP_US
        p = self.cluster.propagator(t0, t1, tuple(self._drive(line, step) for line in lines), self._relax)
        return self.to_drive(p @ self.to_lab(vec, t0), t1)


def run(ch: TwoLineChain, n: int, mode: str, m_kind: str, m_level: int) -> np.ndarray:
    period = sd.TOTAL_STEPS // n
    n_steps = [period // 2 + k * period for k in range(n)]
    m_steps = {"N only": [], "sync": list(n_steps), "staggered": [k * period for k in range(n)]}[mode]
    events = sorted(set(n_steps) | set(m_steps))
    vec, t = sd.prep(ch, m_level), 0
    for step in events:
        vec = ch.advance(vec, step - t)
        t = step
        n_here, m_here = step in n_steps, step in m_steps
        if m_kind == "ideal" or not m_here:
            if m_here:
                vec = sd.flip_m(ch, vec, step)
            vec = ch.pulse @ vec if n_here else ch.advance(vec, 1)
        else:
            vec = ch.pulse_step(vec, step, (0, 1) if n_here else (0,))
        t = step + 1
    vec = ch.advance(vec, sd.TOTAL_STEPS - t)
    return sd.reduced_n(ch, vec, sd.TOTAL_STEPS * rc.STEP_US)


def job(args):
    zz, xt, n, k = args
    period_us = (sd.TOTAL_STEPS // n) * rc.STEP_US
    ch = TwoLineChain(zz, xt, k / KICKS / period_us)
    ch.set_relaxation()
    vec = np.random.default_rng(1).normal(size=ch.dim ** 2) + 0j
    check = float(np.max(np.abs(ch.pulse_step(vec, 37, (1,)) - ch.to_drive(ch.to_lab(ch.pulse @ vec, 38 * rc.STEP_US),
                                                                           38 * rc.STEP_US))))
    out = {"pulse_check": check}
    for mode in MODES:
        for m_kind in ("ideal", "physical"):
            if mode == "N only" and m_kind == "physical":
                continue
            diff = run(ch, n, mode, m_kind, 0) - run(ch, n, mode, m_kind, 1)
            out[f"{mode}/{m_kind}"] = float(0.5 * np.sum(np.abs(np.linalg.eigvalsh(diff))))
    return (zz, xt, n, k), out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    plan = [(zz, xt, n, k) for zz in ZZS for xt in XTS for n in COUNTS for k in range(KICKS)]
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as pool:
        res = dict(pool.map(job, plan))
    print(f"largest pulse-route check |route - Chain.pulse|: {max(r['pulse_check'] for r in res.values()):.1e}")
    keys = ["N only/ideal", "sync/ideal", "sync/physical", "staggered/ideal", "staggered/physical"]
    rows = []
    for zz in ZZS:
        print(f"\nZZ {zz} kHz, 38.4 us; D median [min-max] over {KICKS} kick phases")
        for xt in XTS:
            for key in keys:
                cells = []
                for n in COUNTS:
                    d = [res[(zz, xt, n, k)][key] for k in range(KICKS)]
                    rows.append({"zz_khz": zz, "xt": xt, "mode": key, "pulses": n, "D": d})
                    cells.append(f"{np.median(d):.4f} [{min(d):.4f}-{max(d):.4f}]")
                label = key.replace("N only/ideal", "N only")
                print(f"  xt {xt * 100:3.1f} %  {label:18s} " + "  ".join(f"n={n}: {c}" for n, c in zip(COUNTS, cells)))
    (OUT / "physical.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
