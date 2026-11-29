"""Convert the Jr. session calibration experiment to logical average gate fidelity.

Run from the repo root: .venv/Scripts/python.exe scripts/research/q4_gate_fidelity.py
The ideal operation is an idle on M in its dressed ground-neighbour frame.
The final virtual Z correction is fixed by the Ramsey fit while N runs DD.
"""

from __future__ import annotations

import json
import math
import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

import dd_spacing as dd
import q2b_s_test as q2
import q3_mechanisms as q3
import rate_convergence as rc

OUT = rc.OUT.parent / "jr_session" / "q4"
TAU_US = q2.ns.TAU
PERIOD_STEPS = round(TAU_US / rc.STEP_US)
OFFSETS = [round(k * PERIOD_STEPS / rc.OFFSETS) for k in range(rc.OFFSETS)]
REFERENCE_US = (0.04, 0.4, 1.0, 4.0, 10.0, 20.0)
GRID_STEPS = sorted({round(t / rc.STEP_US) for t in REFERENCE_US} | set(range(0, 501, 10)))
RUNTIME_CONTEXTS = ("dd_on", "idle_ground", "dd_stops_halfway")


def reduced_channel(chain, steps, context):
    """E(|i><j|) [i,j,m,m'] with two input and three dressed output levels."""
    a, b = (chain.labels_with(m, 0) for m in range(2))
    indices = [i + j * chain.dim for i in (a, b) for j in (a, b)]
    inputs = np.eye(chain.dim ** 2, dtype=complex)[:, indices]
    if context == "idle_ground":
        result = rc.evolve(chain, inputs, None, 0, steps)
    else:
        stop = steps if context == "dd_on" else steps // 2
        result = np.zeros_like(inputs)
        for offset in OFFSETS:
            vec = rc.evolve(chain, inputs, (PERIOD_STEPS, offset), 0, stop)
            # No reset at the stop. The state of N at that point carries through.
            result += rc.evolve(chain, vec, None, stop, steps) / len(OFFSETS)
    dressed = chain.frame(steps * rc.STEP_US)[:, None] * result
    outputs = dressed.T.reshape((2, 2, chain.dim, chain.dim)).swapaxes(-2, -1)
    grouped = outputs.reshape(2, 2, 3, 3, 3, 3)
    return np.trace(grouped, axis1=3, axis2=5)


def fidelity_data(channel, phase):
    """Haar-average overlap with the ideal output; leakage has zero overlap.

    For the channel projected onto the logical output, 6 F = Tr(J) +
    <I|J|I>, with unnormalized Choi J and |I> = |00> + |11>.
    """
    logical = channel[:, :, :2, :2]
    correct = (logical[0, 0, 0, 0] + logical[1, 1, 1, 1]).real.item()
    survival = np.trace(logical[0, 0] + logical[1, 1]).real.item()
    coherence = complex(logical[0, 1, 0, 1])
    corrected = coherence * np.exp(-1j * phase)
    return {
        "infidelity": real_infidelity(correct, survival, corrected.real),
        "infidelity_no_z": real_infidelity(correct, survival, coherence.real),
        "infidelity_best_z": real_infidelity(correct, survival, abs(coherence)),
        "mean_leakage": (2.0 - survival) / 2,
        "coherence_magnitude": abs(coherence),
        "residual_phase_rad": float(np.angle(corrected)),
    }


def real_infidelity(correct_populations, survival_sum, real_coherence):
    return ((2 - correct_populations) + (2 - survival_sum) + 2 * (1 - real_coherence)) / 6


def phase_infidelity(phase):
    return (2.0 / 3.0) * np.sin(phase / 2) ** 2


def verify_channel(channel, phase, value):
    # The six Pauli eigenstates average all quadratic Bloch-vector terms exactly.
    states = np.array([[1, 0], [0, 1], [1, 1], [1, -1], [1, 1j], [1, -1j]], dtype=complex)
    states /= np.linalg.norm(states, axis=1, keepdims=True)
    rz = np.diag([1, np.exp(1j * phase), 1])
    overlaps = []
    for state in states:
        density = np.outer(state, state.conj())
        output = rz @ np.einsum("ij,ijab->ab", density, channel) @ rz.conj().T
        overlaps.append(np.vdot(state, output[:2, :2] @ state).real)
    # rc stores C = 2 rho01, so its inverse rotation multiplies rho01 by exp(-i phase).
    error = abs(value - (1.0 - np.mean(overlaps)))
    choi = channel.transpose(0, 2, 1, 3).reshape(6, 6)
    trace_error = float(np.max(np.abs(np.trace(channel, axis1=2, axis2=3) - np.eye(2))))
    eigenvalue = float(np.linalg.eigvalsh(choi)[0])
    if error > 1e-12 or trace_error > 1e-9 or eigenvalue < -1e-9:
        raise RuntimeError(f"Invalid channel: six-state {error}, trace {trace_error}, CP {eigenvalue}")
    return float(error), trace_error, eigenvalue


