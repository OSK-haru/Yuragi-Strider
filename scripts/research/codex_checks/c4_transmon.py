"""Check one-cycle conditional error and leakage in local and dressed transmons."""
import json
import math
import os
from pathlib import Path
import sys

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
from scipy.integrate import solve_ivp
from scipy.linalg import polar

from c3_sign_rule import PATTERNS, vector
from core.attack_simulation.pulse_shape import PulseShape
from core.experimental_isolation_physics.pulse_calibration import calibrate_pulse
from core.experimental_isolation_physics.transmon_cluster import ClusterDrive, TransmonCluster, TransmonSpec, exchange_from_zz
from core.pulse_transmon_network import TransmonExchangeCoupling

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "outputs/research/codex_checks/C4"
PERIOD = 0.6
SHAPE = PulseShape("gaussian")
PHASES = (0, math.pi / 2, math.pi)
MODES = {"still": (), "alternate": (1, 2, 3, 4), "sync": (1, 2, 3, 4), "single_flip": (2,)}
LOWER = np.diag(np.sqrt([1, 2]), k=1)


def drive(line, start, width, phase, calibration):
    return ClusterDrive(line, start, width, math.pi * calibration.amplitude_scale, SHAPE,
                        phase_rad=phase, drag_us=calibration.drag_us)


def local_pulse(energies, operator, pulse):
    h = np.diag(energies)
    raise_op = operator.conj().T

    def rhs(t, state):
        u = pulse.rabi(t) * np.exp(1j * pulse.phase_rad)
        generator = h + 0.5 * (u.conjugate() * operator + u * raise_op)
        return (-1j * generator @ state.reshape(3, 3)).ravel()

    result = solve_ivp(rhs, (0, pulse.duration_us), np.eye(3, dtype=complex).ravel(), method="DOP853",
                       rtol=1e-11, atol=1e-13, max_step=pulse.duration_us / 32)
    if not result.success:
        raise RuntimeError(result.message)
    return result.y[:, -1].reshape(3, 3)


def local_maps(energies, operators, width, cal):
    energies = np.asarray(energies) - np.asarray(energies)[:, :1]
    waits = [np.diag(np.exp(-1j * row * (PERIOD - width) / 2)) for row in energies]
    pulses = {}
    for m in (0, 1):
        operator = operators[m]
        if np.max(abs(operator - np.diag(np.diag(operator, 1), 1))) > 1e-12:
            raise RuntimeError("Phase covariance requires a nearest-level lowering operator")
        base = local_pulse(energies[m], operator, drive(0, 0, width, 0, cal))
        for phase in PHASES:
            d = np.exp(1j * phase * np.arange(3))
            pulses[m, phase] = d[:, None] * base * d.conj()[None, :]
    return waits, pulses


def local_cycle(waits, pulses, phases, mode):
    outputs = []
    for initial in (0, 1):
        m = initial
        total = np.eye(3, dtype=complex)
        for k, phase in enumerate(phases, 1):
            total = pulses[m, phase] @ waits[m] @ total
            if mode == "sync" and k in MODES[mode]:
                m ^= 1
            total = waits[m] @ total
            if mode != "sync" and k in MODES[mode]:
                m ^= 1
        outputs.append(total[:, :2][None, :, :])
    return outputs, [0, 0]


def full_maps(cluster, width, cal, step):
    energies = cluster.frame_energies
    wait = np.diag(np.exp(-1j * energies * (PERIOD - width) / 2))
    pulses = {}
    for k in range(4):
        start = k * PERIOD + (PERIOD - width) / 2
        for phase in PHASES:
            pulse = drive(1, start, width, phase, cal)
            pulses[k, phase] = cluster.unitary(start, pulse.end_us, (pulse,), step_angle_rad=step)
    return wait, pulses


def full_cycle(wait, pulses, phases, mode):
    flip = np.eye(9)[np.r_[3:6, 0:3, 6:9]]
    total = np.eye(9, dtype=complex)
    for k, phase in enumerate(phases, 1):
        total = pulses[k - 1, phase] @ wait @ total
        if mode == "sync" and k in MODES[mode]:
            total = flip @ total
        total = wait @ total
        if mode != "sync" and k in MODES[mode]:
            total = flip @ total
    parity = len(MODES[mode]) % 2
    return [total[:, [m * 3, m * 3 + 1]].reshape(3, 3, 2) for m in (0, 1)], [parity, 1 - parity]


