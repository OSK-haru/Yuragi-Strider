"""Does the simple model S survive a neighbour that runs dynamical decoupling?  Step 2 at realistic DD spacings.

The neighbour N is idle and protected by IBM Qiskit Runtime's default DD sequence "XX" (tau/2 - X - tau - X -
tau/2): over a long idle window that is an X every tau, i.e. the periodic workloads of rate_convergence.py with
period tau. The question is how large the gap between S and F, and the bias of S's fitted parameters, is at the
spacings DD actually uses.

Pre-registered (2026-11-20; the user chose DD as the workload):
  tau 0.2, 0.4, 1.0 us     the shortest spacing is the pulse width (35-71 ns on IBM devices, Ezzell et al.,
                           Phys. Rev. Applied 20, 064027 (2023)); the best spacing is "substantially larger than
                           the minimum"; 1.0 us repeats step 2 under this run's kick phases. Each tau is a whole
                           number of 40 ns grid steps.
  kick phases              16 golden-ratio shifts of M over 1 / 0.2 us = 5 MHz: a whole number of turns for every
                           tau (rc.detuning_shifts with this workload table).
  crosstalk 0, 0.5 %, 1.4 %, 4.5 %    Kosen et al., arXiv:2403.00285: average -37 dB (1.4 %), worst -27 dB (4.5 %).
  the rest as step 2       both ZZ values, alpha 0.05, 100 000 shots per curve, the same tests and fits.
Reported, per condition (median and range over the kick phases): the fitted-S power, and S's fitted ZZ over the
device ZZ and fitted decay rate of M over the device rate (the bias a user would not see).

Run from the repo root:  python scripts/research/dd_spacing.py [--quick]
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

import rate_convergence as rc  # noqa: E402
import shots_to_distinguish as std  # noqa: E402

TAUS_US = (0.2, 0.4, 1.0)
XTS = (0.0, 0.005, 0.014, 0.045)
WORKLOADS = [(f"DD XX tau {tau} us", {"period_us": tau}) for tau in TAUS_US]
CURVES = ("ramsey", "ramsey_xy", "echo", "echo_xy")
OUT = rc.OUT.parent / "dd_spacing"


def main() -> None:
    quick = "--quick" in sys.argv
    OUT.mkdir(parents=True, exist_ok=True)
    _, tls_rate = rc.calibrate_density()
    device_decay = 1.0 / rc.TPHI_US + 0.5 * tls_rate
    table = dict(WORKLOADS)
    names = tuple(table)
    shifts = rc.detuning_shifts(workloads=WORKLOADS)[: 1 if quick else None]
    zzs = rc.ZZ_KHZ[:1] if quick else rc.ZZ_KHZ
    xts = (0.0, 0.014) if quick else XTS
    began = time.time()
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as pool:
        jobs = {(zz, xt, k): pool.submit(std.job, zz, xt, shift, names, tls_rate, table)
                for zz in zzs for xt in xts for k, shift in enumerate(shifts)}
        results = {key: j.result() for key, j in jobs.items()}
    rows = []
    print(f"alpha {std.ALPHA}, {std.SHOTS_PER_CURVE} shots per curve; fitted-S power, fitted ZZ / device ZZ, "
          f"fitted M decay / device; median [min-max] over {len(shifts)} kick phases")
    for zz in zzs:
        for xt in xts:
            for name in names:
                per = [results[(zz, xt, k)][name] for k in range(len(shifts))]
                zeta = rc.TWO_PI * per[0]["zz_mn_khz"] / 1e3
                row = {"zz_khz": round(per[0]["zz_mn_khz"], 4), "crosstalk": xt, "workload": name,
                       "tau_us": table[name]["period_us"], "kick_phases": len(per)}
                text = []
                for curve in CURVES:
                    power = [p[curve]["power_fitted"] for p in per]
                    zratio = [p[curve]["fitted"]["zeta_rad_us"] / zeta for p in per]
                    dratio = [p[curve]["fitted"]["m_decay_rate"] / device_decay for p in per]
                    for key, vals in (("power_fitted", power), ("zeta_ratio", zratio), ("decay_ratio", dratio)):
                        row[f"{curve}_{key}_median"] = float(np.median(vals))
                        row[f"{curve}_{key}_range"] = [float(min(vals)), float(max(vals))]
                    row[f"{curve}_per_phase"] = [p[curve] for p in per]
                    text.append(f"{curve} P {np.median(power):.2f} [{min(power):.2f}-{max(power):.2f}] "
                                f"ZZ x{np.median(zratio):.3f} [{min(zratio):.3f}-{max(zratio):.3f}] "
                                f"decay x{np.median(dratio):.3f}")
                rows.append(row)
                print(f"  ZZ={row['zz_khz']:7.3f} xt={xt:.4f} {name:18s} " + " | ".join(text), flush=True)
    print(f"{time.time() - began:.0f} s on {os.cpu_count()} processes")
    (OUT / ("quick.json" if quick else "result.json")).write_text(
        json.dumps(rows, indent=1, default=float), encoding="utf-8")
    print("written", OUT / ("quick.json" if quick else "result.json"))


if __name__ == "__main__":
    main()
