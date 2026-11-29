"""Closed four-slot powers and finite-pulse, dissipative Ramsey KL per shot."""
import numpy as np
from scipy.linalg import expm
from scipy.optimize import least_squares
from ta_cycle import slot, SHAPE, PAULI, vector


sequences = {"XX": (0,0,0,0), "XXbar": (0,2,0,2), "XY4": (0,1,0,1)}
def closed(e):
    pulses = {(k,b): slot(e*b,k*np.pi/2,800) for k in range(3) for b in (0,1)}
    for name, sequence in sequences.items():
        for schedule in ((0,0,0,0),(0,1,0,1),(0,0,1,1)):
            if schedule == (0,0,1,1) and name != "XY4":
                continue
            pair = []
            for b in (0,1):
                u = np.eye(2)
                for k,m in zip(sequence,schedule):
                    u = pulses[k,b^m] @ u
                pair.append(u)
            u,v = pair
            phi = vector(v@u.conj().T)
            relative = np.linalg.matrix_power(u,50).conj().T @ np.linalg.matrix_power(v,50)
            yield (name,schedule), [np.linalg.norm(phi[:2]),abs(phi[2]),
                                    abs(relative[1,0])**2/(1+abs(relative[0,0]))]


def dissipative(e, slices, rate, coefficients=False):
    # T=1, slot=15, cycle=60. Isotropic symmetric T1 and dephasing.
    eye = np.eye(2)
    noise = rate*sum(np.kron(op.conj(),op)-np.eye(4) for op in PAULI)/4
    diff = -1j*np.kron(eye,-e*PAULI[2]/2)
    def step(h, dt):
        base = noise-1j*(np.kron(eye,h)-np.kron(h.T,eye))
        if coefficients:
            # Coefficients of orders 0, 1, 2; here e=1 in diff.
            return expm(dt*(np.kron(np.eye(3),base)+np.kron(np.eye(3,k=-1),diff)))
        return expm(dt*(base+diff))
    wait = step(0*eye,7)
    density = SHAPE.density((np.arange(slices)+.5)/slices)
    slots = []
    for axis in (PAULI[0], PAULI[1], -PAULI[0]):
        u = wait
        for amp in np.pi*density/density.mean():
            u = step(amp*axis/2,1/slices) @ u
        slots.append(wait@u)
    for name,seq in sequences.items():
        cycle = np.eye(len(wait))
        for k in seq:
            cycle = slots[k] @ cycle
        block = np.zeros(len(wait),complex)
        block[0] = 1
        times = np.arange(1,33)/16
        c = []
        for _ in times:
            block = cycle@block
            c.append((block[-4]+block[-1]).real)
        if coefficients:
            contrast = .8*np.exp(-.4*times)/2
            null = .5+contrast
            weight = contrast/np.sqrt(null*(1-null))
            base = np.column_stack((weight,weight*times))
            target = weight*np.array(c)
            residual = target-base@np.linalg.lstsq(base,target,rcond=None)[0]
            extra = -.5*weight*times**2
            extra -= base@np.linalg.lstsq(base,extra,rcond=None)[0]
            free_residual = residual-max(0,extra@residual/(extra@extra))*extra
            yield name, [np.mean(residual**2),np.mean(free_residual**2)]
            continue
        p = (1+.8*np.exp(-.4*times)*c)/2
        scale = e**2
        def residual(par, free):
            a,g = par[:2]*scale
            oscillation = np.cos(np.sqrt(max(par[2]*scale,0))*times) if free else 1.
            q = (1+(.8+a)*np.exp(-(.4+g)*times)*oscillation)/2
            d = p-q
            # 2 KL(p||q)/d^2, Taylor in d, avoids loss for p~q.
            factor = sum(2*d**(k-2)*((-1)**k/q**(k-1)+1/(1-q)**(k-1))/(k*(k-1))
                         for k in range(2,9))
            return d*np.sqrt(factor)/scale
        values = []
        for free in (False,True):
            start = [0,0,.01] if free else [0,0]
            bounds = ([-np.inf,-np.inf,0],np.inf) if free else (-np.inf,np.inf)
            fit = least_squares(residual,start,args=(free,),bounds=bounds,
                                jac="3-point",xtol=1e-12,gtol=1e-11)
            assert fit.success
            values.append(np.mean(fit.fun**2)*scale**2)
        yield name, values


if __name__ == "__main__":
    grid = np.geomspace(.002,.01,7)
    series = [dict(closed(e)) for e in grid]
    for key in series[0]:
        values = np.array([row[key] for row in series])
        slopes = np.polyfit(np.log(grid),np.log(values.clip(1e-32)),1)[0]
        if key == ("XY4",(0,1,0,1)):
            print("closed",key,"exact identity")
        else:
            if key == ("XY4",(0,0,1,1)):
                slopes[1] = np.nan  # identically zero by symmetry
            print("closed",key,slopes)
    for slices in (64,128):
        print(slices, "Taylor coefficients of 2KL at order four",
              dict(dissipative(1,slices,.002,coefficients=True)))
        grid = np.array([.0001,.0002,.0004,.0008])
        series = [dict(dissipative(e,slices,.002)) for e in grid]
        for key in sequences:
            values = np.array([row[key] for row in series])
            print(slices,key,"2KL at first epsilon",values[0],"successive slopes",
                  np.diff(np.log2(values),axis=0).T)
