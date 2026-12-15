"""Raw record (+ bandpass only): peak, amplitude centroid, power centroid, per survey."""
import json, sys
from pathlib import Path
import numpy as np
from nsgeo.io.dzt import read_header, read_samples
from nsgeo.processing import Radargram, StepStack, build_step
from nsgeo.spectrum import trace_spectra, spectrum_size

def measures(rg):
    a = trace_spectra(rg.data, rg.dt_ns); a = a[:, ~np.isnan(a).all(axis=0)]
    m = a.mean(axis=1); _, df = spectrum_size(rg.data.shape[0], rg.dt_ns)
    f = np.arange(m.size) * df; b = f >= 50.0
    return f[int(np.argmax(m))], (f[b] * m[b]).sum() / m[b].sum(), (f[b] * m[b] ** 2).sum() / (m[b] ** 2).sum()

local = Path(sys.argv[2])
site = json.load(open(sys.argv[1]))
surveys = {
    "Sunnyside G1": [l["path"] for l in site["lines"] if l["placement"].get("grid_id") == "Grid1"],
    "Sunnyside G5": [l["path"] for l in site["lines"] if l["placement"].get("grid_id") == "Grid5"],
    "campus": sorted(local.glob("FILE__0*.DZT")),
    "grid2": sorted((local / "grid2").rglob("*.DZT"))[:20],
    "with-dzg": sorted((local / "with-dzg").rglob("*.DZT"))[:20],
}
variants = {"raw": [], "raw+bandpass 250-750": [("bandpass", dict(low_mhz=250.0, high_mhz=750.0))],
            "raw+bandpass 100-400": [("bandpass", dict(low_mhz=100.0, high_mhz=400.0))]}
for name, paths in surveys.items():
    res = {v: [] for v in variants}
    for p in paths:
        h = read_header(p)
        src = Radargram(data=read_samples(p)[0].astype(float), dt_ns=h.dt_ns, t0_ns=h.position_ns)
        for v, steps in variants.items():
            st = StepStack(); st.source = src
            for n, kw in steps: st.append(build_step(n, **kw))
            res[v].append(measures(st.result()))
    print(f"\n{name} ({len(paths)} lines)")
    for v, r in res.items():
        r = np.array(r)
        cols = []
        for k, lab in ((0, "peak"), (1, "amp-cen"), (2, "pow-cen")):
            x = r[:, k]; cols.append(f"{lab} {x.min():3.0f}-{x.max():3.0f} (med {np.median(x):3.0f})")
        print(f"  {v:22s} " + "   ".join(cols))
