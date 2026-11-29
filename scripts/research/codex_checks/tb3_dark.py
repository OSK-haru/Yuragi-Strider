"""Dark-channel coefficients and the fixed-basis C1 Ramsey experiment."""
import numpy as np
from scipy.linalg import expm
from scipy.special import kl_div

for t in (.25,1.,2.,4.):
    integ = t+np.expm1(-t)
    for gamma in (.1,.01,.001):
        w = .02
        c = expm(t*np.array([[0,1],[-w*w,-1]]))[0,0]
        p = -np.expm1(-gamma*t)/2
        alt = p+np.exp(-gamma*t)*(1-c)/2
        print(t,gamma,"D/w^4, limit", (kl_div(alt,p)+kl_div(1-alt,1-p))/w**4,
              integ**2/(2*np.expm1(2*gamma*t)))
    print("gamma=0, dark probability coefficient",integ/2)
    r = np.exp(-t/2)
    print("amplitude damping, Bell dark coefficient, static hidden sign",
          r*r*t*t/(2*(1+r*r)))
