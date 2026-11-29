"""Exponentiate the conditional Bloch generator and compare binary distances."""
import numpy as np
from scipy.linalg import expm, expm_frechet
from scipy.optimize import minimize_scalar
from scipy.special import kl_div


for longitudinal in (1., .5):
    t = 1. if longitudinal == 1 else np.log(1 / longitudinal) / (1-longitudinal)
    g = t * np.exp(-t) if longitudinal == 1 else (
        np.exp(-longitudinal*t) - np.exp(-t)) / (1-longitudinal)
    print("gamma1, t, limit", longitudinal, t, g*g/4)
    for r in (.4, .2, .1, .05):
        generator = np.array([[-longitudinal, -r/2], [r/2, -1.]])
        z, y = expm(t*generator)[:, 0]
        peak = minimize_scalar(lambda time: -expm(time*generator)[1, 0],
                               bounds=(0, 3*t), method="bounded")
        assert peak.success
        peak_y = -peak.fun
        print("peak time, standardized distance", peak.x,
              peak_y**2 / ((1-peak_y**2)*r**2))
        p = (1+y)/2
        derivative = expm_frechet(t*generator, t*np.array([[0., -1], [1., 0]]),
                                  compute_expm=False)[:, 0]
        bloch = np.array([z, y])
        qfi = derivative @ derivative + (bloch @ derivative)**2 / (1-bloch @ bloch)
        print(r, "true variance, Pearson, KL, Y FI, branch QFI",
              y*y/((1-y*y)*r**2), y*y/r**2,
              2*(kl_div(p, .5)+kl_div(1-p, .5))/r**2,
              derivative[1]**2/(1-y*y), qfi)

# Joint SLD check for the common, symmetric Lindblad extension at t=Gamma=1.
eye = np.eye(2)
x = np.array([[0., 1.], [1., 0.]])
y_pauli = np.array([[0., -1j], [1j, 0.]])
z_pauli = np.diag([1., -1.])
joint_eye = np.eye(4)
h = -np.kron(z_pauli, x) / 2
drive = -1j * (np.kron(joint_eye, h) - np.kron(h.T, joint_eye))
noise = np.zeros_like(drive)
for pauli in (x, y_pauli, z_pauli):
    jump = np.kron(eye, pauli)
    noise += (np.kron(jump.conj(), jump) - np.eye(16)) / 4
for name, m, limit in (("branch", [1., 0.], np.exp(-2)),
                       ("plus", np.ones(2)/np.sqrt(2), 2/np.e)):
    ket = np.kron(m, [1., 0.])
    initial = np.outer(ket, ket).ravel(order="F")
    for omega in (.05, .005, .0005):
        channel, slope = expm_frechet(noise + omega*drive, drive)
        eig, vec = np.linalg.eigh((channel @ initial).reshape((4, 4), order="F"))
        tangent = vec.conj().T @ (slope @ initial).reshape((4, 4), order="F") @ vec
        denom = eig[:, None] + eig[None, :]
        supported = denom > 1e-14
        info = np.sum(2*abs(tangent[supported])**2/denom[supported])
        print(name, omega, "joint QFI", info)
    assert abs(info-limit) < 1e-6
