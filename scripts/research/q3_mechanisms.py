"""Question 3: which qubit-resonator mechanisms act directly on T1 and on the echo T2 (T2E)?

Four mechanisms, each classified by the criteria fixed on 2026-11-26 (no threshold is chosen):
  1. operator: takes energy (sigma_-) -> 1/T1 (and 1/(2 T1) of 1/T2); only moves the frequency (sigma_z) -> 1/Tphi.
  2. echo: noise whose correlation time is shorter than the echo delay is not removed by the echo -> acts on T2E.
  3. size: the rate divided by the same qubit's measured 1/T1 or 1/T2 (IBM's T2 is a Hahn echo), under stated
     premises. The ordering is the result.

Mechanisms
  P  Purcell decay through the qubit's own resonator: Gamma_P = kappa (g/Delta)^2, g from the measured chi with the
     transmon dispersive shift chi = (g^2/Delta) alpha/(Delta+alpha), which is Koch et al., PRA 76, 042319
     (2007), Eqs. (27)-(28) chi = chi_01 - chi_12/2 with g_12 = sqrt(2) g_01 (their Eq. (22)). Purcell rate as
     written in Houck et al. 2008: gamma = (g/Delta)^2 kappa.
     This single-mode, unfiltered rate exceeds the measured 1/T1 (3.5x brisbane, 5.5x kyoto), so it does not
     describe these devices. Two sourced reasons it overestimates: (i) Eagle's readout has a Purcell filter
     (IBM Quantum blog "Eagle's quantum performance progress", O. Dial, 2022-03-23: "a mismatch between the
     frequency of the Purcell filter ... and the readout resonator frequency"); (ii) for a qubit below the
     resonator the circuit model gives much longer T1 than the single-mode formula, "two orders of magnitude"
     between the two sides (Houck et al., PRL 101, 080502 (2008), arXiv:0803.4490). The filter's parameters are
     not public, so the result kept is only the bound the measurement gives: Purcell's share of 1/T1 is <= 1,
     and the reported ratio is the least suppression the filter/circuit must provide.
  T  thermal photons in the qubit's own resonator: core.physical_environment.thermal_photon_dephasing_rate, which is
     Rigetti et al., PRB 86, 100506(R) (2012), Eq. (3) for one photon source (derived there following Clerk and
     Utami), with H = -chi a^dag a sigma_z (cavity split 2 chi), so chi_mhz is the paper's "chi to readout".
     The thermal occupation n_th is a premise (it is not measured in the device paper).
  L  the neighbour's readout tone leaking into my resonator: my qubit is weakly measured. Size from Heinsoo et al.,
     PRApplied 10, 034040 (2018), Sec. V: per 80 ns readout the coherence factor exp(-Gamma tau_p) has
     Gamma tau_p ~ 0.25 for the worst pair (P_phi ~ 11 %) and < 0.002 for the others (P_phi < 0.1 %).
     Averaged over the neighbour's readout interval T_rep it is a rate x / T_rep.
  N  the neighbour's state being fixed by its measurement (and later changed by its reset / gates): through ZZ my
     frequency is +-zeta/2 depending on the neighbour, so a neighbour that switches state is telegraph noise on my
     frequency. Measuring the neighbour alone does not change my reduced state (no signalling); what matters is how
     often the neighbour's state changes. Ramsey and Hahn-echo coherence are computed exactly for symmetric
     telegraph noise (two-state propagator, no Gaussian approximation). Checked 2026-11-26: the echo equals
     Galperin et al., PRL 96, 097009 (2006), Eq. (6) with their v = 2 x (our +-v), their tau = half our t, flip
     rate gamma each way (60 points, max difference 4e-13); Ramsey equals
     e^{-gamma t}[cosh(mu t) + (gamma/mu) sinh(mu t)], mu = sqrt(gamma^2 - v^2), and a Monte Carlo of the switching.

Device examples: arXiv:2412.04053 Table 3 (ibm_brisbane Q2, ibm_kyoto Q2). Sec. III writes "kappa = 21.4 MHz" and
"2chi/2pi = 0.31 MHz" with "kappa/chi ~ 22"; only kappa as an angular rate (kappa/2pi = 3.41 MHz) makes that ratio
hold, so it is read that way. The anharmonicity is not reported: alpha/2pi = -0.31 GHz is a premise (swept).

Run from the repo root:  python scripts/research/q3_mechanisms.py
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys

import numpy as np
from scipy.linalg import expm

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from core.physical_environment import thermal_photon_dephasing_rate  # noqa: E402

OUT = ROOT / "outputs" / "research" / "q3_mechanisms"

DEVICES = {
    # arXiv:2412.04053 Table 3; kappa is an angular rate in 1/us (21.4 MHz = 21.4 rad/us), chi is chi/2pi in MHz.
    # T1/T2 are taken from the same table as kappa and chi, so every number of a device comes from one measurement
    # campaign (decided 2026-11-26). Qiskit's later snapshots differ (kyoto Q2 T2 49 us on 2024-02-28).
    "brisbane_Q2": dict(f_q_ghz=4.610, f_r_ghz=7.229, chi_mhz=0.155, kappa_rad_per_us=21.4, t1_us=291.0, t2_us=222.0),
    "kyoto_Q2": dict(f_q_ghz=4.733, f_r_ghz=7.225, chi_mhz=0.425, kappa_rad_per_us=10.4, t1_us=344.0, t2_us=281.0),
}
# alpha/2pi: Qiskit's snapshots (qiskit_ibm_runtime fake_provider) give Q2 -0.309 GHz (brisbane, 2025-02-26) and
# -0.311 GHz (kyoto, 2024-02-28); brisbane's device range is -0.359 .. -0.290. -0.31 is the central value.
ALPHAS_GHZ = (-0.28, -0.31, -0.34)
N_TH = (1e-4, 1e-3, 1e-2)                    # premise: residual thermal photons in the readout resonator
LEAK_LOSS = {"heinsoo_other_pairs_max": 0.002, "heinsoo_worst_pair": 0.25}   # Gamma tau_p per neighbour readout
T_REP_US = (10.0, 250.0)                     # premise: interval between the neighbour's readouts
ZZ_KHZ = (0.9, 54.0)                         # ibm_kingston median; Eagle-like fixed coupling (as in earlier runs)
T_SWITCH_US = (1.0, 10.0, 100.0, 1000.0)     # premise: mean dwell time of the neighbour in 0 or 1
TWO_PI = 2.0 * math.pi
H_BAR_OVER_K_MK_GHZ = 47.9924                # h * 1 GHz / k_B in mK


def purcell(dev: dict, alpha_ghz: float) -> dict:
    delta = TWO_PI * (dev["f_q_ghz"] - dev["f_r_ghz"]) * 1e3      # rad/us
    alpha = TWO_PI * alpha_ghz * 1e3
    chi = TWO_PI * dev["chi_mhz"]
    # g^2 from chi = (g^2/Delta) alpha/(Delta+alpha); the paper gives |chi| (its sign is negative for f_q < f_r)
    g2 = abs(chi * delta * (delta + alpha) / alpha)
    rate = dev["kappa_rad_per_us"] * g2 / delta ** 2
    return {"alpha_ghz": alpha_ghz, "g_over_2pi_mhz": math.sqrt(g2) / TWO_PI, "g_over_delta": math.sqrt(g2) / abs(delta),
            "rate_per_us": rate, "t1_limit_us": 1.0 / rate,
            "ratio_to_measured_1_over_T1": rate * dev["t1_us"],
            "ratio_to_measured_1_over_T2": 0.5 * rate * dev["t2_us"]}


def thermal(dev: dict) -> dict:
    kappa_mhz = dev["kappa_rad_per_us"] / TWO_PI
    rows = []
    for n in N_TH:
        rate = thermal_photon_dephasing_rate(n, kappa_mhz, dev["chi_mhz"])
        t_eff = H_BAR_OVER_K_MK_GHZ * dev["f_r_ghz"] / math.log1p(1.0 / n)
        rows.append({"n_th": n, "effective_temperature_mk": t_eff, "rate_per_us": rate,
                     "ratio_to_measured_1_over_T2": rate * dev["t2_us"]})
    # occupation at which this mechanism alone would use up the whole measured pure-dephasing rate
    gamma_phi_measured = 1.0 / dev["t2_us"] - 0.5 / dev["t1_us"]
    lo, hi = 1e-8, 10.0
    for _ in range(200):
        mid = math.sqrt(lo * hi)
        if thermal_photon_dephasing_rate(mid, kappa_mhz, dev["chi_mhz"]) < gamma_phi_measured:
            lo = mid
        else:
            hi = mid
    return {"rows": rows, "correlation_time_us": 1.0 / dev["kappa_rad_per_us"],
            "measured_gamma_phi_per_us": gamma_phi_measured, "n_th_upper_bound_from_T2": lo}


def leak(dev: dict) -> dict:
    rows = []
    for name, loss in LEAK_LOSS.items():
        for t_rep in T_REP_US:
            rate = loss / t_rep
            rows.append({"case": name, "loss_per_readout": loss, "t_rep_us": t_rep, "rate_per_us": rate,
                         "ratio_to_measured_1_over_T2": rate * dev["t2_us"]})
    return {"rows": rows, "correlation_time_us": 1.0 / dev["kappa_rad_per_us"]}


def telegraph_coherence(v: float, gamma: float, t: float, echo: bool) -> float:
    """|<exp(i phi(t))>| for a frequency +-v switching at rate gamma each way, started in its steady state."""
    gen = lambda s: np.array([[1j * s * v - gamma, gamma], [gamma, -1j * s * v - gamma]])
    c = np.array([0.5, 0.5], dtype=complex)
    if echo:
        c = expm(gen(-1) * (t / 2)) @ (expm(gen(+1) * (t / 2)) @ c)
    else:
        c = expm(gen(+1) * t) @ c
    return abs(c.sum())


def one_over_e_time(v: float, gamma: float, echo: bool, t_max: float = 1e5) -> float:
    """First time the coherence falls to 1/e (math.inf if not before t_max us)."""
    target = math.exp(-1.0)
    grid = np.geomspace(1e-3, t_max, 400)
    prev = 0.0
    for t in grid:
        if telegraph_coherence(v, gamma, t, echo) <= target:
            lo, hi = prev, t
            for _ in range(60):
                mid = 0.5 * (lo + hi)
                if telegraph_coherence(v, gamma, mid, echo) <= target:
                    hi = mid
                else:
                    lo = mid
            return hi
        prev = t
    return math.inf


def neighbour_state(dev: dict) -> list:
    rows = []
    for zz in ZZ_KHZ:
        v = math.pi * zz * 1e-3                  # +-zeta/2 in rad/us
        for t_sw in T_SWITCH_US:
            gamma = 1.0 / t_sw
            t_r = one_over_e_time(v, gamma, echo=False)
            t_e = one_over_e_time(v, gamma, echo=True)
            rows.append({"zz_khz": zz, "t_switch_us": t_sw,
                         "ramsey_1_over_e_us": t_r, "echo_1_over_e_us": t_e,
                         "echo_rate_ratio_to_measured_1_over_T2": (dev["t2_us"] / t_e) if math.isfinite(t_e) else 0.0})
    return rows


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    result = {}
    for name, dev in DEVICES.items():
        result[name] = {
            "device": dev,
            "purcell": [purcell(dev, a) for a in ALPHAS_GHZ],
            "thermal": thermal(dev),
            "readout_leak": leak(dev),
            "neighbour_state": neighbour_state(dev),
        }
    (OUT / "result.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")

    for name, r in result.items():
        d = r["device"]
        print(f"\n=== {name}  T1 {d['t1_us']} us  T2(echo) {d['t2_us']} us  1/kappa {1 / d['kappa_rad_per_us'] * 1e3:.0f} ns")
        print("P Purcell, single-mode no filter (overestimate; /(1/T1) = least suppression needed)"
              "   alpha/2pi[GHz]  g/2pi[MHz]  T1 limit[us]  /(1/T1)  /(1/T2)")
        for p in r["purcell"]:
            print(f"  {p['alpha_ghz']:+.2f}  {p['g_over_2pi_mhz']:6.1f}  {p['t1_limit_us']:7.1f}"
                  f"  {p['ratio_to_measured_1_over_T1']:6.2f}  {p['ratio_to_measured_1_over_T2']:6.2f}")
        th = r["thermal"]
        print(f"T thermal photons   n_th  T_eff[mK]  rate[1/us]  /(1/T2)   (n_th that uses all of Gamma_phi: "
              f"{th['n_th_upper_bound_from_T2']:.2e})")
        for row in th["rows"]:
            print(f"  {row['n_th']:.0e}  {row['effective_temperature_mk']:5.1f}  {row['rate_per_us']:.2e}"
                  f"  {row['ratio_to_measured_1_over_T2']:.3f}")
        print("L leaked readout tone   loss/readout  T_rep[us]  /(1/T2)")
        for row in r["readout_leak"]["rows"]:
            print(f"  {row['loss_per_readout']:.3f}  {row['t_rep_us']:6.0f}  {row['ratio_to_measured_1_over_T2']:.3f}")
        print("N neighbour state switching   ZZ[kHz]  dwell[us]  Ramsey 1/e[us]  echo 1/e[us]  echo/(1/T2)")
        for row in r["neighbour_state"]:
            print(f"  {row['zz_khz']:5.1f}  {row['t_switch_us']:6.0f}  {row['ramsey_1_over_e_us']:10.1f}"
                  f"  {row['echo_1_over_e_us']:10.1f}  {row['echo_rate_ratio_to_measured_1_over_T2']:.4f}")


if __name__ == "__main__":
    main()