def verify_previous_ramsey(chain, zz, xt):
    path = q2.OUT / f"F_zz{zz}_xt{xt}_ramsey_xy.npz"
    error = 0.0
    with np.load(path) as curves:
        for index in (1, 2, len(curves["t"]) - 1):
            steps = round(curves["t"][index] / rc.STEP_US)
            for context, name in (("dd_on", "on"), ("idle_ground", "off")):
                channel = reduced_channel(chain, steps, context)
                ramsey = channel[:, :, 0, 1].sum()  # 2 rho01 for |+><+| input
                error = max(error, float(abs(ramsey - curves[name][index])))
    if error > 1e-8:
        raise RuntimeError(f"Previous Ramsey result differs for ZZ {zz}, xt {xt}: {error}")
    return error


def context_experiment(row, shift_mhz):
    zz, xt = row["zz_khz"], row["xt"]
    ramsey = row["curves"]["ramsey_xy"]
    fitted = next(r for r in ramsey["rows"] if r["pattern"] == "always on")
    zeta_fit_khz = row["zz_device_khz"] * fitted["zeta_ratio"]
    omega_fit = math.pi * zeta_fit_khz / 1e3
    omega_true = math.pi * row["zz_device_khz"] / 1e3
    chain = rc.Chain("adjacent", zz, xt, shift_mhz)
    chain.set_relaxation()
    points = []
    checks = {"max_six_state_error": 0.0, "max_trace_error": 0.0, "min_choi_eigenvalue": 0.0}
    checks["max_previous_ramsey_error"] = verify_previous_ramsey(chain, zz, xt)
    checks["max_idle_formula_error"] = 0.0
    for steps in GRID_STEPS:
        duration = steps * rc.STEP_US
        phase = omega_fit * duration
        point = {"duration_us": duration, "calibration_phase_rad": phase}
        for context in RUNTIME_CONTEXTS:
            channel = reduced_channel(chain, steps, context)
            values = fidelity_data(channel, phase)
            error, trace_error, eigenvalue = verify_channel(channel, phase, values["infidelity"])
            checks["max_six_state_error"] = max(checks["max_six_state_error"], error)
            checks["max_trace_error"] = max(checks["max_trace_error"], trace_error)
            checks["min_choi_eigenvalue"] = min(checks["min_choi_eigenvalue"], eigenvalue)
            values["excess_due_to_residual_phase"] = (
                2 * values["coherence_magnitude"] * math.sin(values["residual_phase_rad"] / 2) ** 2 / 3
            )
            point[context] = values
        off_exact = -math.expm1(-duration / rc.TPHI_US) / 3
        off_exact += math.exp(-duration / rc.TPHI_US) * phase_infidelity(phase)
        idle_error = abs(point["idle_ground"]["infidelity"] - off_exact)
        if idle_error > 1e-10:
            raise RuntimeError(f"Ground-neighbour channel differs from analytic dephasing and phase: {idle_error}")
        checks["max_idle_formula_error"] = max(checks["max_idle_formula_error"], float(idle_error))
        point["idle_ground_phase_only_infidelity"] = float(phase_infidelity(phase))
        magnitude = point["idle_ground"]["coherence_magnitude"]
        point["idle_ground_excess_with_true_zz_calibration"] = float(magnitude * phase_infidelity(omega_true * duration))
        points.append(point)
    return {
        "zz_khz": zz, "drive_crosstalk_amplitude_fraction": xt,
        "fitted_zz_khz": zeta_fit_khz, "zeta_ratio": fitted["zeta_ratio"],
        "on_ramsey_goodness_of_fit_power": fitted["power"],
        "on_ramsey_phase_slope_khz": ramsey["delta_khz"], "checks": checks, "points": points,
    }


def q3_conversions():
    """Separate marginal channels under the respective Q3 assumptions."""
    source = json.loads((q3.OUT / "result.json").read_text(encoding="utf-8"))
    device_examples = {}
    for name, device in source.items():
        times = []
        for duration in (1.0, 10.0, 20.0):
            # The measured total T1 bounds the Purcell part. Its unfiltered model exceeds this budget.
            g = duration / device["device"]["t1_us"]
            times.append({
                "duration_us": duration,
                "purcell_upper_bound_from_total_t1": (-math.expm1(-g) - 2 * math.expm1(-g / 2)) / 6,
                "thermal_photons": [
                    {"n_th": row["n_th"], "asymptotic_rate_per_us": row["rate_per_us"],
                     "infidelity_in_rate_approximation": -math.expm1(-row["rate_per_us"] * duration) / 3}
                    for row in device["thermal"]["rows"]
                ],
            })
        device_examples[name] = {"q3_inputs": device["device"], "times": times}
    readout_events = {
        name: {"dephasing_exponent": loss, "infidelity_per_complete_event": -math.expm1(-loss) / 3}
        for name, loss in q3.LEAK_LOSS.items()
    }
    telegraph = []
    for zz in q3.ZZ_KHZ:
        v = math.pi * zz / 1e3
        for dwell in q3.T_SWITCH_US:
            for duration in (1.0, 10.0, 20.0):
                c = q2.telegraph(2j * v, dwell, dwell, duration, echo=False) * np.exp(-1j * v * duration)
                if abs(c.imag) > 1e-12 or abs(abs(c) - q3.telegraph_coherence(v, 1 / dwell, duration, False)) > 1e-12:
                    raise RuntimeError("Signed stationary telegraph coherence failed cross-check")
                telegraph.append({"zz_khz": zz, "mean_dwell_us": dwell, "duration_us": duration,
                                  "signed_coherence": float(c.real), "infidelity": float((1 - c.real) / 3)})
    return {"devices": device_examples, "readout_events": readout_events,
            "symmetric_zz_telegraph_without_echo": telegraph}


