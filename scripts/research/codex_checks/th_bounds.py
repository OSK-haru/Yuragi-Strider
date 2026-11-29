"""Dimensionless checks of local KL coefficients and two quantum counterexamples."""
import numpy as np
from scipy.linalg import expm
from scipy.special import kl_div, roots_hermitenorm


def classical_kl(c):
    # Standard normal observation plus c times a centered, asymmetric latent variable.
    x, weight = roots_hermitenorm(96)
    values = np.array([-1., 2.])
    likelihood = np.exp(c*x[:, None]*values - .5*(c*values)**2) @ [2/3,1/3]
    return weight @ kl_div(likelihood,1.) / np.sqrt(2*np.pi)


eye = np.eye(2)
x = np.array([[0.,1.],[1.,0.]])
y = np.array([[0.,-1j],[1j,0.]])
z = np.diag([1.,-1.])
for c in (.2,.1,.05,.025):
    print("classical KL/c^4", c, classical_kl(c)/c**4)
    traces = [np.trace(expm(-1j*c*z)@expm(-1j*c*s*y)@expm(-1j*c*x)).real/2
              for s in (1,-1)]
    assert np.isclose(abs(traces[0]-traces[1]),2*np.sin(c)**3)
    print("transposed histories, coherence difference", abs(traces[0]-traces[1]))

# Fixed B=projector. Source-only first interval creates a mean of order c;
# its second observable is conserved throughout the readout interval.
for kappa in (1,4,16,64):
    m = kappa
    c = .01
    h = 1/m
    bias = np.exp(-kappa*h/2)*np.sin(c*h)*np.sin(2*c)
    lower = m*bias**2/2
    print("kappa, KL lower bound times kappa^2/c^4",kappa,lower*kappa**2/c**4)
