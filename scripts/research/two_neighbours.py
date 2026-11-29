"""Two neighbours N1 - M - N2, both running IBM's default DD: do their effects on M multiply?

The simple model S assumes the neighbours act independently: M's coherence under both is the product of what
each does alone. Here the joint pulse-level model F (three 3-level transmons, 729-dimensional Liouville space)
gives M's Ramsey coherence C(t) under five configurations: both idle, N1 alone, N2 alone, both pulsing at the
same steps ("simultaneous", as when DD fills one shared idle window), and N2 two grid steps (80 ns) after N1
("staggered"). Independence predicts, with no model of either neighbour,

    C_both(t) = C_N1(t) C_N2(t) / C_idle(t)

(phases add, decay rates add). Reported per layout, crosstalk and sample: the frequency shift each configuration
gives M (slope of arg C / C_idle), the largest |C_both - prediction|, and the power at 100 000 shots of the
likelihood-ratio test of the prediction against F (the x and y readout of ramsey_xy, ibm_kingston's readout errors,
M's median TLS rate). The test treats the single-neighbour curves as known exactly: an upper bound on what a user
who measured them could detect.

Setup (2026-11-24):
  frequencies  M 5.100 GHz and N1 5.000 GHz as rate_convergence.py's adjacent pair; N2 at 5.200 GHz ("opposite":
               the drives sit on both sides of M, so their AC Stark shifts have opposite signs) or 4.950 GHz
               ("same side"). The snapshot of ibm_kingston has no frequencies, so both are run. N1 - N2 is a
               multiple of 25 MHz, so N2's carrier makes whole turns per 40 ns grid step in N1's frame and every
               pulse map is a fixed matrix (checked on the unitaries at four start times).
  couplings    M - N1 and M - N2 each with ZZ 0.9 kHz (ibm_kingston median), J from that ZZ at the unshifted
               frequencies; no N1 - N2 coupling (two links apart).
  pulses       each N's X pulse calibrated alone with the others in |0> (rc.Chain's procedure); crosstalk of
               both N lines onto M, same magnitude.
  DD           XX at tau 0.2 us (an X every 5 grid steps); start offsets 0-4 steps averaged as in offset_check's
               "uniform" (N1's start; N2 the same or 2 steps later).
  sampled      SAMPLES points of a 2-d low-discrepancy (R2) sequence: M's shift over 5 MHz (the kick phase, as
               dd_spacing.py) and the phase theta of N2's drive (the relative phase of the two carriers, which no
               device value fixes).
  crosstalk    0, 1.4 %, 4.5 % (Kosen et al., arXiv:2403.00285: average -37 dB, worst -27 dB).

Run from the repo root:  python scripts/research/two_neighbours.py [--quick]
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

import nonstationary_test as nst  # noqa: E402
import rate_convergence as rc  # noqa: E402
import shots_to_distinguish as std  # noqa: E402
from rate_convergence import (  # noqa: E402
    ClusterDrive, PulseShape, TransmonCluster, TransmonExchangeCoupling, TransmonSpec, calibrate_pulse,
    dense_matrix_exponential, exchange_from_zz, IdleQubitSpec,
)

TAU_US = 0.2
STAGGER_STEPS = 2
LAYOUTS = {"opposite": 5.200, "same side": 4.950}       # N2's frequency, GHz
FREQ_M, FREQ_N1 = 5.100, 5.000
ALPHA_MHZ = (-330.0, -310.0, -320.0)                     # M, N1, N2
ZZ_KHZ = 0.9
XTS = (0.0, 0.014, 0.045)
SAMPLES = 16
CONFIGS = ("idle", "N1", "N2", "simultaneous", "staggered")
R2 = (0.7548776662466927, 0.5698402909980532)           # 1/g, 1/g^2, g the plastic number (Roberts' R2)
OUT = rc.OUT.parent / "two_neighbours"


def sample(k: int) -> tuple[float, float]:
    """M's shift (MHz, over 1 / tau) and N2's drive phase (rad) of sample k."""
    return ((0.5 + k * R2[0]) % 1.0) / TAU_US, 2.0 * math.pi * ((0.5 + k * R2[1]) % 1.0)


class Triple(rc.Chain):
    """M (0) coupled to N1 (1) and N2 (2); pulse maps of N1, N2 and both, in N1's drive frame."""

    def __init__(self, n2_ghz: float, crosstalk: float, m_shift_mhz: float, theta: float):
        freqs = (FREQ_M + m_shift_mhz / 1e3, FREQ_N1, n2_ghz)
        self.specs = [TransmonSpec(f, a, 3) for f, a in zip(freqs, ALPHA_MHZ)]
        base_m = TransmonSpec(FREQ_M, ALPHA_MHZ[0], 3)
        couplings = [TransmonExchangeCoupling(0, i, rc.TWO_PI * exchange_from_zz(
            (base_m, TransmonSpec(freqs[i], ALPHA_MHZ[i], 3)), ZZ_KHZ)) for i in (1, 2)]
        transfers = [(i, 0, complex(crosstalk)) for i in (1, 2)] if crosstalk else []
        self.cluster = TransmonCluster(self.specs, couplings, transfers)
        self.n = 1
        self.dim = self.cluster.dimension
        self.theta = theta
        self.zz_khz = [1e3 * self.cluster.zz_rad_per_us(0, i) / rc.TWO_PI for i in (1, 2)]

    def set_relaxation(self):
        c = self.cluster
        relax = [IdleQubitSpec(math.inf if i == 0 else rc.T1_MEDIAN_US, rc.TPHI_US, 0.0, 3, s.frequency_ghz,
                               s.anharmonicity_mhz) for i, s in enumerate(self.specs)]
        step = dense_matrix_exponential(c.generator(relax) * rc.STEP_US)
        cals = {i: calibrate_pulse(c, i, math.pi, rc.STEP_US, PulseShape("gaussian")) for i in (1, 2)}
        phases = {1: 0.0, 2: self.theta}

        def drives(lines, t0):
            return tuple(ClusterDrive(i, t0, rc.STEP_US, cals[i].amplitude_scale * math.pi, PulseShape("gaussian"),
                                      phase_rad=phases[i], drag_us=cals[i].drag_us) for i in lines)

        omega = np.array([rc.TWO_PI * 1e3 * s.frequency_ghz for s in self.specs])
        self._k = np.array(c.labels, dtype=float) @ (omega[1] - omega)
        for lines in ((1,), (2,), (1, 2)):                        # the frame property, on the unitaries
            u0 = c.unitary(0.0, rc.STEP_US, drives(lines, 0.0))
            for t0 in (rc.STEP_US, 7 * rc.STEP_US, 123 * rc.STEP_US, 2501 * rc.STEP_US):
                u = np.exp(-1j * self._k * t0)
                if np.max(np.abs(c.unitary(t0, t0 + rc.STEP_US, drives(lines, t0)) - u[:, None] * u0 / u[None, :])) > 1e-9:
                    raise RuntimeError(f"the pulse of lines {lines} at t0 is not the t0 = 0 pulse in N1's frame")
                d = self.frame(t0)
                if np.max(np.abs(d[:, None] * step / d[None, :] - step)) > 1e-9:
                    raise RuntimeError("the idle step does not commute with the drive-frame rotation")
        back = 1.0 / self.frame(rc.STEP_US)
        self.step = back[:, None] * step
        self.maps = {"idle": self.step}
        for name, lines in (("p1", (1,)), ("p2", (2,)), ("both", (1, 2))):
            self.maps[name] = back[:, None] * c.propagator(0.0, rc.STEP_US, drives(lines, 0.0), relax)
        self.calibrations = cals


