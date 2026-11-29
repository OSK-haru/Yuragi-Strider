"""One accessible ancilla, common hidden noise, and arbitrary local controls."""
import numpy as np
from scipy.integrate import solve_ivp


rng = np.random.default_rng(1)
eye = np.eye(2)
x = np.array([[0., 1.], [1., 0.]])
y = np.array([[0., -1j], [1j, 0.]])
z = np.diag([1., -1.])
random_matrix = rng.normal(size=(4, 4)) + 1j*rng.normal(size=(4, 4))
local = .15*(random_matrix + random_matrix.conj().T)
ket = rng.normal(size=4) + 1j*rng.normal(size=4)
ket /= np.linalg.norm(ket)
pure = np.outer(ket, ket.conj())
initial = np.kron(pure, np.diag([1., 0.])).ravel()
lower = np.array([[0., 1.], [0., 0.]])


def output(omega, noisy=True, tilt=0.):
    hidden = np.cos(.7)*x + np.sin(.7)*y + tilt*z
    drive = np.kron(np.kron(z/2, eye), hidden)
    h = np.kron(local, eye) - omega*drive
    jumps = [np.sqrt(rate)*np.kron(np.eye(4), op)
             for rate, op in ((.4, lower), (.4, lower.T), (.3, z))]
    if noisy:
        jumps.extend(np.sqrt(rate)*np.kron(np.kron(m,a),eye)
                     for rate,m,a in ((.05,z,eye), (.05,lower,eye), (.02,eye,x), (.02,eye,z)))
    loss = sum(j.conj().T @ j for j in jumps)
    def rhs(time, flat):
        rho = flat.reshape(8,8)
        change = -1j*(h@rho-rho@h) - (loss@rho+rho@loss)/2
        return (change + sum(j@rho@j.conj().T for j in jumps)).ravel()
    result = solve_ivp(rhs, (0,1.5), initial, method="DOP853", rtol=1e-12, atol=1e-14)
    assert result.success
    return result.y[:,-1].reshape(4,2,4,2).trace(axis1=1,axis2=3)


null = output(0)
clean_null = output(0, False)
eigenvalues, basis = np.linalg.eigh(null)
print("minimum null eigenvalue", eigenvalues.min())
for omega in (.2, .1, .05):
    state = output(omega)
    alternative = state
    eigen = np.linalg.eigvalsh(alternative)
    divergence = eigen @ np.log(eigen) - (basis.conj().T @ alternative @ basis).diagonal().real @ np.log(eigenvalues)
    difference = abs(state-output(-omega)).max()
    assert difference < 2e-14
    print(omega, "parity error, D/w^4, (1-F_squared)/w^2, odd/2w at tilt=.3",
          difference, divergence/omega**4, (1-np.trace(clean_null@output(omega,False)).real)/omega**2,
          abs(output(omega,tilt=.3)-output(-omega,tilt=.3)).max()/(2*omega))
