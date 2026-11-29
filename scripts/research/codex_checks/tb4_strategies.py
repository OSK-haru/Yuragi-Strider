"""Exact C1 sign-sector propagation with one accessible ancilla and adaptive-event stress test."""
import numpy as np
from scipy.linalg import expm, block_diag
from scipy.special import kl_div

rng = np.random.default_rng(20261128)
eye = np.eye(4)
z = np.diag([1.,1.,-1.,-1.])
gamma, rate, t = .2,1.,1.
def interval(w,kappa=0.):
    noise = gamma/2*(np.kron(z,z)-np.eye(16))
    jump = np.kron([[0.,1.],[0.,0.]],np.eye(2))
    loss = jump.T@jump
    noise += kappa*(np.kron(jump,jump)-(np.kron(eye,loss)+np.kron(loss,eye))/2)
    drive = .5j*w*(np.kron(eye,z)-np.kron(z,eye))
    flips = rate/2*np.kron([[-1,1],[1,-1]],np.eye(16))
    return expm(t/2*(block_diag(noise+drive,noise-drive)+flips))


def unitary():
    a = rng.normal(size=(4,4))+1j*rng.normal(size=(4,4))
    q,r = np.linalg.qr(a)
    return q*(r.diagonal()/abs(r.diagonal()))


def output(channel,ket,gate):
    state = np.tile(np.outer(ket,ket.conj()).ravel(order="F")/2,2)
    mid = (channel@state).reshape(2,16)@np.kron(gate.conj(),gate).T
    return (channel@mid.ravel()).reshape(2,16).sum(0).reshape(4,4,order="F")


w = .025
for kappa in (0.,.5):
    channels = [interval(v,kappa) for v in (0.,w)]
    values = []
    for _ in range(512):
        ket = unitary()[:,0]
        gate,basis = unitary(),unitary()
        p,q = [(basis.conj().T@output(ch,ket,gate)@basis).diagonal().real for ch in channels]
        values.append((np.max(abs(q-p)/p)/w**2,np.sum(kl_div(q,p))/w**4))
    print(kappa,"max ratios and max KL",np.max(values,axis=0))
    r = np.exp(-kappa*t/2)
    dark = np.array([r,0,0,-1])/np.sqrt(1+r*r)
    bell = np.array([1.,0,0,1.])/np.sqrt(2)
    b,p = [(dark@output(ch,bell,eye)@dark).real for ch in channels]
    print("Bell background, relative change, binary KL scaled",b,(p-b)/(b*w*w),
          (kl_div(p,b)+kl_div(1-p,1-b))/w**4)
    assert np.isclose(b,r*r*(-np.expm1(-gamma*t))/(1+r*r))

for m in (1,10,100,1000,10000):
    l = t/m
    theta = np.sqrt(2*gamma*l)
    v = np.exp(-gamma*l)
    p = (1-v*np.cos(theta))/2
    first,second = v*np.sin(theta)/(2*p), v*np.cos(theta)/(4*p)
    triangle = (l+np.expm1(-rate*l)/rate)/rate
    all_pairs = (t+np.expm1(-rate*t)/rate)/rate
    coeff = second*2*m*triangle + first**2*(all_pairs-m*triangle)
    print("repeated rare event",m,"log P0, relative second coefficient",m*np.log(p),coeff)
