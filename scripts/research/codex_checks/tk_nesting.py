"""Check zero coupling at the Q1 curve/readout interfaces and a KL additivity example."""
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import simple_vs_full as svf
import shots_to_distinguish as std


def check_curves():
    step = svf.rc.STEP_US
    t = step*np.array([0, 2, 10, 44, 112])
    pure_decay, tls = .007, .013
    maximum = 0.
    count = 0
    for workload in ({}, {"static_mixed": True}, {"period_us": 5*step}):
        for g in (.002, .2):
            raw = svf.simple_curves(0., workload,t,t,t,pure_decay,g)
            fitted = svf.simple_curves(0., workload,t,t,t,pure_decay+tls/2,g)
            for curve,key,_ in std.CURVES:
                survival = np.exp(-tls*t)
                vis = np.exp(-(pure_decay+tls/2)*t)
                reference = survival if key=="p1" else (1+vis)/2
                if curve.endswith("_xy"):
                    reference = np.r_[reference,np.full(len(t),.5)]
                for spam in (None,(.023,.047)):
                    expected = reference
                    if spam:
                        offset = spam[0] if key=="p1" else spam[1]
                        expected = offset+(1-sum(spam))*reference
                    decayed = raw[key]*(survival if key=="p1" else np.sqrt(survival))
                    model = survival if key=="p1" else fitted[key]
                    outputs = [std.readout(curve,decayed,spam),std.readout(curve,model,spam)]
                    if spam is None:
                        outputs.append(std.probabilities(curve,raw[key],t,tls))
                    maximum = max(maximum,*(np.max(abs(p-expected)) for p in outputs))
                    count += 1
    print("curve/workload/rate/SPAM combinations, maximum absolute error",count,maximum)
    assert maximum < 1e-12


if __name__=="__main__":
    check_curves()
    d,theta=.9,.1
    single=d*np.arctanh(d)*(1-np.cos(theta))
    double=d**2*np.arctanh(d**2)*(1-np.cos(2*theta))
    print("single-use optimum, twice single, coherent two-use KL",single,2*single,double)
    assert double > 2*single