def pattern(config: str, period: int) -> list[str]:
    """The map at each step of one period that starts with N1's pulse (N2's alone for "N2")."""
    seq = ["idle"] * period
    if config in ("N1", "N2"):
        seq[0] = "p1" if config == "N1" else "p2"
    elif config == "simultaneous":
        seq[0] = "both"
    elif config == "staggered":
        seq[0], seq[STAGGER_STEPS] = "p1", "p2"
    return seq


def coherence(chain: Triple, config: str, t_steps: list[int]) -> np.ndarray:
    """M's Ramsey coherence at the grid steps, averaged over the start offsets of the pulse train."""
    period = int(round(TAU_US / rc.STEP_US))
    seq = [chain.maps[n] for n in pattern(config, period)]
    one = seq[0]
    for m in seq[1:]:
        one = m @ one
    powers = [one]                                  # this configuration only: dropped when it returns
    offsets = [0] if config == "idle" else list(range(period))
    out = np.zeros(len(t_steps), dtype=complex)
    for off in offsets:
        vec, s = chain.initial("plus", 0), 0
        for i, target in enumerate(t_steps):
            while s < target and (s < off or (s - off) % period):
                vec = (chain.step if s < off else seq[(s - off) % period]) @ vec
                s += 1
            whole = (target - s) // period
            vec = chain._apply(powers, vec, whole)
            s += whole * period
            while s < target:
                vec = seq[(s - off) % period] @ vec
                s += 1
            out[i] += chain.readout(chain.to_lab(vec, s * rc.STEP_US))[1] / len(offsets)
    return out


