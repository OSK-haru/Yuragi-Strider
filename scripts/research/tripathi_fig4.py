"""Check models A and B against Tripathi et al.'s Yorktown XY4-vs-XX data (arXiv:2108.04530, SM Fig. label fig:4).

Their figure (SM, \\label{fig:4}, files 3a.pdf / 3b.pdf): main qubit Yorktown Q3 in |+-> / |+-i>, spectators all in the same
state |0>, |1> or |+>, free evolution vs pure-X ("XX") on all spectators, plus the difference XY4 - XX. Data 7/7/21,
averaged over 5 runs. Their text: "For both processors the fidelity differences between the XY4 and pure-X sequences are
negligible for sufficiently short times". Protocol from the main text: tau = 71.1 ns peak to peak, pulses back to back
(assumed the same for this figure: not restated there). Table (SM) for 07/07/2021: Q3 5.2920 GHz, T1 60.0, T2 28.2 us;
Q2 5.0334, 70.3, 36.9; Q4 5.0784, 56.7, 39.3. Yorktown couples Q3 to Q2 and Q4 only.

Digitised data (the PDFs hold one raster image; axis calibrated from tick marks, 404 px per unit, 34.4 px per us;
tab-colour pixels within |F| <= 0.10 of the zero line): max |XY4 - XX| over 0-20 us, Yorktown,
  main |+>: 0.033 (spect. |0>), 0.014 (|1>), 0.048 (|+>);  |->: 0.012, 0.021, 0.043;
  |i>: 0.038, 0.035, 0.062;  |-i>: 0.038, 0.014, 0.042.  (Pixel-width resolution ~0.0025.)
  The XX curves oscillate with period ~7.5 us (peaks near 7.4 and 14.9 us read by eye).

Model (as tripathi_ratio.py, both spectators independent): M's coherence factor is the product over spectators of
c_N(t) = Tr eta_N(t), eta_N(0) = rho_N(0), d eta/dt = -i (H0 eta - eta H1) + D_N[eta], H0 = drive, H1 = zeta n_N +
drive (1 + c), D_N = N's T1 and pure dephasing from the 7/7/21 table. F = 1/2 + 1/2 Re[exp(-t/T2,M) prod_N c_N]
(frame: M calibrated with spectators in |0>, as the paper says for Yorktown). Two ZZ settings:
  table  zeta/2pi = 4J = 210.5 kHz per spectator (J = 52.63 kHz, their 01/19/21 fit), as in tripathi_ratio.py
  period zeta/2pi = 133 kHz per spectator, chosen so that the XX oscillation (detuning sum zeta/2) has the observed 7.5 us
         period (equal split between Q2 and Q4 assumed)
Model A: c = 0.  Model B0: c = theta_0 / pi (derived static dressing only, no theta_dyn).  Model B: c = 2 theta_0 / pi (theta_dyn = theta_0, EMPIRICAL), theta_0 from the exchange J solved from
zeta (alpha = -330 MHz assumed).

Pre-registered expectations (written before the run, from tripathi_ratio.log): B gives pure-X omega0 = 0.10/us (Q2) and
0.044/us (Q4) at the table ZZ, so |c_XX| should fall to ~0.05 near 15 us while XY4 stays ~1 -> predicted |XY4 - XX| of
order 0.1-0.2 by 15 us, i.e. clearly above the data (<= 0.06). A: omega0 ~ 0.009/us -> |XY4 - XX| <= 0.01.

Result 2026-11-28 (outputs/research/zz_sweep/tripathi_fig4.log, tripathi_fig4_cscan.log; digitised image and points in
outputs/research/zz_sweep/tripathi_fig4_data/). Main qubit |+>, max|XY4 - XX| over 0-20 us, spectators |0> / |1> / |+>:
  data            0.033 / 0.014 / 0.048   (all four main states: 0.012-0.038 / 0.014-0.035 / 0.042-0.062)
  table ZZ  A     0.027 / 0.027 / 0.067   B0 0.091 / 0.088 / 0.229   B 0.282 / 0.278 / 0.431
  period ZZ A     0.011 / 0.011 / 0.026   B0 0.045 / 0.043 / 0.164   B 0.163 / 0.162 / 0.324
  Expectation for B held (0.16-0.43 vs <= 0.06): B is rejected; B0 (derived theta_0 only) also overshoots for |+>
  spectators (0.164 vs 0.042-0.062). Scan of c (period ZZ): data allow c between about -0.2 and +0.4 x theta_0/pi
  (|+>: -0.5 -> 0.121, +0.5 -> 0.070, +1 -> 0.164; |0>: +1 -> 0.045). Model A is consistent.
  Also: the table ZZ (4J = 210 kHz per spectator) gives an XX period ~4.7 us, the 7/7/21 data ~7.5 us -> the per-spectator
  4J assumption of tripathi_ratio.py does not fit this data set (that script used the 01/19/21 fit for Fig. 1).
  Open: why the conditional drive is >= 2.5x smaller than theta_0 here (drive crosstalk of the opposite sign as in
  q1_xt_phase.py, the alpha = -330 MHz assumption, the equal ZZ split, or theta_0 itself) - not decided by this data.

Run from the repo root:  python scripts/research/tripathi_fig4.py
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy.linalg import expm

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tripathi_ratio import SHAPE, T_PULSE, exchange_mhz, theta0  # noqa: E402

TWO_PI = 2 * math.pi
SUB = 200
I2 = np.eye(2, dtype=complex)
SX = np.array([[0, 1], [1, 0]], complex)
SY = np.array([[0, -1j], [1j, 0]])
SZ = np.diag([1.0, -1.0]).astype(complex)
NUM = np.diag([0.0, 1.0]).astype(complex)
SM = np.array([[0, 1], [0, 0]], complex)          # |0><1|: N's decay
MAIN = ("Q3", 5.2920, 60.0, 28.2)
SPECTATORS = [("Q2", 5.0334, 70.3, 36.9), ("Q4", 5.0784, 56.7, 39.3)]
PATTERNS = {"XX": (0.0, 0.0, 0.0, 0.0), "XY4": (0.0, math.pi / 2, 0.0, math.pi / 2)}   # 4 pulses = common block
STATES = {"|0>": np.array([1, 0], complex), "|1>": np.array([0, 1], complex),
          "|+>": np.array([1, 1], complex) / math.sqrt(2)}
T_END = 20.0
ZZ_SETTINGS = {"table": 0.2105, "period": 0.1333}   # MHz per spectator


def vec_gen(h0: np.ndarray, h1: np.ndarray, t1: float, t2: float) -> np.ndarray:
    """Generator for vec(eta) (column stacking): -i(H0 eta - eta H1) + D[eta]."""
    g = -1j * (np.kron(I2, h0) - np.kron(h1.T, I2))
    g1 = 1.0 / t1
    gphi = 1.0 / t2 - 0.5 / t1
    for l, rate in ((SM, g1), (SZ, gphi / 2.0)):
        ld = l.conj().T @ l
        g = g + rate * (np.kron(l.conj(), l) - 0.5 * np.kron(I2, ld) - 0.5 * np.kron(ld.T, I2))
    return g


def block_map(zeta: float, c: float, phases, t1: float, t2: float) -> np.ndarray:
    m = np.eye(4, dtype=complex)
    dt = T_PULSE / SUB
    for ph in phases:
        ax = math.cos(ph) * SX + math.sin(ph) * SY
        for k in range(SUB):
            om = math.pi / T_PULSE * float(SHAPE.density(np.array([(k + 0.5) / SUB]))[0])
            h0 = 0.5 * om * ax
            h1 = zeta * NUM + 0.5 * om * (1.0 + c) * ax
            m = expm(vec_gen(h0, h1, t1, t2) * dt) @ m
    return m


def main() -> None:
    _, f_m, _, t2_m = MAIN
    t_block = 4 * T_PULSE
    n_blocks = int(T_END / t_block)
    times = t_block * np.arange(n_blocks + 1)
    rows, curves = [], {}
    for zz_name, zz_mhz in ZZ_SETTINGS.items():
        zeta = TWO_PI * zz_mhz
        for model in ("A", "B0", "B"):
            for sname, psi in STATES.items():
                rho0 = np.outer(psi, psi.conj())
                fid = {}
                for pname, ph in PATTERNS.items():
                    prod = np.ones(len(times), complex)
                    for _, f_n, t1_n, t2_n in SPECTATORS:
                        delta = 1e3 * (f_m - f_n)
                        th0 = theta0(exchange_mhz(zz_mhz, delta), delta)
                        c = {"A": 0.0, "B0": th0 / math.pi, "B": 2.0 * th0 / math.pi}[model]
                        mp = block_map(zeta, c, ph, t1_n, t2_n)
                        v = rho0.reshape(-1, order="F")
                        cn = np.empty(len(times), complex)
                        for i in range(len(times)):
                            cn[i] = v[0] + v[3]                      # trace of eta (column stacking: [00,10,01,11])
                            v = mp @ v
                        prod *= cn
                    fid[pname] = 0.5 + 0.5 * np.real(np.exp(-times / t2_m) * prod)
                    fid[pname + "_abs_c"] = np.abs(prod)
                diff = fid["XY4"] - fid["XX"]
                k = int(np.argmax(np.abs(diff)))
                # XX oscillation peaks (for the period)
                xx = fid["XX"]
                peaks = [round(float(times[i]), 2) for i in range(1, len(xx) - 1)
                         if xx[i] > xx[i - 1] and xx[i] >= xx[i + 1] and times[i] > 1.0]
                row = {"zz": zz_name, "model": model, "spectators": sname, "max_abs_diff": float(abs(diff[k])),
                       "t_at_max": float(times[k]), "abs_c_XX_15us": float(fid["XX_abs_c"][np.searchsorted(times, 15.0)]),
                       "abs_c_XY4_15us": float(fid["XY4_abs_c"][np.searchsorted(times, 15.0)]), "XX_peaks": peaks[:3]}
                rows.append(row)
                curves[f"{zz_name}/{model}/{sname}"] = {"t": times.tolist(), "XX": fid["XX"].tolist(),
                                                        "XY4": fid["XY4"].tolist()}
                print(f"ZZ {zz_name:6s} ({zz_mhz * 1e3:.0f} kHz each)  model {model}  spectators {sname}:"
                      f" max|XY4-XX| = {row['max_abs_diff']:.3f} at {row['t_at_max']:.1f} us;"
                      f" |c| at 15 us XX {row['abs_c_XX_15us']:.3f}, XY4 {row['abs_c_XY4_15us']:.3f};"
                      f" XX peaks at {peaks[:3]} us")
    out = Path(__file__).resolve().parents[2] / "outputs" / "research" / "zz_sweep"
    (out / "tripathi_fig4.json").write_text(json.dumps({"rows": rows, "curves": curves}), encoding="utf-8")


if __name__ == "__main__":
    main()
