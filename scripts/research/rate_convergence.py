"""Does the decay rate a user measures in their region settle within a 15-minute session?

Two environments act on "my" qubit M:

  Part A  a neighbouring user's qubit N (adjacent to M, or two links away through an idle qubit X) running a
          workload. Pulse-level Lindblad evolution of the coupled transmons (TransmonCluster, 3 levels each,
          dressed frame of the measured frequencies, calibrated 40 ns Gaussian X pulses with DRAG on N's line).
          My measurements are ideal and instantaneous (preparation, echo pi, readout): only the neighbour acts.
          Output: T1, Ramsey T2* and echo T2E of M, each as the first 1/e time of the noiseless decay curve,
          sampled at least 8 times per ZZ period (a coarser grid aliases the ZZ beat), and the largest value
          the curve returns to after that time (a beat or a periodic neighbour makes the decay non-monotonic).

  Part B  TLS defects near M's 0-1 frequency, eliminated adiabatically (g << TLS linewidth, Lisenfeld 2019):
          each adds 2 g^2 G / (G^2 + d^2) to M's relaxation rate, d drifting with spectral diffusion. A device
          runs 32 back-to-back 15-minute sessions; the user measures T1, T2*, T2E once a minute (1000 shots per
          delay point), fitted as a user would. The neighbour is the strongest ibm_kingston-like case of Part A
          (ZZ 0.9 kHz), whose curves stay exponential; the 54 kHz cases beat and have no single rate to fit.
          Three treatments of the TLS frequencies (Klimov 2018 sees both regimes, in different TLS):
            frozen     no motion (what shot noise alone gives)
            diffusive  Gaussian increments, sigma(t) = 2 D sqrt(t), D = 2.5 MHz/sqrt(h); the factor 2 is the
                       paper's (checked on the glyph positions of its PDF: "2 Dt^1/2", no radical; only
                       2 D sqrt(t) has the units of D)
            telegraph  no diffusion; one thermal fluctuator per TLS shifts it by +-j/2. The jump j = 2 g_zz comes
                       from a 1/r^3 dipole coupling to fluctuators spread uniformly in space, so p(j) ~ 1/j^2;
                       cut at 1 MHz below (smaller jumps belong to the diffusive regime) and at 60 MHz above
                       (Klimov's largest). Switching rates log-uniform 50 uHz-5 mHz (Klimov: ~1/Gamma over that
                       range; Schlor 2019: ~1 mHz).

Numbers and where they come from
  T1 = 283 us, T2 = 144 us      ibm_kingston medians (data/device_snapshots, 2026-04-15); T_phi from them.
                                M's whole T1 is TLS loss: the TLS density is lowered from the 2019 sample's
                                23 / GHz until the median T1 is 283 us (upper bound of the TLS's influence).
  ZZ 0.9 kHz                    ibm_kingston median coupling (decisions.md, Farokhi et al.)
  ZZ 54 kHz                     J/2pi = 2 MHz at 100 MHz detuning: a fixed-coupler-like value, no device's
  drive crosstalk 0.02          inside the measured 0.16-4.5 % (decisions.md)
  TLS g/2pi 50-400 kHz log-uniform, coherence 50-100 ns     Lisenfeld 2019 (surface TLS), Klimov 2018
  M - N detuning 100 MHz plus a shift of M sampled over one full turn of the kick phase (detuning_shifts):
  until 2026-11-18 the frequencies sat on a 25 MHz grid, which made every crosstalk / cross-resonance kick
  land in phase with the last (100 MHz x 1 us = 100 whole turns) and built up M's excitation coherently.
  No device value fixes that phase, so it is sampled; the pulse map is exact at any frequency in the drive
  frame (checked against the propagator at start).

Not modelled: readout and reset of the neighbour (and their photons), TLS on the 1-2 transition, the
neighbour's own TLS, thermal population, measurement errors of M.

Run from the repo root:  python scripts/research/rate_convergence.py [--quick] [--reuse-a]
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

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core.attack_simulation.pulse_shape import PulseShape  # noqa: E402
from core.cptp_liouvillian import dense_matrix_exponential  # noqa: E402
from core.experimental_isolation_physics.idle_evolution import IdleQubitSpec  # noqa: E402
from core.experimental_isolation_physics.pulse_calibration import calibrate_pulse  # noqa: E402
from core.experimental_isolation_physics.transmon_cluster import (  # noqa: E402
    ClusterDrive, TransmonCluster, TransmonSpec, exchange_from_zz,
)
from core.pulse_transmon_network import TransmonExchangeCoupling  # noqa: E402

QUICK = "--quick" in sys.argv
TWO_PI = 2.0 * math.pi
OUT = Path(__file__).resolve().parents[2] / "outputs" / "research" / "rate_convergence"

# ---------------- PARAMETERS ----------------
T1_MEDIAN_US, T2_MEDIAN_US = 283.0, 144.0
TPHI_US = 1.0 / (1.0 / T2_MEDIAN_US - 0.5 / T1_MEDIAN_US)
STEP_US = 0.040                         # grid step = neighbour's X pulse length
ZZ_KHZ = (0.9, 54.0)
CROSSTALK = 0.02
ALPHA = {"M": -330.0, "X": -320.0, "N": -310.0}
ADJACENT = {"M": 5.100, "N": 5.000}                   # M - N
DISTANCE2 = {"M": 5.100, "X": 4.950, "N": 5.050}      # M - X - N
T1_DELAYS = np.linspace(0.0, 1600.0, 21)              # us; long enough for the TLS-free stretches
T2_DELAYS = np.linspace(0.0, 640.0, 33)
ECHO_DELAYS = np.linspace(0.0, 640.0, 17)
OFFSETS = 4 if QUICK else 8                           # start offsets of a periodic workload per run
SHOTS = 1000
SESSION_MIN, MEASURE_EVERY_MIN, SESSIONS = 15, 1, 32
DEVICES = 20 if QUICK else 200
TLS_PER_GHZ, TLS_WINDOW_MHZ = 23.0, 300.0
G_KHZ = (50.0, 400.0)
TLS_COHERENCE_NS = (50.0, 100.0)
DIFFUSIVITY = 2.5                                     # MHz / sqrt(hour)
JUMP_MHZ, SWITCH_HZ = (1.0, 60.0), (50e-6, 5e-3)
SEED = 20261117
# --------------------------------------------


# ===================== Part A: the neighbour =====================

class Chain:
    """M (index 0) coupled to N directly or through X, with N's calibrated X pulse.

    ``m_shift_mhz`` moves M's frequency. The phase of each kick N's pulse gives M is (f_N - f_M) times the
    pulse time, so it is the fractional part of (f_N - f_M) x period that decides whether kicks add up; no
    device value fixes it, so callers sample it with ``detuning_shifts``.
    """

    def __init__(self, position: str, zz_khz: float, crosstalk: float, m_shift_mhz: float = 0.0):
        freqs = dict(ADJACENT if position == "adjacent" else DISTANCE2)
        freqs["M"] += m_shift_mhz / 1e3
        names = list(freqs)
        specs = [TransmonSpec(freqs[n], ALPHA[n], 3) for n in names]
        # J from the requested M-N ZZ at this M-N detuning; the same J on both links two apart
        j_mhz = exchange_from_zz((TransmonSpec(freqs["M"], ALPHA["M"], 3),
                                  TransmonSpec(ADJACENT["N"], ALPHA["N"], 3)), zz_khz)
        couplings = [TransmonExchangeCoupling(i, i + 1, TWO_PI * j_mhz) for i in range(len(names) - 1)]
        self.n = len(names) - 1
        transfers = [(self.n, 0, complex(crosstalk))] if crosstalk else []
        self.cluster = TransmonCluster(specs, couplings, transfers)
        self.j_mhz = j_mhz
        self.zz_mn_khz = 1e3 * self.cluster.zz_rad_per_us(0, self.n) / TWO_PI
        self.dim = self.cluster.dimension
        self.specs = specs
        self._relax = None
        self._powers: list[np.ndarray] = []

    def set_relaxation(self):
        """M has no T1 of its own here (its TLS add it outside); the other transmons relax at the medians."""
        self._relax = [IdleQubitSpec(math.inf if i == 0 else T1_MEDIAN_US, TPHI_US, 0.0, 3, s.frequency_ghz,
                                     s.anharmonicity_mhz) for i, s in enumerate(self.specs)]
        c = self.cluster
        self.step = dense_matrix_exponential(c.generator(self._relax) * STEP_US)
        cal = calibrate_pulse(c, self.n, math.pi, STEP_US, PulseShape("gaussian"))
        self.calibration = cal

        def pulse_at(t0):
            d = ClusterDrive(self.n, t0, STEP_US, cal.amplitude_scale * math.pi, PulseShape("gaussian"),
                             drag_us=cal.drag_us)
            return c.propagator(t0, t0 + STEP_US, (d,), self._relax)

        # Drive frame. The cluster's driven pieces run in the frame K = sum_i n_i (w_N - w_i) of N's carrier, so a
        # pulse at t0 is the t0 = 0 pulse conjugated by exp(-i K t0); the undriven generator commutes with that
        # conjugation (diagonal H, ladder and number operators). With w = d(t)^-1 vec, d(t) the superoperator of
        # exp(-i K t), both the idle step and the pulse are fixed matrices at any frequencies (checked below).
        omega = np.array([TWO_PI * 1e3 * s.frequency_ghz for s in self.specs])
        occupation = np.array(c.labels, dtype=float)
        self._k = occupation @ (omega[self.n] - omega)
        p0 = pulse_at(0.0)
        # The frame property is checked on the pulse's unitary (closed system, 1 % of a sliced map's cost); the
        # relaxation part is the idle step's dissipator, whose commuting with the frame is checked just below.
        def pulse_unitary(t0):
            d = ClusterDrive(self.n, t0, STEP_US, cal.amplitude_scale * math.pi, PulseShape("gaussian"),
                             drag_us=cal.drag_us)
            return c.unitary(t0, t0 + STEP_US, (d,))

        u0 = pulse_unitary(0.0)
        for t0 in (STEP_US, 7 * STEP_US, 123 * STEP_US, 2501 * STEP_US):
            u = np.exp(-1j * self._k * t0)
            if np.max(np.abs(pulse_unitary(t0) - u[:, None] * u0 / u[None, :])) > 1e-9:
                raise RuntimeError("the pulse at t0 is not the t0 = 0 pulse in the drive frame")
            d = self.frame(t0)
            if np.max(np.abs(d[:, None] * self.step / d[None, :] - self.step)) > 1e-9:
                raise RuntimeError("the idle step does not commute with the drive-frame rotation")
        back = 1.0 / self.frame(STEP_US)
        self.step = back[:, None] * self.step
        self.pulse = back[:, None] * p0
        self._powers = self._binary_powers(self.step)
        self._period_powers: dict[int, list[np.ndarray]] = {}

    def frame(self, t_us: float) -> np.ndarray:
        """Diagonal of the superoperator rho -> U rho U^dag, U = exp(-i K t) (column-major vectorization)."""
        u = np.exp(-1j * self._k * t_us)
        return np.kron(u.conj(), u)

    @staticmethod
    def _binary_powers(m: np.ndarray) -> list[np.ndarray]:
        return [m]                                     # m^(2^k); _apply squares further only when a call needs it

    @staticmethod
    def _apply(powers: list[np.ndarray], vec: np.ndarray, times: int) -> np.ndarray:
        k = 0
        while times > 0:
            if k == len(powers):
                powers.append(powers[-1] @ powers[-1])
            if times & 1:
                vec = powers[k] @ vec
            times >>= 1
            k += 1
        return vec

    def advance(self, vec: np.ndarray, steps: int) -> np.ndarray:
        return self._apply(self._powers, vec, steps)

    def periods(self, vec: np.ndarray, period_steps: int, count: int) -> np.ndarray:
        """``count`` whole periods that start right after a pulse: idle for period - 1 steps, then the pulse."""
        if period_steps not in self._period_powers:
            one = self.pulse @ np.linalg.matrix_power(self.step, period_steps - 1)
            self._period_powers[period_steps] = self._binary_powers(one)
        return self._apply(self._period_powers[period_steps], vec, count)

    def to_lab(self, vec: np.ndarray, t_us: float) -> np.ndarray:
        return self.frame(t_us) * vec

    def to_drive(self, vec: np.ndarray, t_us: float) -> np.ndarray:
        return vec / self.frame(t_us)

    # ----- states and readouts (dressed labels, M is transmon 0) -----
    def labels_with(self, m_level: int, n_level: int) -> int:
        label = [0] * len(self.specs)
        label[0], label[self.n] = m_level, n_level
        return self.cluster.label_index(label)

    def initial(self, kind: str, n_level: int) -> np.ndarray:
        rho = np.zeros((self.dim, self.dim), dtype=complex)
        a, b = self.labels_with(0, n_level), self.labels_with(1, n_level)
        if kind == "excited":
            rho[b, b] = 1.0
        else:                                   # |+> on M
            rho[a, a] = rho[b, b] = rho[a, b] = rho[b, a] = 0.5
        return rho.flatten(order="F")

    def readout(self, vec: np.ndarray) -> tuple[float, complex]:
        rho = vec.reshape(self.dim, self.dim, order="F")
        p1, coh = 0.0, 0.0j
        for i, label in enumerate(self.cluster.labels):
            if label[0] == 1:
                p1 += rho[i, i].real
                lower = list(label)
                lower[0] = 0
                coh += 2.0 * rho[self.cluster.label_index(lower), i]
        return p1, coh

    def echo_pi(self, vec: np.ndarray) -> np.ndarray:
        """Ideal instantaneous pi on M's 0-1 levels (x axis), others untouched."""
        perm = np.arange(self.dim)
        for i, label in enumerate(self.cluster.labels):
            if label[0] in (0, 1):
                other = list(label)
                other[0] = 1 - label[0]
                perm[i] = self.cluster.label_index(other)
        rho = vec.reshape(self.dim, self.dim, order="F")
        return rho[np.ix_(perm, perm)].flatten(order="F")


