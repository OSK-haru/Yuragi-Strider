"""Validate the thermal asymptotic rate against full transient coherence."""
import json
import math
import os
from pathlib import Path
import sys

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

import numpy as np
from scipy.linalg import expm
from scipy.optimize import minimize_scalar
from core.physical_environment import thermal_photon_dephasing_rate

OUT = ROOT / "outputs/research/codex_checks/C6"
OCCUPATIONS = (0., 1e-4, 1e-3, 1e-2, .1, .5, 1.)
SCAN = np.unique(np.r_[np.geomspace(1e-3, 100, 180), [.05, .1, .5, 1., 2., 3., 5., 10.]])
DETECTION_FLOOR = 1e-12


def exact_parameters(nbar, ratio):
    # Dimensionless kappa = 1, v = 2 chi/kappa and positive tilt +i v n.
    v = 2 * ratio
    d = np.sqrt(1 - v * v - 2j * v * (1 + 2 * nbar))
    z0 = nbar / (1 + nbar)
    low = (1 + 2 * nbar - 1j * v - d) / (2 * (1 + nbar))
    high = (1 + 2 * nbar - 1j * v + d) / (2 * (1 + nbar))
    b = (z0 - low) * (1 - high) / ((z0 - high) * (1 - low))
    lam = (1 - 1j * v - d) / 2
    return d, b, lam


def exact(t, d, b, lam):
    w = b * np.exp(-d * t)
    coherence = np.exp(lam * t) * (1 - b) / (1 - w)
    decay_rate = -(lam - d * w / (1 - w)).real
    return coherence, decay_rate


def transient(n, ratio):
    d, b, lam = exact_parameters(n, ratio)
    gamma = thermal_photon_dephasing_rate(n, 1 / (2 * math.pi), ratio / (2 * math.pi))
    if abs(-lam.real - gamma) > 1e-11:
        raise RuntimeError(f"Asymptotic rate mismatch: {n}, {ratio}")
    if n == 0:
        return {"long_time_rate_per_kappa": 0., "min_instantaneous_rate_per_kappa": 0.,
                "min_rate_time_times_kappa": 0., "max_time_checked_times_kappa": 0.,
                "derivative_bound_proves_no_late_revival": True, "revival_detected": False}
    # Beyond this horizon the transient correction to the rate is at most half gamma.
    horizon = max(.01, np.log(abs(b) * (1 + 2 * abs(d) / gamma)) / d.real + .01)
    t = np.linspace(0, horizon, max(4001, int(30 * abs(d.imag) * horizon / (2 * math.pi))))
    _, g = exact(t, d, b, lam)
    i = int(np.argmin(g))
    min_rate, when = float(g[i]), float(t[i])
    if 0 < i < len(t) - 1:
        opt = minimize_scalar(lambda s: exact(s, d, b, lam)[1],
                              bounds=(t[i - 1], t[i + 1]), method="bounded", options={"xatol": 1e-13})
        if opt.fun < min_rate:
            min_rate, when = float(opt.fun), float(opt.x)
    return {"long_time_rate_per_kappa": gamma, "min_instantaneous_rate_per_kappa": min_rate,
            "min_rate_time_times_kappa": when, "max_time_checked_times_kappa": float(horizon),
            "derivative_bound_proves_no_late_revival": True, "revival_detected": min_rate < -DETECTION_FLOOR}


def number_state(nbar, ratio, times, count):
    levels = np.arange(count)
    up = nbar * (levels + 1)
    down = (1 + nbar) * levels
    up[-1] = 0
    q = np.diag(-up - down + 2j * ratio * levels) + np.diag(up[:-1], -1) + np.diag(down[1:], 1)
    initial = (nbar / (1 + nbar)) ** levels / (1 + nbar)
    initial /= initial.sum()
    return np.array([(expm(q * t) @ initial).sum() for t in times])


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows, boundaries, checks, raw = [], [], [], {}
    for n in OCCUPATIONS:
        bucket = [{"occupation": n, "chi_over_kappa": float(ratio), **transient(n, ratio)} for ratio in SCAN]
        rows.extend(bucket)
        changes = []
        for a, b in zip(bucket, bucket[1:]):
            if a["revival_detected"] == b["revival_detected"]:
                continue
            lo, hi = a["chi_over_kappa"], b["chi_over_kappa"]
            for _ in range(36):
                mid = (lo + hi) / 2
                if transient(n, mid)["revival_detected"] == a["revival_detected"]:
                    lo = mid
                else:
                    hi = mid
            changes.append({"tested_ratio_bracket": [a["chi_over_kappa"], b["chi_over_kappa"]],
                            "refined_revival_detection_ratio": (lo + hi) / 2,
                            "enters_revival": b["revival_detected"]})
        boundaries.append({"occupation": n, "changes": changes})
    t = np.linspace(0, 8, 4001)
    for n, ratio in ((.001, .1), (.01, .5), (.01, 4.), (.1, 4.), (1., .5), (1., 10.)):
        c, g = exact(t, *exact_parameters(n, ratio))
        raw[f"n{n}_ratio{ratio}"] = np.column_stack((t, c, g))
        anchors = np.array([0., .03, .2, .7, 1., 2., 3., 8.])
        predicted = exact(anchors, *exact_parameters(n, ratio))[0]
        a = number_state(n, ratio, anchors, 48)
        b = number_state(n, ratio, anchors, 96)
        delta = float(np.max(abs(b - predicted)))
        if delta > 1e-10:
            raise RuntimeError(f"Number-state calculation disagrees: {n}, {ratio}: {delta}")
        checks.append({"occupation": n, "chi_over_kappa": ratio, "max_error_closed_vs_96": delta,
                       "max_error_48_vs_96": float(np.max(abs(a - b)))})
    (OUT / "result.json").write_text(json.dumps({"rows": rows, "numerical_boundaries": boundaries,
                                                "checks": checks}, indent=2, allow_nan=False), encoding="utf-8")
    np.savez_compressed(OUT / "trajectories.npz", **raw)


if __name__ == "__main__":
    main()