def plot(cases):
    case = next(case for case in cases if case["drive_crosstalk_amplitude_fraction"] == 0.045)
    fig, (left, right) = plt.subplots(1, 2, figsize=(10.4, 4.0), layout="constrained")
    styles = [("DD stays on", "#13766b", "-"), ("DD off, neighbour in |0⟩", "#a32743", "-"),
              ("DD stops halfway, no reset", "#5c4b9a", "--")]
    points = case["points"]
    t = [p["duration_us"] for p in points]
    for context, (label, color, line) in zip(RUNTIME_CONTEXTS, styles):
        left.plot(t, [100 * p[context]["infidelity"] for p in points], line, color=color, label=label)
    left.plot(t, [100 * p["idle_ground"]["infidelity_no_z"] for p in points], ":", color="#303e51",
              label="DD off, recalibrated")
    left.set(xlabel="Idle duration (µs)", ylabel="Average infidelity (%)", title="ZZ 0.9 kHz, drive crosstalk 4.5%")
    left.legend(frameon=False, fontsize=8)
    for case, color in zip(cases, ("#13766b", "#a32743", "#5c4b9a")):
        rest = [p for p in case["points"] if p["duration_us"] > 0]
        right.loglog([p["duration_us"] for p in rest],
                     [100 * p["idle_ground"]["excess_due_to_residual_phase"] for p in rest], color=color,
                     label=f"ZZ {case['zz_khz']:g} kHz, crosstalk {100 * case['drive_crosstalk_amplitude_fraction']:g}%")
        if case["drive_crosstalk_amplitude_fraction"] == 0.045:
            right.loglog([p["duration_us"] for p in rest],
                         [100 * p["idle_ground_excess_with_true_zz_calibration"] for p in rest],
                         "--", color="#303e51", label="ZZ 0.9 kHz, true-ZZ correction")
    right.set(xlabel="Idle duration (µs)", ylabel="Excess average infidelity (pp)", title="DD off, retained correction")
    right.legend(frameon=False, fontsize=8)
    for axis in (left, right):
        axis.grid(alpha=0.2)
        axis.spines[["top", "right"]].set_visible(False)
    fig.savefig(OUT / "fidelity.png", dpi=220)
    fig.savefig(OUT / "fidelity.pdf")
    plt.close(fig)


def main():
    source = json.loads((q2.OUT / "result.json").read_text(encoding="utf-8"))
    shift = rc.detuning_shifts(workloads=dd.WORKLOADS)[0]
    cases = []
    for row in source:
        case = context_experiment(row, shift)
        cases.append(case)
        ten = next(p for p in case["points"] if p["duration_us"] == 10.0)
        print(f"ZZ {case['zz_khz']:g} kHz, crosstalk {100 * case['drive_crosstalk_amplitude_fraction']:g}%: "
              f"fitted {case['fitted_zz_khz']:.6f} kHz, 10 us off excess "
              f"{ten['idle_ground']['excess_due_to_residual_phase']:.6g}; {case['checks']}", flush=True)
    assumptions = {
        "target": "identity on dressed logical levels of M, with N initialized in |0>",
        "calibration": "virtual Z at output, phase = pi * fitted ZZ in kHz * duration in us / 1000",
        "reference": "same context with the Z chosen to maximize logical average fidelity",
        "halfway_stop": "last included complete DD step is before floor(total steps / 2); no state reset",
        "step_us": rc.STEP_US, "dd_pulse_spacing_us": TAU_US, "offset_steps_equal_weights": OFFSETS,
        "m_detuning_shift_mhz": shift, "m_tphi_us": rc.TPHI_US, "n_t1_us": rc.T1_MEDIAN_US,
        "m_tls": "not included in the pulse model; Q3 channels are separate comparisons",
        "q3_thermal": "asymptotic exponential approximation, not a transient photon model",
        "q3_readout_leakage": "one full 80 ns event; dephasing term with mean phase removed",
        "q3_telegraph": "symmetric, stationary start, mean frequency removed; readout alone induces no local change",
    }
    OUT.mkdir(parents=True, exist_ok=True)
    result = {"assumptions": assumptions, "context_experiment": cases, "q3_conversions": q3_conversions()}
    (OUT / "result.json").write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
    plot(cases)


if __name__ == "__main__":
    main()
