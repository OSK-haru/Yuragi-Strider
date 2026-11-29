"""Check a local linear-response identity on synthetic, dimensionless channels."""
import numpy as np
from scipy.integrate import solve_ivp


def random_unitary(rng, d):
    matrix = rng.normal(size=(d,d)) + 1j*rng.normal(size=(d,d))
    q,r = np.linalg.qr(matrix)
    return q * (r.diagonal()/abs(r.diagonal()))


def propagate(rhs, state):
    result = solve_ivp(rhs, (0,.5), state, method="DOP853", atol=1e-13, rtol=2e-12)
    assert result.success
    return result.y[:,-1]


def generator(h, j, rho):
    loss = j.conj().T@j
    return -1j*(h@rho-rho@h)+j@rho@j.conj().T-(loss@rho+rho@loss)/2


def check(seed):
    rng = np.random.default_rng(seed)
    def observable(d):
        u = random_unitary(rng,d)
        return (u*np.linspace(-1,1,d))@u.conj().T
    v,b = observable(2),np.kron(observable(2),np.eye(2))
    hv,ha = observable(2),observable(4)
    j = .3*random_unitary(rng,2)@np.array([[0.,1.],[0.,0.]])
    full_j = np.kron(j,np.eye(4))
    probe = random_unitary(rng,4)[:,0]
    ar = np.outer(probe,probe.conj())
    victim = np.diag([.7,.3]).astype(complex)
    basis = random_unitary(rng,4)
    maps = [random_unitary(rng,4) @ (basis[:,i:i+2]@basis[:,i:i+2].conj().T)
            for i in (0,2)]
    read = random_unitary(rng,4)
    def measure(rho):
        return np.diag(read.conj().T@rho@read).real
    def joint(e):
        h = np.kron(hv,np.eye(4))+np.kron(np.eye(2),ha)+e*np.kron(v,b)
        def step(rho):
            return propagate(lambda t,s: generator(h,full_j,s.reshape(8,8)).ravel(),
                             rho.ravel()).reshape(8,8)
        mid = step(np.kron(victim,ar))
        out = []
        for m in maps:
            k = np.kron(np.eye(2),m)
            state = step(k@mid@k.conj().T)
            out.extend(measure(state.reshape(2,4,2,4).trace(axis1=0,axis2=2)))
        return np.array(out)
    def local(state, source, tangent):
        def rhs(t,s):
            a,r,d = s[:4].reshape(2,2),s[4:20].reshape(4,4),s[20:].reshape(4,4)
            return np.r_[generator(hv,j,a).ravel(),(-1j*(ha@r-r@ha)).ravel(),
                         (-1j*(ha@d-d@ha+np.trace(v@a)*(b@r-r@b))).ravel()]
        end = propagate(rhs,np.r_[state.ravel(),source.ravel(),tangent.ravel()])
        return end[:4].reshape(2,2),end[4:20].reshape(4,4),end[20:].reshape(4,4)
    a,r,d = local(victim,ar,np.zeros_like(ar))
    reference = np.concatenate([measure(local(a,m@r@m.conj().T,m@d@m.conj().T)[2]) for m in maps])
    null = joint(0.)
    errors = []
    for e in (1e-2,1e-3,1e-4):
        plus,minus = joint(e),joint(-e)
        errors.append([np.max(abs((plus-minus)/(2*e)-reference)),
                       np.max(abs((plus+minus)/2-null))])
    return errors


if __name__ == "__main__":
    errors = np.max([check(seed) for seed in range(24)],axis=0)
    print("max odd derivative error, even change",errors)
    assert errors[-1,0] < 2e-8
    # Joint vs product hidden states with identical one-body marginals.
    z = np.diag([1.,-1.])
    total = np.kron(z,np.eye(2))+np.kron(np.eye(2),z)
    bell = np.array([1.,0.,0.,1.])/np.sqrt(2)
    for state in (np.outer(bell,bell),np.eye(4)/4):
        print("first and second moments",np.trace(state@total),np.trace(state@total@total))
    sign = np.array([1,-1,-1,1])
    print("cyclic average",np.mean([np.roll(sign,k) for k in range(4)],axis=0))
    print("delayed start",np.mean([np.r_[np.ones(k),sign[:4-k]] for k in range(4)],axis=0))
