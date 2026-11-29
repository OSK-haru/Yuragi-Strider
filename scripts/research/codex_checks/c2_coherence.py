"""Calculate C2 trajectories and finite-window backflow from the original models."""
import json
import math
import os
from pathlib import Path
import sys

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
from scipy.linalg import expm
import dd_spacing as dd
import q1_node as q1
import rate_convergence as rc
import staggered_dd_2level as sd

OUT = rc.OUT.parent / "codex_checks" / "C2"
GAMMA = 1 / rc.T2_MEDIAN_US
PATTERNS = {"XX": (0, 0), "XXbar": (0, math.pi), "XY4": (0, math.pi / 2, 0, math.pi / 2)}
PHASE_FLOOR = 1e-6


def stats(t, c, d):
    valid = (abs(c[:-1]) > PHASE_FLOOR) & (abs(c[1:]) > PHASE_FLOOR)
    rates = -np.diff(np.log(np.maximum(abs(c), PHASE_FLOOR))) / np.diff(t)
    index = np.argmin(np.where(valid, rates, np.inf))
    phase = np.unwrap(np.angle(c))
    early = (t <= max(10, t[1])) & (t > 0)
    slope = np.dot(t[early], phase[early]) / np.dot(t[early], t[early])
    return {
        "phase_end_rad": float(phase[-1]),
        "early_phase_slope_rad_per_us": float(slope),
        "phase_residual_max_rad_above_floor": float(np.max(abs(phase - slope * t)[abs(c) > PHASE_FLOOR])),
        "max_abs_imaginary_c": float(np.max(abs(c.imag))),
        "min_interval_rate_per_us": float(rates[index]),
        "min_rate_interval_us": t[index:index + 2].tolist(),
        "backflow_c": float(np.maximum(np.diff(abs(c)), 0).sum()),
        "blp_pair_lower_bound": float(np.maximum(np.diff(d), 0).sum()),
        "distance_max_step_increase": float(max(0, np.diff(d).max())),
    }


def qutrit(zz, xt, shift, samples):
    chain = rc.Chain("adjacent", zz, xt, shift)
    chain.set_relaxation()
    kicked = round(q1.TAU / rc.STEP_US)
    offsets = [round(k * kicked / rc.OFFSETS) for k in range(rc.OFFSETS)]
    a, b = [chain.labels_with(m, 0) for m in (0, 1)]
    unit = np.zeros((chain.dim, chain.dim), complex)
    unit[a, b] = 1
    initial = np.column_stack((unit.flatten(order="F"), chain.initial("plus", 0)))
    reduced = np.zeros((len(samples), 2, 3, 3), complex)
    state = np.zeros((len(offsets), len(samples), 2, 3, 3), complex)
    for j, off in enumerate(offsets):
        result, last = initial, 0
        for i, step in enumerate(samples):
            result = rc.evolve(chain, result, (kicked, off), last, step)
            lab = chain.frame(step * rc.STEP_US)[:, None] * result
            rho = lab.T.reshape(2, 3, 3, 3, 3).transpose(0, 3, 4, 1, 2)
            state[j, i] = np.trace(rho, axis1=2, axis2=4)
            last = step
    reduced[:] = np.mean(state, axis=0)
    coherence = reduced[:, 0, 0, 1]
    diff = reduced[:, 0] + reduced[:, 0].conj().swapaxes(1, 2)
    distance = abs(np.linalg.eigvalsh(diff)).sum(axis=1) / 2
    plus_coherence = 2 * reduced[:, 1, 0, 1]
    return coherence, distance, plus_coherence