def pulse_steps(workload: dict, offset_steps: int, horizon_steps: int) -> list[int]:
    """Grid steps at which N's X pulse runs."""
    period = workload.get("period_us")
    if period is None:
        return []
    p = int(round(period / STEP_US))
    return list(range(offset_steps % p, horizon_steps, p))


def evolve(chain: Chain, vec: np.ndarray, schedule: tuple[int, int] | None, start: int, stop: int) -> np.ndarray:
    """Drive-frame state from grid step ``start`` to ``stop``; ``schedule`` = (period, offset) in steps, the pulses
    running at every step s >= offset with s = offset (mod period); None = no pulses."""
    if schedule is None:
        return chain.advance(vec, stop - start)
    period, offset = schedule
    first = offset if start <= offset else start + (offset - start) % period
    if first >= stop:
        return chain.advance(vec, stop - start)
    vec = chain.pulse @ chain.advance(vec, first - start)
    whole, rest = divmod(stop - first - 1, period)
    return chain.advance(chain.periods(vec, period, whole), rest)


def curves(chain: Chain, workload: dict, t1_delays=T1_DELAYS, t2_delays=T2_DELAYS, echo_delays=ECHO_DELAYS) -> dict:
    """Ensemble-averaged decay curves of M under the neighbour's workload, on the grid times nearest the delays."""
    n_levels = [0, 1] if workload.get("static_mixed") else [0]
    period = workload.get("period_us")
    offsets = workload.get("offsets_steps") or (  # a caller may fix the pulses' start steps
        [int(round(k * period / STEP_US / OFFSETS)) for k in range(OFFSETS)] if period else [0])
    t1_steps = [int(round(t / STEP_US)) for t in t1_delays]
    t2_steps = [int(round(t / STEP_US)) for t in t2_delays]
    echo_half = [int(round(t / 2 / STEP_US)) for t in echo_delays]
    p1 = np.zeros(len(t1_steps))
    coh = np.zeros(len(t2_steps), dtype=complex)
    echo = np.zeros(len(echo_half), dtype=complex)
    weight = 1.0 / (len(n_levels) * len(offsets))
    for n_level in n_levels:
        for off in offsets:
            schedule = (int(round(period / STEP_US)), off) if period else None
            for kind, steps, out in (("excited", t1_steps, "p1"), ("plus", t2_steps, "coh")):
                vec, t = chain.initial(kind, n_level), 0
                for i, s in enumerate(steps):
                    vec = evolve(chain, vec, schedule, t, s)
                    t = s
                    a, b = chain.readout(chain.to_lab(vec, s * STEP_US))
                    if out == "p1":
                        p1[i] += weight * a
                    else:
                        coh[i] += weight * b
            vec, t = chain.initial("plus", n_level), 0
            for i, h in enumerate(echo_half):                 # first halves are one pass; second halves each
                vec = evolve(chain, vec, schedule, t, h)
                t = h
                mid = chain.to_drive(chain.echo_pi(chain.to_lab(vec, h * STEP_US)), h * STEP_US)
                end = evolve(chain, mid, schedule, h, 2 * h)
                echo[i] += weight * np.conj(chain.readout(chain.to_lab(end, 2 * h * STEP_US))[1])  # pi swaps 0, 1
    return {"p1": p1, "coh": coh, "echo": echo, "t1_delays": STEP_US * np.array(t1_steps),
            "t2_delays": STEP_US * np.array(t2_steps), "echo_delays": 2 * STEP_US * np.array(echo_half)}


