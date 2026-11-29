"""Stroboscopic second variation and finite-coupling comparison, time unit T."""
import numpy as np
from scipy.linalg import expm
from ta_cycle import PAULI, SHAPE, rotation

P = 60.
cases = [(name, schedule) for name in ("XX","XXbar","XY4")
         for schedule in ("static","alt","once") if schedule!="once" or name=="XY4"]
axes = {"XX":[0]*4,"XXbar":[0,2,0,2],"XY4":[0,1,0,1]}
labels = {"static":[0]*4,"alt":[0,1,0,1],"once":[0,0,1,1]}


def toggled(name,schedule,count=256):
    dt = 1/count
    density = SHAPE.density((np.arange(count)+.5)*dt)
    angles = np.pi*density/density.sum()
    ideal = np.eye(2)
    parts = []
    for phase,bit in zip(axes[name],labels[schedule]):
        axis = [PAULI[0],PAULI[1],-PAULI[0]][phase]
        zz = ideal.conj().T@PAULI[2]@ideal
        yy = ideal.conj().T@(1j*axis@PAULI[2])@ideal
        z,y = [np.einsum("kij,ji->k",PAULI,a).real/2 for a in (zz,yy)]
        f = np.cumsum(angles)-angles/2
        values = np.vstack([np.tile(z,(7*count,1)),
                            np.cos(f)[:,None]*z+np.sin(f)[:,None]*y,
                            np.tile(-z,(7*count,1))])
        parts.append((1-2*bit)*values)
        ideal = -1j*axis@ideal
    return np.vstack(parts)


def project(x):
    d = .4*np.exp(-.4*x)
    w = d/np.sqrt(.25-d*d)
    base = np.column_stack((w,x*w))
    return (np.eye(len(x))-base@np.linalg.pinv(base))*w


def amplitude(f,g):
    dt = P/len(f)
    s = (np.arange(len(f))+.5)*dt
    left,right = [np.sum(f*(np.exp(-g*t)*dt)[:,None],axis=0) for t in (s,P-s)]
    return left@right/(-np.expm1(-g*P))**2


def cycles(e,g,count):
    eye = np.eye(2)
    dissipator = g*sum(np.kron(a.conj(),a)-np.eye(4) for a in PAULI)/4
    density = SHAPE.density((np.arange(count)+.5)/count)
    pulses = {}
    for bit in (0,1):
        shift = -e*PAULI[2]/2
        base = dissipator-1j*(np.kron(eye,(1-bit)*shift)-np.kron(bit*shift.T,eye))
        wait = expm(7*base)
        for phase,axis in enumerate((PAULI[0],PAULI[1],-PAULI[0])):
            drive = -.5j*(np.kron(eye,axis)-np.kron(axis.T,eye))
            u = wait
            for a in np.pi*density/density.mean():
                u = expm((base+a*drive)/count)@u
            pulses[phase,bit] = wait@u
    out = {}
    for key in cases:
        u = np.eye(4)
        for phase,bit in zip(axes[key[0]],labels[key[1]]):
            u = pulses[phase,bit]@u
        out[key] = u
    return out


if __name__=="__main__":
    fields = {key:toggled(*key) for key in cases}
    x = .6*np.arange(1,9)
    proj = project(x)
    print("Q",4*np.mean((proj@np.exp(-x))**2))
    for key,f in fields.items():
        s = (np.arange(len(f))+.5)*P/len(f)
        moment = ((P-s)[:,None]*f).mean(0)*P
        print(key,"F0,F1",f.mean(0)*P,moment)
        for g in (.0001,.0002,.0005,.001,.002,.005,.01):
            k = amplitude(f,g)
            print(g,"2KL coefficient",np.mean((proj@np.exp(-x))**2)*k*k/16)
    for t1 in (100,200,300):
        g = .04/t1
        ns = np.rint(x/(g*P)).astype(int)
        observed = ns*g*P
        proj = project(observed)
        comparisons = {key:[] for key in cases}
        for khz in (1,3,10,30,100):
            e = 2*np.pi*khz*.00004
            for key,u in cycles(e,g,96).items():
                c = np.array([np.linalg.matrix_power(u,int(n))[:,0][[0,3]].sum().real for n in ns])
                leading = -e**2*amplitude(fields[key],g)*(proj@np.exp(-observed))/4
                comparisons[key].append(np.linalg.norm(proj@(c-1)-leading)/np.linalg.norm(leading))
        for key,v in comparisons.items():
            print(t1,key,"higher/second",np.round(v,3))