def two_level(mode, n, duration, maps, idle, dissipative):
    period = sd.TOTAL_STEPS // n
    n_pulses = range(period // 2, duration, period)
    m_flips = ({
        "N only": [],
        "sync": [s + 1 for s in n_pulses],
        "staggered": range(period, duration + 1, period),
    }[mode])
    n_events = {step: maps[k % len(maps)] for k, step in enumerate(n_pulses)}
    flips = set(m_flips)
    parity = 0
    if dissipative:
        state = np.zeros(16, complex)
        state[2 * 4] = 1  # |00><10|
        result = np.ones(duration + 1, complex)
        for t in range(duration):
            if t in flips:
                state = sd.flip_m(state)
                parity ^= 1
            state = n_events.get(t, idle) @ state
            block = state.reshape(4, 4, order="F")
            result[t + 1] = np.trace(block[2:, :2] if parity else block[:2, 2:])
        return result
    state = np.eye(4, dtype=complex)
    for t in range(duration):
        if t in flips:
            state = sd.on_m(sd.SX) @ state
            parity ^= 1
        state = n_events.get(t, idle) @ state
    if duration in flips:
        state = sd.on_m(sd.SX) @ state
        parity ^= 1
    if parity:
        state = sd.on_m(sd.SX) @ state
    rel = state[2:, 2:] @ state[:2, :2].conj().T
    su = rel / np.sqrt(np.linalg.det(rel))
    cosine = np.trace(su).real / 2
    sine = np.linalg.norm(su - su.conj().T) / (2 * np.sqrt(2))
    return 2 * math.atan2(sine, abs(cosine))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    shift = rc.detuning_shifts(workloads=dd.WORKLOADS)[0]
    rows, raw = [], {}
    samples = np.r_[np.arange(0, 961), np.arange(970, 16001, 10)]
    t = samples * rc.STEP_US
    raw["qutrit_t"] = t
    cycle = samples % 10 == 0
    for zz in (0.9, 10.0, 54.0):
        for xt in (0.0, 0.014, 0.045):
            c_full, d, ramsey = qutrit(zz, xt, shift, samples)
            c = c_full * np.exp(t / rc.TPHI_US)
            th = q1.terms(zz, xt, shift)
            ratio = abs(th["th_xt"] + 2 * th["th_0"] + th["th_leak"]) / (q1.TAU * GAMMA)
            row = {"model": "qutrit", "zz_khz": zz, "xt": xt, "omega_over_gamma_half": ratio,
                   "stroboscopic": stats(t[cycle], c[cycle], d[cycle]), "grid": stats(t, c, d),
                   "max_ramsey_transfer_difference": float(np.max(abs(ramsey - c_full)))}
            rows.append(row)
            raw[f"F_{zz}_{xt}"] = np.column_stack((c, d, ramsey))
            print(zz, xt, ratio, row["stroboscopic"]["backflow_c"], row["stroboscopic"]["blp_pair_lower_bound"], flush=True)
    for zz in sd.ZZS:
        zeta = rc.TWO_PI * zz / 1000
        h = sd.hams(zeta, 0)[0]
        idle = expm(sd.liouvillian(h, sd.JUMPS) * sd.STEP)
        idle_u = expm(-1j * h * sd.STEP)
        for pattern, phases in PATTERNS.items():
            maps, units = zip(*(sd.pulse_maps(zeta, 0, phase=phase) for phase in phases))
            for mode in sd.MODES:
                for n in sd.COUNTS:
                    period = sd.TOTAL_STEPS // n
                    c_full = two_level(mode, n, sd.TOTAL_STEPS, maps, idle, True)
                    tt = np.arange(len(c_full)) * sd.STEP
                    c = c_full * np.exp(tt / rc.TPHI_US)
                    d = abs(c_full)
                    length = 4 * period
                    angle = two_level(mode, n, length, units, idle_u, False)
                    indices = np.arange(0, len(tt), length)
                    rows.append({"model": "two_level_A", "zz_khz": zz, "pattern": pattern, "mode": mode,
                                 "pulses": n, "omega_over_gamma_half": angle / (length * sd.STEP * GAMMA),
                                 "stroboscopic": stats(tt[indices], c[indices], d[indices]),
                                 "grid": stats(tt, c, d)})
                    raw[f"A_{zz}_{pattern}_{mode}_{n}"] = np.column_stack((c, d))
    raw["two_level_t"] = np.arange(sd.TOTAL_STEPS + 1) * sd.STEP
    np.savez_compressed(OUT / "trajectories.npz", **raw)
    (OUT / "result.json").write_text(json.dumps(rows, indent=2, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main()
