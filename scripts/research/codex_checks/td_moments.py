"""Taylor coefficients of an uncoupled qubit's integrated population contrast."""
import numpy as np
from scipy.linalg import expm


def coefficients(damping, axes, count):
    pos = (np.arange(count)+.5)/count
    density = np.exp(-18*(pos-.5)**2)
    angular_speed = np.pi*density/density.mean()
    def generator(x,y):
        base = np.array([[0,0,y,0],[0,0,-x,0],[-y,x,0,0],[0,0,1,0.]])
        return np.kron(np.eye(3),base)-np.kron(np.eye(3,k=-1),np.diag([*damping,0]))
    wait = expm(7*generator(0,0))
    state = np.zeros(12)
    state[2] = 1
    for x,y in axes:
        state = wait@state
        for speed in angular_speed:
            state = expm(generator(x*speed,y*speed)/count)@state
        state = wait@state
    return state[3::4]


for name,axes in (("XX",[(1,0)]*4),("XXbar",[(1,0),(-1,0)]*2),
                  ("XY4",[(1,0),(0,1)]*2)):
    for damping in ((.5,.5,1),(1,1,0)):
        for n in (64,128):
            print(name,damping,n,coefficients(damping,axes,n))