def one_over_e(times: np.ndarray, values: np.ndarray) -> float:
    """First time the curve falls to 1/e of its start (linear interpolation in log); inf if never."""
    v = np.abs(values) / abs(values[0])
    target = math.exp(-1.0)
    for i in range(1, len(v)):
        if v[i] <= target:
            lo, hi = max(v[i - 1], 1e-300), max(v[i], 1e-300)
            frac = (math.log(lo) - math.log(target)) / (math.log(lo) - math.log(hi))
            return float(times[i - 1] + frac * (times[i] - times[i - 1]))
    return math.inf


WORKLOADS = [
    ("idle", {}),
    ("holds |0>/|1> at random", {"static_mixed": True}),
    ("X every 100 us", {"period_us": 100.0}),
    ("X every 10 us", {"period_us": 10.0}),
    ("X every 1 us", {"period_us": 1.0}),
]


SHIFT_COUNT = 16          # kick phases sampled per pulsed condition; the first half is reported too, as a check


def detuning_shifts(count: int = SHIFT_COUNT, workloads=None) -> list[float]:
    """Shifts of M (MHz) that spread the kick phase evenly over a full turn for every workload period.

    The span 1 / (shortest period) turns the phase once per shortest period and a whole number of times for
    the longer ones (1, 10, 100 us); the golden-ratio sequence covers [0, span) evenly at any count and in any
    prefix, with no point placed by hand.
    """
    span = 1.0 / min(w["period_us"] for _, w in (workloads or WORKLOADS) if "period_us" in w)
    golden = (math.sqrt(5.0) - 1.0) / 2.0
    return [span * ((k + 1) * golden % 1.0) for k in range(count)]


