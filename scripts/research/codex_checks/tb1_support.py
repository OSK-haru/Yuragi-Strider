"""Dark flag of two coherent interrogations, and padding of a classical record."""
import numpy as np

for w in (.2,.1,.05,.025):
    flag = np.sin(w/2)**4
    print("omega, flag/omega^4, KL to null", w, flag/w**4, np.inf)
for copies in (1,4,16):
    print("equiprobable public labels, minimum bright eigenvalue",copies,.5/copies)