def metrics(outputs, target_ms):
    logical = [polar(a[m, :2])[0] for a, m in zip(outputs, target_ms)]
    rel = logical[0].conj().T @ logical[1]
    relative_angle = float(np.linalg.norm(vector(rel / np.sqrt(np.linalg.det(rel)))))
    qutrit_states = [a[:, :, 0].T @ a[:, :, 0].conj() for a in outputs]
    distance = float(np.abs(np.linalg.eigvalsh(qutrit_states[0] - qutrit_states[1])).sum() / 2)
    leakage, mean_leakage, leakage_m, ground_leakage, survival_error = [], [], [], [], []
    for a, m in zip(outputs, target_ms):
        gram = a[:, 2].conj().T @ a[:, 2]
        leakage.append(float(np.linalg.eigvalsh(gram)[-1]))
        mean_leakage.append(float(np.trace(gram).real / 2))
        ground_leakage.append(float(gram[0, 0].real))
        leakage_m.append(float(np.linalg.norm(np.delete(a, m, axis=0).reshape(-1, 2), ord=2) ** 2))
        flat = a.reshape(-1, 2)
        survival_error.append(float(np.max(abs(flat.conj().T @ flat - np.eye(2)))))
    return {"polar_logical_relative_angle_rad": relative_angle, "ground_output_trace_distance": distance,
            "n_worst_leakage_by_branch": leakage, "n_mean_leakage_by_branch": mean_leakage,
            "n_ground_leakage_by_branch": ground_leakage,
            "m_worst_wrong_branch_probability": leakage_m, "max_norm_error": max(survival_error)}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows, convergences = [], []
    for alpha in (-200., -270., -340.):
        n = TransmonSpec(5.0, alpha, 3)
        m = TransmonSpec(5.1, -330., 3)
        standalone = TransmonCluster((n,))
        for zz in (0.9, 54.0):
            j = exchange_from_zz((m, n), zz)
            cluster = TransmonCluster((m, n), (TransmonExchangeCoupling(0, 1, 2 * math.pi * j),))
            zeta = cluster.zz_rad_per_us(0, 1)
            equivalent = (0., 0., 2 * math.pi * alpha), (0., zeta, 2 * math.pi * alpha + 2 * zeta)
            dressed = cluster.frame_energies.reshape(3, 3)[:2]
            line = cluster.line_operators[1]
            within = line[:3, :3], line[3:6, 3:6]
            for width in (0.02, 0.04, 0.08):
                local_cal = calibrate_pulse(standalone, 0, math.pi, width, SHAPE)
                full_cal = calibrate_pulse(cluster, 1, math.pi, width, SHAPE)
                local = {
                    "local_cross_kerr": local_maps(equivalent, (LOWER, LOWER), width, local_cal),
                    "dressed_energies_local_drive": local_maps(dressed, (LOWER, LOWER), width, local_cal),
                    "dressed_energies_within_branch_drive": local_maps(dressed, within, width, full_cal),
                }
                if alpha == -270 and zz == 54 and width == .04:
                    phase = math.pi / 2
                    direct = local_pulse(dressed[1] - dressed[1, 0], within[1], drive(0, 0, width, phase, full_cal))
                    if np.linalg.norm(direct - local["dressed_energies_within_branch_drive"][1][1, phase]) > 1e-10:
                        raise RuntimeError("Direct and phase-covariant local Y pulse differ")
                full = full_maps(cluster, width, full_cal, 0.25)
                fine = full_maps(cluster, width, full_cal, 0.125)
                delta = max(float(np.linalg.norm(full[1][key] - fine[1][key], ord=2)) for key in full[1])
                convergences.append({"alpha_mhz": alpha, "zz_khz": zz, "width_us": width,
                                     "max_pulse_unitary_delta": delta, "j_mhz": j,
                                     "n12_additional_shift_khz": (dressed[1, 2] - dressed[1, 1]
                                                                   - dressed[0, 2] + dressed[0, 1]) / (2 * math.pi) * 1000,
                                     "within_branch_01_element_delta": float(abs(within[1][0, 1] - within[0][0, 1])),
                                     "drag_local_ns": local_cal.drag_us * 1000, "drag_full_ns": full_cal.drag_us * 1000})
                for pattern, phases in PATTERNS.items():
                    for mode in MODES:
                        results = {name: metrics(*local_cycle(*maps, phases, mode)) for name, maps in local.items()}
                        results["full_exchange"] = metrics(*full_cycle(*fine, phases, mode))
                        rows.append({"alpha_mhz": alpha, "zz_khz": zz, "width_us": width, "pattern": pattern,
                                     "mode": mode, "results": results})
                print(alpha, zz, width, delta, flush=True)
    assert max(result["max_norm_error"] for row in rows for result in row["results"].values()) < 1e-9
    (OUT / "result.json").write_text(json.dumps({"pulse_period_us": PERIOD, "rows": rows,
                                                "convergence": convergences}, indent=2, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main()
