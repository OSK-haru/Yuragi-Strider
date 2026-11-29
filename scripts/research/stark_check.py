"""Is the gap between S and F the AC Stark shift of N's pulse on M?  A hand estimate against F, and against S's fit.

Hand estimate (second-order perturbation theory, M's three lowest levels with N in |0>): during N's pulse M's
line carries the drive rate(t) times the dressed matrix elements of N's line operator on M's ladder,
m01 = <1|L|0> and m12 = <2|L|1> (crosstalk and the hybridisation through J both live in them). With H = E +
(rate L^dag + conj(rate) L) / 2 in N's carrier frame, each level shifts by sum |m rate / 2|^2 / (E_i - E_j), so
M's 0-1 frequency moves by
    delta(t) = |rate(t)|^2 / 4 * ( 2 |m01|^2 / (E1 - E0) + |m12|^2 / (E1 - E2) )
and a pulse leaves the phase phi = int delta dt; a pulse every T gives a mean drift phi / T (rad/us).
The crosstalk part is phi(xt) - phi(0) (the J-mediated part is there at xt = 0 too).

F direct: the phase of F's Ramsey coherence at crosstalk xt against xt = 0 (same chain otherwise, same kick phase):
the slope of arg(C_xt / C_0) over the delays.
S's fit: a fast neighbour sits in |1> about half the time, so S can take a drift d into its ZZ as
zeta_fit - zeta = d / <n>; shots_to_distinguish.py's fitted zeta (first kick phase) at xt minus that at
xt = 0, against 2 d.

Run from the repo root:  python scripts/research/stark_check.py
"""

from __future__ import annotations

import json
import math
import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")   # one process per core: threaded BLAS would oversubscribe
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import rate_convergence as rc  # noqa: E402
import simple_vs_full as svf  # noqa: E402

XTS = (0.0, 0.0016, 0.005, 0.01, 0.02, 0.045, 0.1, 0.2)
NAMES = ("X every 100 us", "X every 10 us", "X every 1 us")
OUT = rc.OUT.parent / "stark_check"


def hand_phase(chain: rc.Chain) -> float:
    """Phase (rad) one calibrated pulse of N leaves on M's 0-1 coherence, by second-order perturbation theory."""
    c, n = chain.cluster, chain.n
    offsets = np.array(c.offsets_rad_per_us)
    energies = c.frame_energies - np.array(c.labels, dtype=float) @ (offsets[n] - offsets)   # N's carrier frame
    level = [chain.labels_with(k, 0) for k in range(3)]
    line = c.line_operators[n]
    m01, m12 = abs(line[level[0], level[1]]), abs(line[level[1], level[2]])
    e0, e1, e2 = (energies[i] for i in level)
    per_rate2 = 0.25 * (2.0 * m01 ** 2 / (e1 - e0) + m12 ** 2 / (e1 - e2))
    cal = chain.calibration
    shape = rc.PulseShape("gaussian")
    u = (np.arange(200000) + 0.5) / 200000
    scale = cal.amplitude_scale * math.pi / rc.STEP_US
    rate2 = scale ** 2 * (shape.density(u) ** 2 + (cal.drag_us / rc.STEP_US * shape.slope(u)) ** 2)
    return float(per_rate2 * np.mean(rate2) * rc.STEP_US)


def job(zz: float, xt: float, shift: float) -> dict:
    chain = rc.Chain("adjacent", zz, xt, shift)
    chain.set_relaxation()
    phi = hand_phase(chain)
    curves = svf.task(zz, xt, shift, NAMES, keep_curves=True, chain=chain)
    return {"phi": phi, "zeta": curves[NAMES[0]]["zeta"],
            "coh": {name: curves[name]["F"]["coh"] for name in NAMES},
            "t": {name: curves[name]["F"]["t2_delays"] for name in NAMES}}


def drift(t: np.ndarray, with_xt: np.ndarray, without: np.ndarray) -> float:
    """Slope (rad/us) through the origin of the unwrapped phase of with_xt / without, weighted by
    |with_xt|^2 |without|^2: a phase read off a coherence of size c is uncertain by about 1/c."""
    phase = np.unwrap(np.angle(with_xt / without))
    w = np.abs(with_xt) ** 2 * np.abs(without) ** 2
    return float(np.sum(w * t * phase) / np.sum(w * t * t))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    shift = rc.detuning_shifts()[0]
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as pool:
        jobs = {(zz, xt): pool.submit(job, zz, xt, shift) for zz in rc.ZZ_KHZ for xt in XTS}
        res = {key: j.result() for key, j in jobs.items()}
    fits = {}
    path = rc.OUT.parent / "shots_to_distinguish" / "result.json"
    if path.exists():
        for row in json.loads(path.read_text(encoding="utf-8")):
            if row["workload"] in NAMES:
                fits[(row["zz_khz"], row["crosstalk"], row["workload"])] = row["ramsey_per_phase"][0]["fitted"]
    rows = []
    print("crosstalk part of the mean drift of M's frequency (rad/us): hand estimate | F direct | 2 x F = S fit?")
    for zz in rc.ZZ_KHZ:
        base = res[(zz, 0.0)]
        for xt in XTS[1:]:
            r = res[(zz, xt)]
            for name in NAMES:
                period = dict(rc.WORKLOADS)[name]["period_us"]
                hand = (r["phi"] - base["phi"]) / period
                direct = drift(r["t"][name], r["coh"][name], base["coh"][name])
                fit = fits.get((round(r["zeta"] * 1e3 / rc.TWO_PI, 4), xt, name))
                fit0 = fits.get((round(base["zeta"] * 1e3 / rc.TWO_PI, 4), 0.0, name))
                fit_shift = fit["zeta_rad_us"] - fit0["zeta_rad_us"] if fit and fit0 else math.nan
                rows.append({"zz_khz": zz, "crosstalk": xt, "workload": name, "hand_rad_us": hand,
                             "f_direct_rad_us": direct, "s_fit_zeta_shift_rad_us": fit_shift})
                print(f"  ZZ={zz:5.1f} xt={xt:.4f} {name:15s} hand {hand: .3e}  F {direct: .3e} "
                      f"(F/hand {direct / hand if hand else math.nan:6.3f})  S-fit zeta shift {fit_shift: .3e} "
                      f"(/2F {fit_shift / (2 * direct) if direct else math.nan:6.3f})", flush=True)
    (OUT / "result.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    print("written", OUT / "result.json")


if __name__ == "__main__":
    main()
