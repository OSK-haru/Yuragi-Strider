"""Independent fixed-design verification. All time units have Gamma = 1."""
import numpy as np
from scipy.linalg import expm
from scipy.optimize import least_squares
from scipy.special import kl_div
from scipy.stats import norm


t = np.linspace(0.05, 4, 40)
amplitude = 0.95
decay = 0.7
contrast = amplitude * np.exp(-decay * t)
p0 = (1 + contrast) / 2
weight = contrast / np.sqrt(p0 * (1 - p0))
basis = weight[:, None] * np.column_stack((np.ones_like(t), t))
target = weight * np.exp(-t)
residual = target - basis @ np.linalg.lstsq(basis, target, rcond=None)[0]
print("Q/64", np.mean(residual**2) / 64)
print("one-sided lambda", (norm.ppf(.95) + norm.ppf(.8))**2)
for r in (.4, .2, .1, .05):
    generator = np.array([[0, 1], [-r**2 / 4, -1]])
    c = np.array([expm(generator * ti)[0, 0] for ti in t])
    p = (1 + contrast * c) / 2

    def errors(params, metric):
        a, gamma = params
        q = (1 + a * np.exp(-gamma * t)) / 2
        if metric == "KL":
            return np.sign(p-q) * np.sqrt(2 * (kl_div(p, q) + kl_div(1-p, 1-q)))
        variance_at = {"true": p, "null": q, "origin": p0}[metric]
        return (p-q) / np.sqrt(variance_at * (1-variance_at))

    values = []
    for metric in ("KL", "true", "null", "origin"):
        fit = least_squares(errors, [amplitude, decay], args=(metric,),
                            bounds=([0, 0], [1, np.inf]), gtol=1e-14)
        assert fit.success
        values.append(np.mean(fit.fun**2) / r**4)
    print(r, "KL, true, null, origin", *values)