def beat_safe_grid(zz_khz: float, span_us: float, coarse_points: int, step_multiple: float) -> np.ndarray:
    """Delays at least 8 per ZZ period (|ZZ| in kHz), never coarser than ``coarse_points`` over ``span_us``."""
    coarse = span_us / (coarse_points - 1)
    fine = 1e3 / (8.0 * abs(zz_khz)) if zz_khz else coarse
    step = max(step_multiple, step_multiple * math.floor(min(coarse, fine) / step_multiple))
    return np.arange(0.0, span_us + 0.5 * step, step)


def first_e_and_return(times: np.ndarray, values: np.ndarray) -> tuple[float, float]:
    """First 1/e time, and the largest |value| / |value(0)| after it (1/e or less = no return)."""
    t = one_over_e(times, values)
    v = np.abs(values) / abs(values[0])
    after = v[times > t] if math.isfinite(t) else np.array([])
    return t, float(after.max()) if after.size else math.nan


def part_a_task(pos: str, zz: float, xt: float, shift: float, names: tuple[str, ...],
                tls_rate_per_us: float) -> dict:
    """One chain (one setup and calibration), every listed workload: M's T1, T2* and T2E with their returns."""
    chain = Chain(pos, zz, xt, shift)
    chain.set_relaxation()
    t2 = beat_safe_grid(chain.zz_mn_khz, T2_DELAYS[-1], len(T2_DELAYS), STEP_US)
    echo = beat_safe_grid(chain.zz_mn_khz, ECHO_DELAYS[-1], len(ECHO_DELAYS), 2 * STEP_US)
    out = {}
    for name in names:
        c = curves(chain, dict(WORKLOADS)[name], T1_DELAYS, t2, echo)
        out[name] = {
            "T1": one_over_e(c["t1_delays"], c["p1"] * np.exp(-tls_rate_per_us * c["t1_delays"])),
            "T2star": first_e_and_return(c["t2_delays"], c["coh"] * np.exp(-0.5 * tls_rate_per_us * c["t2_delays"])),
            "T2echo": first_e_and_return(c["echo_delays"],
                                         c["echo"] * np.exp(-0.5 * tls_rate_per_us * c["echo_delays"])),
            "zz_mn_khz": chain.zz_mn_khz, "j_mhz": chain.j_mhz, "t2_step_us": float(t2[1] - t2[0]),
            "pulse_infidelity": chain.calibration.infidelity}
    return out


