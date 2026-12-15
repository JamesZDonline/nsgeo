"""Peak vs centroid of the before-gain spectrum on real lines, per processing stage."""
import sys
from pathlib import Path
import numpy as np
from nsgeo.io.dzt import read_header, read_samples
from nsgeo.processing import Radargram, StepStack, build_step
from nsgeo.spectrum import trace_spectra, spectrum_size

root = Path(sys.argv[1])
surveys = {"campus": sorted(root.glob("FILE__0*.DZT")),
           "grid2": sorted((root / "grid2").rglob("*.DZT"))[:20],
           "with-dzg": sorted((root / "with-dzg").rglob("*.DZT"))[:20]}
STAGES = {
    "raw": [],
    "tz": [("time_zero", dict(mode="first_break", threshold=0.25))],
    "tz+dewow": [("time_zero", dict(mode="first_break", threshold=0.25)), ("dewow", dict(window_ns=4.0))],
    "pre-gain": [("time_zero", dict(mode="first_break", threshold=0.25)), ("dewow", dict(window_ns=4.0)),
                 ("bandpass", dict(low_mhz=100.0, high_mhz=700.0)), ("background_sliding", dict(window_traces=200))],
}

def measures(rg):
    a = trace_spectra(rg.data, rg.dt_ns)
    a = a[:, ~np.isnan(a).all(axis=0)]
    m = a.mean(axis=1)
    _, df = spectrum_size(rg.data.shape[0], rg.dt_ns)
    f = np.arange(m.size) * df
    peak = f[int(np.argmax(m))]
    band = f >= 50.0  # leave out DC / wow for the centroid
    cen = float((f[band] * m[band]).sum() / m[band].sum())
    s = np.sort(m)[::-1]
    return peak, cen

out = {}
for name, paths in surveys.items():
    for p in paths:
        h = read_header(p)
        src = Radargram(data=read_samples(p)[0].astype(float), dt_ns=h.dt_ns, t0_ns=h.position_ns)
        row = {}
        for st, steps in STAGES.items():
            stack = StepStack(); stack.source = src
            for n, kw in steps: stack.append(build_step(n, **kw))
            row[st] = measures(stack.result())
        out.setdefault(name, []).append((p.name, row))

for name, rows in out.items():
    print(f"\n{name} ({len(rows)} lines)   peak MHz [min-max]   centroid MHz [min-max]")
    for st in STAGES:
        pk = [r[st][0] for _, r in rows]; ce = [r[st][1] for _, r in rows]
        print(f"  {st:9s} peak {min(pk):4.0f}-{max(pk):4.0f}  centroid {min(ce):4.0f}-{max(ce):4.0f}")
    # per-line jump tz -> pre-gain
    jp = [abs(r['tz'][0] - r['pre-gain'][0]) for _, r in rows]
    jc = [abs(r['tz'][1] - r['pre-gain'][1]) for _, r in rows]
    jd = [abs(r['tz+dewow'][0] - r['pre-gain'][0]) for _, r in rows]
    print(f"  per-line |tz - pre-gain|: peak max {max(jp):.0f}, median {np.median(jp):.0f}; centroid max {max(jc):.0f}, median {np.median(jc):.0f}")
    print(f"  per-line |tz+dewow - pre-gain| peak: max {max(jd):.0f}, median {np.median(jd):.0f}")
for nm, r in out["with-dzg"][:1]:
    print("\nwith-dzg", nm, {k: (round(v[0]), round(v[1])) for k, v in r.items()})
