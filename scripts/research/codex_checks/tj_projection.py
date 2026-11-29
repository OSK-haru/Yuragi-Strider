"""Fixed-design Fisher projection, finite-signal KL and stored MC calibration."""
import json
from pathlib import Path

import numpy as np
from scipy.linalg import expm
from scipy.optimize import brentq
from scipy.stats import binomtest, chi2, ncx2


def residual_fraction(target, tangent):
    residual = target - tangent * (target @ tangent) / (tangent @ tangent)
    return residual @ residual / (target @ target)


nodes, weights = np.polynomial.legendre.leggauss(12)
def bernoulli_kl(p, q):
    # Integral Taylor remainder of x log x + (1-x) log(1-x).
    gap = p-q
    s = (nodes[:,None]+1)/2
    x = q+s*gap
    return np.mean(gap**2*np.sum(weights[:,None]*(1-s)/(2*x*(1-x)),axis=0))


def minimal(tau, amplitude, time, decay):
    vis = np.exp(-decay*time)
    q0 = (1+vis)/2
    fisher = vis/np.sqrt(1-vis**2)
    var_shape = tau*(time+tau*np.expm1(-time/tau))
    local = residual_fraction(fisher*var_shape,fisher*time)
    generator = np.array([[0.,1.],[-amplitude**2,-1/tau]])
    p = (1+vis*np.array([expm(t*generator)[0,0] for t in time]))/2
    def score(rate):
        v = np.exp(-rate*time)
        return np.sum(time*v*((1+v)/2-p)/(1-v*v))
    rate = brentq(score,decay*.99,decay+1)
    fitted = (1+np.exp(-rate*time))/2
    return local, bernoulli_kl(p,fitted)/bernoulli_kl(p,q0)


if __name__=="__main__":
    time = np.arange(1,33)/32
    taus = np.geomspace(.003,30,21)
    ratios = []
    for strength in (.2,.5):
        rows = np.array([minimal(tau,strength,time,1/3) for tau in taus])
        fast = taus<.03
        slopes = np.polyfit(np.log(taus[fast]),np.log(rows[fast]),1)[0]
        print(strength,"first,last [projection, KL]",rows[0],rows[-1],"slopes",slopes)
        ratios.append(rows[:,1])
    print("largest fractional difference",max(abs(ratios[1]/ratios[0]-1)))
    path = Path(__file__).resolve().parents[3]/"outputs/research/test_validity/result.json"
    for key,row in json.loads(path.read_text(encoding="utf-8")).items():
        df = row["df"]
        critical = chi2.ppf(.95,df)
        power = ncx2.sf(critical,df,row["lambda"])
        observations = np.asarray(row["F"]["deviance"])
        k = int(np.sum(observations>critical))
        test = binomtest(k,len(observations),power)
        print(key,df,row["lambda"],power,k,len(observations),
              test.proportion_ci(),test.pvalue,"null rate",row["null"]["rejection_rate"])
