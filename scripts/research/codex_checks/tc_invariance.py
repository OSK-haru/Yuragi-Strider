"""Check channel symmetries and secret independence of a private input frame."""
import numpy as np
from scipy.linalg import expm

eye = np.eye(2)
x = np.array([[0., 1.], [1., 0.]])
y = np.array([[0., -1j], [1j, 0.]])
z = np.diag([1., -1.])
lower = np.array([[0., 1.], [0., 0.]])


def dissipator(jump):
    loss = jump.conj().T @ jump
    identity = np.eye(len(loss))
    return (np.kron(jump.conj(), jump)
            - (np.kron(identity, loss) + np.kron(loss.T, identity))/2)


def channel(h, noise, time):
    identity = np.eye(len(h))
    generator = -1j*(np.kron(identity,h) - np.kron(h.T,identity))
    return expm(time*(generator+noise))


def run():
    conjugate = np.kron(x,x)
    for name, generator in (
        ("Z dephasing", dissipator(z)), ("down only", dissipator(lower)),
        ("equal up/down", (dissipator(lower)+dissipator(lower.T))/2)):
        print(name, np.linalg.norm(conjugate@generator@conjugate-generator))
    n = (eye-z)/2
    joint_eye = np.eye(4)
    noise = (.13*dissipator(np.kron(lower,eye))+.08*dissipator(np.kron(z,eye))
             +.09*dissipator(np.kron(eye,lower))+.11*dissipator(np.kron(eye,z)))
    largest = 0.
    for axes in ((x,x),(x,-x),(x,y,x,y)):
        evolution = np.eye(16)
        for axis in axes:
            for angle in (.1,.4,.4,.1):
                h = .37*np.kron(n,n)+np.pi*angle*np.kron(axis,eye)/(.4)
                evolution = channel(h,noise,.2)@evolution
        probe = (eye+x)/2
        outputs = []
        for secret in (0,1):
            rho = np.zeros((4,4),complex)
            for frame in (0,1):
                victim = np.diag([1-secret,secret])
                flip = np.linalg.matrix_power(x,frame)
                joint = np.kron(flip@victim@flip,probe)
                rho += (evolution@joint.ravel(order="F")).reshape(4,4,order="F")/2
            assert abs(np.trace(rho)-1)<1e-12
            outputs.append(rho)
        largest = max(largest,np.linalg.norm(outputs[1]-outputs[0]))
    print("maximum framed joint-state difference", largest)
    assert largest < 1e-13


if __name__ == "__main__":
    run()
