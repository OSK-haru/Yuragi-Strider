"""Independent reference calculation. Time in microseconds, logarithms in nats."""
import numpy as np
from scipy.integrate import quad
from scipy.linalg import expm
from scipy.optimize import brentq
from scipy.special import kl_div


duration = 50.
correlation_time = 100.
kappa = 2/300
visibility = np.exp(-kappa*duration/2)
decision_kl = .98*np.log(99.)
j1 = quad(lambda s: .5*(duration-s)*np.exp(-s/correlation_time),0,duration)[0]
j = quad(lambda s: (duration-s)*np.exp(-2*s/correlation_time)/8,0,duration)[0]


def results(c, stochastic):
    if stochastic:
        flip = .5/correlation_time
        generator = np.array([[-flip+.5j*c, flip],[flip,-flip-.5j*c]])
        coherence = (expm(duration*generator) @ [.5,.5]).sum().real
        r = (1-coherence)/3
        p, q = (1+visibility*coherence)/2, (1+visibility)/2
        ramsey = kl_div(p,q)+kl_div(1-p,1-q)
        envelope = c**4*j/(4*kappa**2)
    else:
        phase = c*duration/2
        r = 2*np.sin(phase/2)**2/3
        ramsey = 3*r*visibility*np.arctanh(visibility)
        envelope = c*c*duration/(8*kappa)
    return r, decision_kl/envelope, decision_kl/ramsey


if __name__ == "__main__":
    print("J1,J,kl", j1,j,decision_kl)
    for stochastic in (False,True):
        grid = 2*np.pi*.001*np.geomspace(.1,20,12)
        rows = np.array([results(c,stochastic) for c in grid])
        slopes = np.polyfit(np.log(rows[:6,0]),np.log(rows[:6,1:]),1)[0]
        target = .001
        root = brentq(lambda c: results(c,stochastic)[0]-target,0.0001,.01)
        interp = [np.exp(np.interp(np.log(target),np.log(rows[:,0]),np.log(col)))
                  for col in rows[:,1:].T]
        print("stochastic",stochastic,"slopes",slopes,"direct",results(root,stochastic),
              "grid interpolation",interp)
        assert abs(slopes[0]+(2 if stochastic else 1)) < .002
