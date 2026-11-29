"""Compare phase-memory models under ideal N pi_x pulses, with all rates in T1 units."""
import json
import os
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import numpy as np
from scipy.linalg import expm

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "outputs/research/codex_checks/C5"
GAMMA1 = 1 / (2 * 283.)
RATES = np.geomspace(1e-3, 10., 5)
RATIOS = (0.4, 0.8, 0.95, 1., 1.02, 1.05, 1.1, 1.2, 1.35, 1.5, 1.75, 2., 2.5, 3., 4.)
DD = (None, 0.2 * GAMMA1, 0.01, 0.1, 0.5)
HORIZON = 30.


def rtn_noise(sigma):
    count = 1 << len(RATES)
    indices = np.arange(count)
    bits = 2 * ((indices[:, None] >> np.arange(len(RATES))) & 1) - 1
    values = sigma * bits.sum(axis=1) / np.sqrt(len(RATES))
    q = -RATES.sum() * np.eye(count)
    for k, flip_rate in enumerate(RATES):
        q[indices ^ (1 << k), indices] = flip_rate
    return q, values, np.full(count, 1 / count)


def grid(tau):
    if tau is None:
        return 0.02, 1
    span = 2 * tau
    blocks = max(1, round(0.02 / span))
    return span * blocks, blocks


def quasistatic(sigma, ratio, tau, count):
    # Deterministic quadrature avoids mistaking a discrete sample's recurrences for signal.
    nodes = np.linspace(-8, 8, count)
    weights = np.exp(-nodes ** 2 / 2)
    weights /= weights.sum()
    delta = sigma * nodes
    matrices = np.zeros((len(nodes), 3, 3))
    matrices[:, 0, 1] = -ratio / 2
    matrices[:, 1, 0] = ratio / 2
    matrices[:, 1, 1] = matrices[:, 2, 2] = -1

    def transition(sign, duration):
        matrices[:, 1, 2] = -sign * delta
        matrices[:, 2, 1] = sign * delta
        return expm(duration * matrices)

    dt, blocks = grid(tau)
    step = transition(1, dt) if tau is None else np.linalg.matrix_power(
        transition(-1, tau) @ transition(1, tau), blocks)
    t = dt * np.arange(int(HORIZON / dt) + 1)
    x = np.zeros((len(nodes), 3, 1))
    x[:, 0, 0] = weights
    c = np.empty(len(t))
    for k in range(len(t)):
        c[k] = x[:, 0, 0].sum()
        x = step @ x
    n_coh = np.exp(-0.5 * (sigma * t) ** 2) if tau is None else np.ones_like(t)
    return t, c, n_coh


def trajectory(q, delta, weights, ratio, tau):
    # Tr(B), Tr(XB)/i, Tr(YB)/i are real in this symmetric setup.
    eye = np.eye(len(delta))
    ww = ratio * eye / 2
    zero = np.zeros_like(eye)
    shift = np.diag(delta)

    def generate(sign):
        return np.block([[q, -ww, zero], [ww, q - eye, -sign * shift], [zero, sign * shift, q - eye]])

    def standalone(sign):
        return q + 1j * sign * shift

    step, blocks = grid(tau)
    if tau is None:
        evolution = expm(step * generate(1))
        stand = expm(step * standalone(1))
    else:
        evolution = np.linalg.matrix_power(expm(tau * generate(-1)) @ expm(tau * generate(1)), blocks)
        stand = np.linalg.matrix_power(expm(tau * standalone(-1)) @ expm(tau * standalone(1)), blocks)
    t = step * np.arange(int(HORIZON / step) + 1)
    x = np.r_[weights, np.zeros(2 * len(delta))]
    n = weights.astype(complex)
    c, n_coh = np.empty(len(t)), np.empty(len(t))
    for k in range(len(t)):
        c[k] = x[:len(delta)].sum()
        n_coh[k] = abs(n.sum())
        x = evolution @ x
        n = stand @ n
    return t, c, n_coh


def summary(t, c, n_coh):
    negative = np.flatnonzero(c < -1e-10)
    revival = np.diff(abs(c))
    first = np.flatnonzero(n_coh < np.exp(-1))
    return {"t_final_gamma1_units": float(t[-1]), "sample_step_gamma1_units": float(t[1]),
            "first_sample_c_below_minus_1e_minus_10": None if not len(negative) else float(t[negative[0]]),
            "min_c": float(c.min()), "largest_abs_c_increase": float(max(0, revival.max())),
            "sum_abs_c_increases": float(np.maximum(revival, 0).sum()),
            "filtered_n_coherence_end_noise_only": float(n_coh[-1]),
            "filtered_n_first_e_crossing_noise_only": None if not len(first) else float(t[first[0]])}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows, raw = [], {}
    baseline_error = 0
    for noise in ("quasistatic_gaussian", "five_rtn"):
        for sigma in (0., 5., 20.):
            if noise == "five_rtn":
                q, delta, weights = rtn_noise(sigma)
            for tau in DD:
                for ratio in RATIOS:
                    if noise == "quasistatic_gaussian":
                        count = 1 if sigma == 0 else 2401 if tau is None else 801
                        t, c, n_coh = quasistatic(sigma, ratio, tau, count)
                    else:
                        t, c, n_coh = trajectory(q, delta, weights, ratio, tau)
                    if sigma == 0:
                        w = np.sqrt(complex(1 - ratio * ratio)) / 2
                        exact = np.exp(-t / 2) * (np.cosh(w * t) + (np.sinh(w * t) / (2 * w) if w else t / 2))
                        baseline_error = max(baseline_error, float(np.max(abs(c - exact))))
                    rows.append({"noise": noise, "sigma_over_gamma1": sigma, "dd_interval_times_gamma1": tau,
                                 "two_omega_over_gamma1": ratio, **summary(t, c, n_coh)})
                    if ratio in (1., 1.1, 1.5, 2.) and sigma in (5., 20.):
                        raw[f"{noise}_{sigma}_{tau}_{ratio}"] = np.column_stack((t, c, n_coh))

    # The RTN spectrum has finite cutoffs. Use angular frequency in the same units.
    w = np.geomspace(0.02, 2., 101)
    spectrum = np.sum(4 * RATES / (4 * RATES ** 2 + w[:, None] ** 2), axis=1) / len(RATES)
    slope = np.polyfit(np.log(w), np.log(spectrum), 1)[0]
    if baseline_error > 1e-9:
        raise RuntimeError(f"Markov reference mismatch: {baseline_error}")
    checks = []
    for ratio, sigma, tau in ((1.1, 20., 0.1), (2., 5., None), (2., 20., 0.5), (1.1, 20., DD[1])):
        records = []
        base = 2400 if tau is None else 800
        for count in (base + 1, 2 * base + 1):
            t, c, n_coh = quasistatic(sigma, ratio, tau, count)
            records.append(c)
        checks.append({"ratio": ratio, "sigma": sigma, "tau": tau,
                       "max_delta": float(max(abs(records[0] - records[1]))),
                       "fine_grid": summary(t, c, n_coh)})
    out = {"gamma1_per_us": GAMMA1, "rtn_rates_over_gamma1": RATES.tolist(), "rtn_psd_fit_slope": float(slope),
           "sigma_zero_max_error": baseline_error, "gaussian_quadrature_checks": checks, "rows": rows}
    (OUT / "result.json").write_text(json.dumps(out, indent=2, allow_nan=False), encoding="utf-8")
    np.savez_compressed(OUT / "trajectories.npz", **raw)


if __name__ == "__main__":
    main()
