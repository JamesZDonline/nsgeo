"""Sunnyside Grid 1: peak and centroid per line with each line's own saved stack, by offset."""
import json, sys
import numpy as np
from nsgeo.io.dzt import read_header, read_samples
from nsgeo.processing import Radargram, StepStack, build_step
from nsgeo.spectrum import trace_spectra, spectrum_size
from nsgeo.wavelength import measured_radargram, dominant_frequency_mhz

site = json.load(open(sys.argv[1]))
lines = sorted((l for l in site["lines"] if l["placement"].get("grid_id") == "Grid1"), key=lambda l: l["placement"]["offset"])

def spec(rg):
    a = trace_spectra(rg.data, rg.dt_ns); a = a[:, ~np.isnan(a).all(axis=0)]
    m = a.mean(axis=1); _, df = spectrum_size(rg.data.shape[0], rg.dt_ns)
    f = np.arange(m.size) * df
    band = f >= 50.0
    cen = float((f[band] * m[band]).sum() / m[band].sum())
    # power-weighted centroid too
    cenp = float((f[band] * m[band] ** 2).sum() / (m[band] ** 2).sum())
    order = np.argsort(m)[::-1]
    second = next(i for i in order[1:] if abs(i - order[0]) > 2)
    return f[order[0]], cen, cenp, f[second], m[second] / m[order[0]], df, m, f

rows = []
for l in lines:
    p = l["path"]; h = read_header(p)
    src = Radargram(data=read_samples(p)[0].astype(float), dt_ns=h.dt_ns, t0_ns=h.position_ns)
    st = StepStack(); st.source = src
    for s in l["stack"]:
        st.append(build_step(s["step"], **s["params"]))
        if not s["enabled"]: st.set_enabled(len(st.entries) - 1, False)
    rg = measured_radargram(st)
    pk, cen, cenp, f2, ratio, df, m, f = spec(rg)
    raw = spec(src)
    rows.append((l["placement"]["label"], l["placement"]["offset"], pk, cen, cenp, f2, ratio, raw[0], raw[1], rg.data.shape, df))
    if l["placement"]["label"] in ("FILE__001", "FILE__020", "FILE__040"):
        sel = (f >= 100) & (f <= 700)
        top = np.argsort(m[sel])[::-1][:6]
        print(l["placement"]["label"], "top bumps MHz/rel:", [(round(f[sel][i]), round(m[sel][i] / m[sel].max(), 2)) for i in top])
print("df", rows[0][-1], "shape", rows[0][-2])
print(f"{'line':10s} {'off':>5s} {'peak':>5s} {'2nd':>5s} {'2nd/pk':>6s} {'cen':>5s} {'cenP':>5s} | raw peak cen")
for r in rows:
    print(f"{r[0]:10s} {r[1]:5.2f} {r[2]:5.0f} {r[5]:5.0f} {r[6]:6.2f} {r[3]:5.0f} {r[4]:5.0f} | {r[7]:5.0f} {r[8]:5.0f}")
off = np.array([r[1] for r in rows])
for name, k in (("peak", 2), ("centroid", 3), ("power centroid", 4), ("raw peak", 7), ("raw centroid", 8)):
    v = np.array([r[k] for r in rows]); slope = np.polyfit(off, v, 1)[0]
    print(f"{name:15s} range {v.min():4.0f}-{v.max():4.0f}  median {np.median(v):4.0f}  line-to-line |diff| median {np.median(np.abs(np.diff(v))):3.0f}  trend {slope*19.5:+5.0f} MHz across the grid  r={np.corrcoef(off, v)[0,1]:+.2f}")
