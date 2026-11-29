"""Four centered slots. Angles are in radians and time in pulse widths."""
import numpy as np
from c3_sign_rule import PAULI, SHAPE, rotation, vector


def slot(eps, phase, count):
    axis = np.array([np.cos(phase), np.sin(phase), 0.])
    if not eps:
        return -1j * np.einsum("k,kij->ij", axis, PAULI)
    density = SHAPE.density((np.arange(count)+.5)/count)
    angles = np.pi*density/density.sum()
    steps = angles[:, None]*axis
    steps[:, 2] = -eps/count
    wait = rotation([0., 0., -7*eps])
    unit = wait
    for step in rotation(steps):
        unit = step @ unit
    return wait @ unit


def evaluate(eps, count):
    slots = {(i, b): slot(eps*b, i*np.pi/2, count) for i in range(3) for b in (0, 1)}
    rows = {}
    for name, phases in (("XX", (0,0,0,0)), ("XXbar", (0,2,0,2)), ("XY4", (0,1,0,1))):
        for schedule, labels in (("static", (0,0,0,0)), ("alt", (0,1,0,1)),
                                 ("one", (0,0,1,1))):
            if schedule == "one" and name != "XY4":
                continue
            branches = []
            for b in (0, 1):
                unit = np.eye(2)
                for i, bit in zip(phases, labels):
                    unit = slots[i, bit ^ b] @ unit
                branches.append(unit)
            u, v = branches
            delta = vector(v @ u.conj().T)
            angle = np.linalg.norm(delta)
            rows[name, schedule] = (angle, delta/max(angle, 1e-30),
                                    np.linalg.norm(v@u-u@v))
    return rows


if __name__ == "__main__":
    eps = np.geomspace(.0002, .001, 7)
    series = [evaluate(e, 800) for e in eps]
    example = evaluate(.02, 1600)
    low, high = [evaluate(2*np.pi*f*.04, 1600) for f in (.0054,.0108)]
    for key in (("XY4","static"), ("XY4","one")):
        print(key, "5.4/10.8 kHz", low[key][0], high[key][0],
              "slope", np.log2(high[key][0]/low[key][0]))
    for key, (angle, axis, comm) in example.items():
        slope = (None if key == ("XY4","alt") else
                 np.polyfit(np.log(eps), np.log([r[key][0] for r in series]), 1)[0])
        print(key, "slope", slope, "angle, axis, commutator at .02", angle, axis, comm)
