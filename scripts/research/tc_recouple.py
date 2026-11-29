"""Ideal-pulse check: victim XX DD (pi pulses at slot centres, 4 slots of 15), attacker A applies its own pi_x pulses at
times t_A. First-order secret leakage a1 = D/eps vs prediction (1/4)|int dz_V(t) s_A(t) dt|, dz_V = 2 s_V(t)."""
import numpy as np
from scipy.linalg import expm
I2=np.eye(2);X=np.array([[0,1],[1,0]],complex);N1=np.diag([0,1.]).astype(complex)
def run(tA, eps, T=60.0, tV=(7.5,22.5,37.5,52.5)):
    ev=sorted([(t,'V') for t in tV]+[(t,'A') for t in tA])
    H=eps*np.kron(N1-0.5*I2,N1); u=np.eye(4,dtype=complex); t0=0
    for t,w in ev:
        u=expm(-1j*H*(t-t0))@u; t0=t
        u=(np.kron(X,I2) if w=='V' else np.kron(I2,X))@u
    u=expm(-1j*H*(T-t0))@u
    if len(tA)%2: u=np.kron(I2,X)@u  # undo net attacker flip (known local op)
    p=np.array([1,1])/np.sqrt(2); rs=[]
    for x in (0,1):
        v=np.zeros(2);v[x]=1;psi=u@np.kron(v,p);r=np.outer(psi,psi.conj()).reshape(2,2,2,2);rs.append(np.einsum('iaib->ab',r))
    return 0.5*np.abs(np.linalg.eigvalsh(rs[0]-rs[1])).sum()
def pred(tA,T=60.0,tV=(7.5,22.5,37.5,52.5)):
    ts=np.linspace(0,T,600001); sV=(-1)**np.searchsorted(tV,ts); sA=(-1)**np.searchsorted(sorted(tA),ts)
    return 0.25*abs(np.trapezoid(2*sV*sA,ts))
for name,tA in [("free Ramsey",()),("synchronised (DEER)",(7.5,22.5,37.5,52.5)),("shifted by 3",(10.5,25.5,40.5,55.5)),("single pi at 30",(30.0,))]:
    e=1e-4; print(f"{name:22s} a1 = {run(tA,e)/e:8.4f}   pred {pred(tA):8.4f}")
