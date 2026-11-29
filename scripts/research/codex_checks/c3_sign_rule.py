"""Independent closed evolution of the local-drive model A, one four-pulse cycle."""
import json
import math
import os
from pathlib import Path
import sys

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
from staggered_dd_2level import SHAPE, STEP

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "outputs/research/codex_checks/C3"
PAULI = np.array([[[0, 1], [1, 0]], [[0, -1j], [1j, 0]], [[1, 0], [0, -1]]])
PATTERNS = {"XX": (0, 0, 0, 0), "XXbar": (0, math.pi, 0, math.pi),
            "XY4": (0, math.pi / 2, 0, math.pi / 2)}
EPS = sorted(set(np.geomspace(1e-5, 0.32, 53).tolist()
                 + [0.001, 0.003, 2 * math.pi * .054 * STEP, 0.02, 0.04, 0.08, 0.16]))


def rotation(vector):
    """exp(-i vector dot sigma/2), removing branch scalar phases."""
    length = np.linalg.norm(vector, axis=-1)
    axis = np.einsum("...k,kab->...ab", vector, PAULI)
    return np.cos(length / 2)[..., None, None] * np.eye(2) - 0.5j * np.sinc(
        length / (2 * math.pi))[..., None, None] * axis


def pulses(eps, phases, slices):
    amp = math.pi * SHAPE.density((np.arange(slices) + .5) / slices)
    maps = {}
    for phase in set(phases):
        for m in (0, 1):
            vectors = np.column_stack((amp * math.cos(phase), amp * math.sin(phase),
                                       np.full(slices, -eps * m))) / slices
            unit = np.eye(2, dtype=complex)
            for gate in rotation(vectors):
                unit = gate @ unit
            maps[phase, m] = unit
    return maps


def cycle(maps, eps, phases, parity):
    units = []
    for m_init in (0, 1):
        unit = np.eye(2, dtype=complex)
        for phase, value in zip(phases, parity):
            m = m_init if value == 1 else 1 - m_init
            wait = rotation([0., 0., -7 * eps * m])
            unit = wait @ maps[phase, m] @ wait @ unit
        units.append(unit)
    return units[0].conj().T @ units[1]


def vector(relative):
    cos_half = np.trace(relative).real / 2
    components = np.einsum("kij,ji->k", PAULI, relative).imag / -2
    sin_half = np.linalg.norm(components)
    sign = 1 if cos_half >= 0 else -1
    return sign * components * (2 * math.atan2(sin_half, abs(cos_half)) / sin_half) if sin_half else components


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    schedules = {"still": (1, 1, 1, 1), "alternate": (1, -1, 1, -1), "single_flip": (1, 1, -1, -1)}
    phase_set = (0, math.pi / 2, math.pi)
    u = (np.arange(20000) + .5) / 20000
    a = math.pi * SHAPE.density(u) / len(u)
    kappa = float(np.mean(np.sin(np.cumsum(a) - a / 2)))
    rows = []
    for eps in EPS:
        maps = pulses(eps, phase_set, 400)
        negative = pulses(-eps, phase_set, 400)
        for pattern, phases in PATTERNS.items():
            for schedule, parity in schedules.items():
                relative = cycle(maps, eps, phases, parity)
                plus = vector(relative)
                minus = vector(cycle(negative, -eps, phases, parity))
                # State distances are insensitive to a branch error along the initial Bloch vector.
                d0 = abs(relative[1, 0]).item()
                plus_y = np.array([1, 1j]) / math.sqrt(2)
                minus_y = np.array([1, -1j]) / math.sqrt(2)
                dy = abs(np.vdot(minus_y, relative @ plus_y)).item()
                rows.append({"epsilon": eps, "pattern": pattern, "schedule": schedule,
                             "angle": float(np.linalg.norm(plus)), "rotation_vector": plus.tolist(),
                             "even_angle": float(np.linalg.norm((plus + minus) / 2)),
                             "odd_angle": float(np.linalg.norm((plus - minus) / 2)),
                             "ratio_to_max_linear_y": float(np.linalg.norm(plus) / (4 * kappa * eps)),
                             "distance_ground": d0, "distance_plus_y": dy})
    comparison = []
    for pattern, phases in PATTERNS.items():
        for schedule, parity in schedules.items():
            eps = 2 * math.pi * .054 * STEP
            v = [vector(cycle(pulses(eps, phase_set, n), eps, phases, parity)) for n in (400, 800, 1600)]
            comparison.append({"pattern": pattern, "schedule": schedule,
                               "max_angle_vector_delta_800_1600": float(np.linalg.norm(v[1] - v[2]))})
    (OUT / "result.json").write_text(json.dumps({"kappa": kappa, "rows": rows, "convergence": comparison},
                                                indent=2, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main()