def part_a(tls_rate_per_us: float) -> list[dict]:
    """Every condition, in parallel: one task per (chain, kick phase); a pulsed workload is sampled over the
    kick phases of ``detuning_shifts`` (median and range reported), an unpulsed one needs a single chain."""
    conditions = [(pos, zz, xt) for pos in ("adjacent", "distance2") for zz in ZZ_KHZ for xt in (0.0, CROSSTALK)]
    shifts = detuning_shifts()
    pulsed = tuple(n for n, w in WORKLOADS if "period_us" in w)
    still = tuple(n for n, w in WORKLOADS if "period_us" not in w)
    began = time.time()
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as pool:
        jobs = {}
        for pos, zz, xt in conditions:
            if not xt:                                  # crosstalk only acts while N is driven
                jobs[(pos, zz, xt, None)] = pool.submit(part_a_task, pos, zz, xt, 0.0, still, tls_rate_per_us)
            for k, shift in enumerate(shifts):
                jobs[(pos, zz, xt, k)] = pool.submit(part_a_task, pos, zz, xt, shift, pulsed, tls_rate_per_us)
        results = {key: job.result() for key, job in jobs.items()}
    rows = []
    for pos, zz, xt in conditions:
        for name in (still if not xt else ()) + pulsed:
            keys = [(pos, zz, xt, None)] if name in still else [(pos, zz, xt, k) for k in range(len(shifts))]
            per = [results[key][name] for key in keys]

            def values(key, i=0):
                return [p[key] if key == "T1" else p[key][i] for p in per]

            row = {"position": pos, "zz_setting_khz": zz, "zz_mn_khz": round(per[0]["zz_mn_khz"], 6),
                   "j_mhz": round(per[0]["j_mhz"], 4), "crosstalk": xt, "workload": name, "kick_phases": len(per),
                   "t2_step_us": per[0]["t2_step_us"], "pulse_infidelity": per[0]["pulse_infidelity"]}
            for key in ("T1", "T2star", "T2echo"):
                row[f"{key}_us"] = float(np.median(values(key)))
                row[f"{key}_range_us"] = [float(min(values(key))), float(max(values(key)))]
                row[f"{key}_us_first_half"] = float(np.median(values(key)[:max(1, len(per) // 2)]))
                if key != "T1":
                    row[f"{key}_return"] = float(np.median(values(key, 1)))
            rows.append(row)
            span = lambda key: f"[{row[key + '_range_us'][0]:.1f}-{row[key + '_range_us'][1]:.1f}]"
            print(f"  {pos:9s} ZZ={zz:5.1f} xt={xt:.2f} {name:24s} T1={row['T1_us']:7.1f} {span('T1')} "
                  f"T2*={row['T2star_us']:7.1f} {span('T2star')} (back to {row['T2star_return']:.2f}) "
                  f"T2E={row['T2echo_us']:7.1f} {span('T2echo')} (back to {row['T2echo_return']:.2f})", flush=True)
    print(f"  ({time.time() - began:.0f} s on {os.cpu_count()} processes)")
    return rows


# ===================== Part B: TLS and sessions =====================

def sample_tls(rng: np.random.Generator, density: float) -> dict:
    count = rng.poisson(density * 2 * TLS_WINDOW_MHZ / 1e3)
    return {
        "detuning_mhz": rng.uniform(-TLS_WINDOW_MHZ, TLS_WINDOW_MHZ, count),
        "g_rad_us": TWO_PI * 1e-3 * np.exp(rng.uniform(*np.log(G_KHZ), count)),
        "gamma_per_us": 1e3 / rng.uniform(*TLS_COHERENCE_NS, count),
        "jump_mhz": 1.0 / rng.uniform(1.0 / JUMP_MHZ[1], 1.0 / JUMP_MHZ[0], count),   # p(j) ~ 1/j^2
        "switch_per_min": 60.0 * np.exp(rng.uniform(*np.log(SWITCH_HZ), count)),
        "tf_state": rng.choice([-1.0, 1.0], count),
    }


def tls_rate(tls: dict, detuning_mhz: np.ndarray) -> float:
    d = TWO_PI * detuning_mhz                                   # rad/us
    g, gam = tls["g_rad_us"], tls["gamma_per_us"]
    return float(np.sum(2.0 * g * g * gam / (gam * gam + d * d)))


def calibrate_density() -> tuple[float, float]:
    """TLS density that gives the device's median T1 with TLS as M's only relaxation; and the median TLS rate.

    With the 2019 sample's 23 / GHz the TLS alone give a median T1 of about 190 us, below ibm_kingston's 283 us:
    the newer device has fewer (or weaker) TLS. Lowering the density keeps the measured g and linewidths and
    treats M's whole T1 as TLS loss, the upper bound of the TLS's influence.
    """
    def median_t1(density):
        rng = np.random.default_rng(SEED + 1)               # same draws for every density: monotone in it
        rates = np.array([tls_rate(t, t["detuning_mhz"]) for t in (sample_tls(rng, density) for _ in range(4000))])
        return float(1.0 / np.median(rates))                 # median of 1/rate = 1/median of rate
    lo, hi = 1.0, TLS_PER_GHZ
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if median_t1(mid) > T1_MEDIAN_US:
            lo = mid
        else:
            hi = mid
    density = 0.5 * (lo + hi)
    return density, 1.0 / median_t1(density)            # (density, median TLS rate)


def fit_decay(times: np.ndarray, values: np.ndarray, floor: float) -> float:
    """A user's fit: A exp(-t/T) by weighted log-linear least squares on points above ``floor``."""
    keep = values > floor
    if keep.sum() < 3:
        return math.nan
    t, y = times[keep], np.log(values[keep])
    w = values[keep]                                            # var(log y) ~ 1/y^2 for counting noise
    a = np.vstack([np.ones_like(t), t]).T
    coef, *_ = np.linalg.lstsq(a * w[:, None], y * w, rcond=None)
    return -1.0 / coef[1] if coef[1] < 0 else math.inf


WINDOWS_US = (25.0, 50.0, 100.0, 200.0, 400.0, 800.0, 1600.0, 3200.0, 6400.0)


def window_for(value_us: float) -> float:
    """The sweep a user sets after a first look: the shortest standard window of at least 3 times the value."""
    return next((w for w in WINDOWS_US if w >= 3.0 * value_us), WINDOWS_US[-1])


def window_curves(chain: Chain, workload: dict) -> dict:
    """Decay curves of M for every standard window (T1: 21 delays, Ramsey: 33, echo: 17)."""
    period = 1e3 / abs(chain.zz_mn_khz) if chain.zz_mn_khz else math.inf
    if any(w / 16 > period / 8 for w in WINDOWS_US if w <= window_for(TPHI_US)):   # the Ramsey/echo sweeps
        raise RuntimeError("the session sweeps would alias this neighbour's ZZ beat")
    return {w: curves(chain, workload, np.linspace(0, w, 21), np.linspace(0, w, 33), np.linspace(0, w, 17))
            for w in WINDOWS_US}


def measure(rng, t1_curve: dict, t2_curve: dict, rate: float) -> tuple[float, float, float]:
    """One T1 / Ramsey / echo measurement with shot noise, given the extra TLS rate (1/us)."""
    T1_DELAYS, T2_DELAYS, ECHO_DELAYS = t1_curve["t1_delays"], t2_curve["t2_delays"], t2_curve["echo_delays"]
    curve = {"p1": t1_curve["p1"], "coh": t2_curve["coh"], "echo": t2_curve["echo"]}
    p1 = np.clip(curve["p1"] * np.exp(-rate * T1_DELAYS), 0, 1)
    p1 = rng.binomial(SHOTS, p1) / SHOTS

    def coherence(c, delays):
        c = c * np.exp(-0.5 * rate * delays)
        px = rng.binomial(SHOTS, np.clip(0.5 * (1 + c.real), 0, 1)) / SHOTS
        py = rng.binomial(SHOTS, np.clip(0.5 * (1 + c.imag), 0, 1)) / SHOTS
        return np.abs((2 * px - 1) + 1j * (2 * py - 1))

    floor = 3.0 / math.sqrt(SHOTS)
    return (fit_decay(T1_DELAYS, p1, floor), fit_decay(T2_DELAYS, coherence(curve["coh"], T2_DELAYS), floor),
            fit_decay(ECHO_DELAYS, coherence(curve["echo"], ECHO_DELAYS), floor))


def run_device(device: int, curves_by_window: dict, treatment: str, density: float) -> np.ndarray:
    """Measurements [session, minute, (T1, T2*, T2E)] over back-to-back sessions of one device.

    Device ``device`` has the same TLS, the same drift and switching draws and the same shot noise under every
    treatment and neighbour (common random numbers), so differences between rows are not sampling luck.
    """
    tls = sample_tls(np.random.default_rng((SEED, device, 0)), density)
    motion = np.random.default_rng((SEED, device, 1))
    rng = np.random.default_rng((SEED, device, 2))
    drift = np.zeros(len(tls["detuning_mhz"]))
    per = SESSION_MIN // MEASURE_EVERY_MIN
    out = np.zeros((SESSIONS, per, 3))
    sigma_step = 2.0 * DIFFUSIVITY * math.sqrt(MEASURE_EVERY_MIN / 60.0)
    for s in range(SESSIONS):
        for m in range(per):
            detuning = tls["detuning_mhz"] + drift
            if treatment == "telegraph":
                detuning = detuning + 0.5 * tls["jump_mhz"] * tls["tf_state"]
            rate = tls_rate(tls, detuning)
            if m == 0:      # the user sizes this session's sweeps from a first look at the true values
                t1_window = window_for(1.0 / rate if rate > 0 else math.inf)
                t2_window = window_for(1.0 / (0.5 * rate + 1.0 / TPHI_US))
            out[s, m] = measure(rng, curves_by_window[t1_window], curves_by_window[t2_window], rate)
            step = motion.normal(0.0, sigma_step, drift.shape)
            flip = motion.random(drift.shape) < 1.0 - np.exp(-tls["switch_per_min"] * MEASURE_EVERY_MIN)
            if treatment == "diffusive":
                drift += step
            if treatment == "telegraph":
                tls["tf_state"][flip] *= -1.0
    return out


def session_stats(data: np.ndarray) -> dict:
    """data [device, session, minute, quantity]."""
    names = ("T1", "T2star", "T2echo")
    result = {}
    for q, name in enumerate(names):
        x = data[..., q].copy()
        unmeasurable = float(np.mean(~np.isfinite(x)))       # the fit found no decay inside the window
        x[~np.isfinite(x)] = np.nan
        within = np.nanstd(x, axis=2) / np.nanmean(x, axis=2)                  # per session
        means = np.nanmean(x, axis=2)
        between = np.nanstd(means, axis=1) / np.nanmean(means, axis=1)          # per device
        ratio = np.nanmax(x, axis=2) / np.nanmin(x, axis=2)
        run5 = np.nanmean(x[:, :, :5], axis=2)
        settle = np.abs(means - run5) / means                                   # 5-min mean vs 15-min mean
        result[name] = {
            "median_us": float(np.nanmedian(x)),
            "within_session_cv_median": float(np.nanmedian(within)),
            "within_session_cv_p90": float(np.nanpercentile(within, 90)),
            "between_session_cv_median": float(np.nanmedian(between)),
            "sessions_with_max_over_min_above_1.5": float(np.mean(ratio > 1.5)),
            "mean_5min_vs_15min_rel_median": float(np.nanmedian(settle)),
            "mean_5min_vs_15min_rel_p90": float(np.nanpercentile(settle, 90)),
            "unmeasurable_fraction": unmeasurable,
        }
    return result


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    density, tls_median = calibrate_density()
    print(f"TLS density {density:.2f} / GHz gives median T1 {1 / tls_median:.1f} us; T_phi = {TPHI_US:.1f} us")

    previous = OUT / "result.json"
    if "--reuse-a" in sys.argv and previous.exists():
        rows = json.loads(previous.read_text(encoding="utf-8"))["part_a"]
        print("Part A: reused from", previous)
    else:
        print("Part A: neighbour (M's T1 = the median TLS rate; the others relax at the device medians)")
        rows = part_a(tls_median)

    print("Part B: sessions")
    busy = min((r for r in rows if r["crosstalk"] == 0.0 and r["zz_setting_khz"] == ZZ_KHZ[0]),
               key=lambda r: r["T2star_us"])
    busy_key = (busy["position"], busy["zz_setting_khz"], busy["crosstalk"], busy["workload"])
    if "period_us" in dict(WORKLOADS)[busy_key[3]]:
        raise RuntimeError("Part B's neighbour is pulsed: its curves would need the kick-phase sampling too")
    neighbours = {"idle neighbour": ("adjacent", ZZ_KHZ[0], 0.0, "idle"),
                  f"strongest kingston-like neighbour ({busy_key[0]}, ZZ {busy_key[1]} kHz, {busy_key[3]})": busy_key}
    sessions = {}
    for label, key in neighbours.items():
        chain = Chain(*key[:3])
        chain.set_relaxation()
        by_window = window_curves(chain, dict(WORKLOADS)[key[3]])
        for treatment in ("frozen", "diffusive", "telegraph"):
            began = time.time()
            with ProcessPoolExecutor(max_workers=os.cpu_count()) as pool:     # devices are independent
                data = np.array(list(pool.map(run_device, range(DEVICES), [by_window] * DEVICES,
                                              [treatment] * DEVICES, [density] * DEVICES, chunksize=8)))
            stats = session_stats(data)
            sessions[f"{label} | {treatment}"] = stats
            print(f"  {label} | {treatment} ({time.time() - began:.0f} s)")
            for name, s in stats.items():
                print(f"     {name:7s} median {s['median_us']:6.1f} us  within-CV {s['within_session_cv_median']:.3f}"
                      f" (p90 {s['within_session_cv_p90']:.3f})  between-CV {s['between_session_cv_median']:.3f}"
                      f"  max/min>1.5 {s['sessions_with_max_over_min_above_1.5']:.2f}"
                      f"  5vs15 {s['mean_5min_vs_15min_rel_median']:.3f} (p90 {s['mean_5min_vs_15min_rel_p90']:.3f})"
                      f"  unmeasurable {s['unmeasurable_fraction']:.3f}")

    result = {"parameters": {"tls_per_ghz": density, "t1_median_us": 1 / tls_median, "tphi_us": TPHI_US, "devices": DEVICES, "shots": SHOTS,
                             "sessions": SESSIONS, "session_min": SESSION_MIN, "seed": SEED, "quick": QUICK},
              "part_a": rows, "part_b": sessions}
    path = OUT / ("result_quick.json" if QUICK else "result.json")
    path.write_text(json.dumps(result, indent=1, default=float), encoding="utf-8")
    print(f"written {path}")


if __name__ == "__main__":
    main()