def job(n2_ghz: float, xt: float, k: int) -> dict:
    shift, theta = sample(k)
    began = time.time()
    chain = Triple(n2_ghz, xt, shift, theta)
    chain.set_relaxation()
    t = rc.beat_safe_grid(ZZ_KHZ, rc.T2_DELAYS[-1], len(rc.T2_DELAYS), rc.STEP_US)
    steps = [int(round(x / rc.STEP_US)) for x in t]
    curves = {cfg: coherence(chain, cfg, steps) for cfg in CONFIGS}
    return {"times": rc.STEP_US * np.array(steps), "curves": curves, "zz_khz": chain.zz_khz, "shift_mhz": shift,
            "theta": theta, "seconds": time.time() - began,
            "leakage": [chain.calibrations[i].leakage for i in (1, 2)]}


def analyse(r: dict, tls_rate: float) -> dict:
    t, c = r["times"], r["curves"]
    keep = t > 0
    ref = c["idle"][keep]
    slope = {cfg: float(np.polyfit(t[keep], np.unwrap(np.angle(c[cfg][keep] / ref)), 1)[0]) for cfg in CONFIGS[1:]}
    decay = {cfg: float(-np.polyfit(t[keep], np.log(np.abs(c[cfg][keep] / ref)), 1)[0]) for cfg in CONFIGS[1:]}
    predicted = c["N1"] * c["N2"] / c["idle"]
    tls = np.exp(-0.5 * tls_rate * t)
    out = {"shift_rad_us": slope, "extra_decay_per_us": decay}
    keep_xy = np.tile(keep, 2)
    shots = std.SHOTS_PER_CURVE // int(keep_xy.sum())
    for cfg in ("simultaneous", "staggered"):
        p_f = std.readout("ramsey_xy", c[cfg] * tls, nst.SPAM)[keep_xy]
        p_s = std.readout("ramsey_xy", predicted * tls, nst.SPAM)[keep_xy]
        power, n_star = std.known_test(p_f, p_s, shots)
        out[cfg] = {"max_residual": float(np.max(np.abs(c[cfg] - predicted))), "power": power, "n_star": n_star,
                    "shift_vs_sum": slope[cfg] - slope["N1"] - slope["N2"]}
    return out


def main() -> None:
    quick = "--quick" in sys.argv
    OUT.mkdir(parents=True, exist_ok=True)
    _, tls_rate = rc.calibrate_density()
    samples = 2 if quick else SAMPLES
    xts = (0.0, 0.045) if quick else XTS
    keys = [(layout, xt, k) for layout in LAYOUTS for xt in xts for k in range(samples)]
    began = time.time()
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as pool:
        raw = dict(zip(keys, pool.map(job, *zip(*[(LAYOUTS[l], x, k) for l, x, k in keys]))))
    rows = []
    zeta = rc.TWO_PI * ZZ_KHZ / 1e3
    print(f"M's frequency shift from each configuration / ZZ (rad/us over {zeta:.5f}); independence: max |C_both - "
          f"C_N1 C_N2 / C_idle| and LR power at {std.SHOTS_PER_CURVE} shots (ramsey_xy); median [min-max] over "
          f"{samples} samples")
    for layout in LAYOUTS:
        for xt in xts:
            res = [analyse(raw[(layout, xt, k)], tls_rate) for k in range(samples)]
            q = lambda v: f"{np.median(v):+.4f} [{min(v):+.4f} {max(v):+.4f}]"
            text = " ".join(f"{cfg} {q([r['shift_rad_us'][cfg] / zeta for r in res])}" for cfg in CONFIGS[1:])
            print(f"  {layout:9s} xt={xt:.3f} shift/ZZ: {text}")
            for cfg in ("simultaneous", "staggered"):
                v = [r[cfg] for r in res]
                print(f"  {'':9s} {'':9s} {cfg:12s} max|resid| {np.median([x['max_residual'] for x in v]):.2e} "
                      f"(max {max(x['max_residual'] for x in v):.2e})  shift - sum / ZZ "
                      f"{q([x['shift_vs_sum'] / zeta for x in v])}  power {np.median([x['power'] for x in v]):.3f} "
                      f"(max {max(x['power'] for x in v):.3f})", flush=True)
            for k, r in enumerate(res):
                rows.append({"layout": layout, "crosstalk": xt, "sample": k, "shift_mhz": raw[(layout, xt, k)]["shift_mhz"],
                             "theta": raw[(layout, xt, k)]["theta"], "zz_khz": raw[(layout, xt, k)]["zz_khz"],
                             "leakage": raw[(layout, xt, k)]["leakage"], **r,
                             "curves": {cfg: [[z.real, z.imag] for z in raw[(layout, xt, k)]["curves"][cfg]]
                                        for cfg in CONFIGS},
                             "times": raw[(layout, xt, k)]["times"].tolist()})
    print(f"{time.time() - began:.0f} s on {os.cpu_count()} processes; per job median "
          f"{np.median([v['seconds'] for v in raw.values()]):.0f} s")
    (OUT / ("quick.json" if quick else "result.json")).write_text(json.dumps(rows, indent=1, default=float),
                                                                  encoding="utf-8")


if __name__ == "__main__":
    main()
