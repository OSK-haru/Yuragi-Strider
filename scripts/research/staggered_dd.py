"""Does staggered DD stop the drive-crosstalk leakage that the neighbour's DD builds up?

Background (outputs/research/zz_sweep/leak_clean.py, 2026-11-26): N runs CPMG, M holds |0> or |1>; the leakage of
M's bit into N (Helstrom trace distance of N's reduced state, M = |0> vs |1>) grew with N's pulse count only when
drive crosstalk was on. Two open points:
  1. leak_clean ran at one M frequency, so every crosstalk kick had the same phase (the 40 ns grid is commensurate
     with every CPMG period): the growth may be the coherent-kick artefact found in question 1. Here the kick phase
     is averaged: for each pulse count, KICKS shifts of M spread over one turn, 1 / period.
  2. Niu, Todri-Sanial and Bronn, "Multi-qubit dynamical decoupling for enhanced crosstalk suppression",
     arXiv:2403.05391 (Quantum Sci. Technol. 2024), report that staggering the DD of neighbouring qubits (each
     pulse of one qubit halfway between the other's) suppresses static ZZ and the crosstalk of driven
     cross-resonance gates, while simultaneous X on both leaves ZZ unchanged (their Eq. (8)).

Modes, N running CPMG (n pulses in TOTAL, each centred in its interval, as leak_clean):
  N only      M idle (leak_clean)
  sync        M also gets an X right after each of N's pulses (simultaneous, within one 40 ns step)
  staggered   M gets an X halfway between N's pulses (at the period boundaries), Niu et al.'s offset
M's X is the ideal instantaneous pi on its 0-1 levels (Chain.echo_pi): M's own drive and its crosstalk onto N are
not modelled. Crosstalk 0 (static ZZ only, the control) and 4.5 % (Kosen et al., worst); ZZ 0.9 and 54 kHz.

Reported: D median and [min, max] over the kick phases, per mode and pulse count.

Results 2026-11-26 (outputs/research/zz_sweep/staggered_dd.log): the kick phase changes D by < 2 % (M holds an energy
eigenstate, so the phase of the kicks on M does not enter), so leak_clean's growth is not the grid artefact.
Check: with N's 40 ns pulse replaced by an ideal instantaneous X (same timing), D = 0.0000 at xt = 0 in every mode
and pulse count, for both ZZ: the xt = 0 "static ZZ" leakage is entirely the finite pulse, whose rotation depends
on M's state through the ZZ detuning during the pulse. Niu et al.'s cancellation argument (their Eq. (12)) uses
ideal pulses and does not cover it.

Run from the repo root:  python scripts/research/staggered_dd.py
"""

from __future__ import annotations

import json
import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import rate_convergence as rc  # noqa: E402

OUT = rc.OUT.parent / "staggered_dd"
TOTAL_STEPS = 960                       # 38.4 us, as leak_clean
COUNTS = (4, 16, 64)
KICKS = 8
MODES = ("N only", "sync", "staggered")
ZZS, XTS = (0.9, 54.0), (0.0, 0.045)


def prep(ch: rc.Chain, m_level: int) -> np.ndarray:
    psi = np.zeros(ch.dim, complex)
    psi[ch.labels_with(m_level, 0)] = 1.0
    return np.outer(psi, psi.conj()).flatten(order="F")


def reduced_n(ch: rc.Chain, vec: np.ndarray, t_us: float) -> np.ndarray:
    lab = ch.to_lab(vec, t_us).reshape(ch.dim, ch.dim, order="F")
    red = np.zeros((3, 3), complex)
    for a in range(3):
        for b in range(3):
            for m in range(3):
                red[a, b] += lab[ch.labels_with(m, a), ch.labels_with(m, b)]
    return red


def flip_m(ch: rc.Chain, vec: np.ndarray, step: int) -> np.ndarray:
    t = step * rc.STEP_US
    return ch.to_drive(ch.echo_pi(ch.to_lab(vec, t)), t)


def run(ch: rc.Chain, n: int, mode: str, m_level: int) -> np.ndarray:
    period = TOTAL_STEPS // n
    n_pulses = [period // 2 + k * period for k in range(n)]            # N's pulse occupies [s, s + 1)
    if mode == "sync":
        m_flips = [s + 1 for s in n_pulses]
    elif mode == "staggered":
        m_flips = [(k + 1) * period for k in range(n)]
    else:
        m_flips = []
    events = sorted([(s, "N") for s in n_pulses] + [(s, "M") for s in m_flips], key=lambda e: (e[0], e[1] == "N"))
    vec, t = prep(ch, m_level), 0
    for step, who in events:
        vec = ch.advance(vec, step - t)
        t = step
        if who == "N":
            vec = ch.pulse @ vec
            t += 1
        else:
            vec = flip_m(ch, vec, step)
    vec = ch.advance(vec, TOTAL_STEPS - t)
    return reduced_n(ch, vec, TOTAL_STEPS * rc.STEP_US)


def job(args):
    zz, xt, n, k = args
    period_us = (TOTAL_STEPS // n) * rc.STEP_US
    shift_mhz = k / KICKS / period_us                                    # one turn of kick phase over KICKS
    ch = rc.Chain("adjacent", zz, xt, shift_mhz)
    ch.set_relaxation()
    out = {}
    for mode in MODES:
        diff = run(ch, n, mode, 0) - run(ch, n, mode, 1)
        out[mode] = float(0.5 * np.sum(np.abs(np.linalg.eigvalsh(diff))))
    return (zz, xt, n, k), out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    plan = [(zz, xt, n, k) for zz in ZZS for xt in XTS for n in COUNTS for k in range(KICKS)]
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as pool:
        res = dict(pool.map(job, plan))
    rows = []
    for zz in ZZS:
        print(f"\nZZ {zz} kHz, total {TOTAL_STEPS * rc.STEP_US:.1f} us; D median [min-max] over {KICKS} kick phases")
        for xt in XTS:
            for mode in MODES:
                cells = []
                for n in COUNTS:
                    d = [res[(zz, xt, n, k)][mode] for k in range(KICKS)]
                    rows.append({"zz_khz": zz, "xt": xt, "mode": mode, "pulses": n, "D": d})
                    cells.append(f"{np.median(d):.4f} [{min(d):.4f}-{max(d):.4f}]")
                print(f"  xt {xt * 100:3.1f} %  {mode:9s} " + "  ".join(f"n={n}: {c}" for n, c in zip(COUNTS, cells)))
    (OUT / "result.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
