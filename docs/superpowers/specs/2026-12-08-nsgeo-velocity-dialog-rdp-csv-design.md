# Velocity dialog: an RDP column, "Apex" for t0, three decimals, and Export CSV

Status: designed with the owner, 2026-12-08 ("go ahead with the first piece").
A small change. The second piece (below) is its own design, after this one.

## Why

The owner, looking at a line's and a grid's velocity dialog:

- wants each fit's **RDP** beside its velocity, not only in m/ns;
- reads **"t0"** as time zero, not the top of the hyperbola;
- does not believe a velocity to a tenth of a millimetre per nanosecond (the dialog writes 4
  decimals; the Profile panel already writes 3, from `nsgeo.velocity_display`, whose own note
  says more "would be an illusion of precision");
- wants the table's numbers in a **CSV**, without the clicked points.

## What it does (the owner's answers and approvals)

1. **Table.** The column "t0 (ns)" becomes **"Apex (ns)"**. A new **"RDP ± σ"** column sits
   right of "v ± σ (m/ns)". Velocity and its σ show 3 decimals, RDP and its σ 1. A fit across a
   carry shows "—" for RDP as it does for v and rms. A header click sorts by RDP too.
2. **The average.** Its line shows RDP too: `0.117 ± 0.001 m/ns · RDP 6.6 ± 0.1`. The line
   under it says "apex", not "t0": `2 fits · apex from 9.8 to 15.0 ns`, `1 fit · apex 15.0 ns`.
3. **Three decimals of m/ns wherever a velocity is written or compared in the plugin:**
   - the velocity dialog's box, its notes ("now gives …", "has its own velocity (…)"), the
     flag `applied …; now measures …` and the Delete fit question;
   - the grid dialog's velocity box and its header hint (`header ε 9 ≈ 0.100 m/ns`);
   - the Survey panel's fit tooltip;
   - the Processing panel's Migration row (`… — 0.100 m/ns · this line says 0.105`) (builder's
     call: a velocity readout like the others).

   Every "is the box still this number" check compares at the box's decimals, so the existing
   rules hold unchanged: an untouched Apply or OK changes nothing and keeps the stored velocity to
   the last digit; a picked fit or an applied average is stored unrounded. A velocity typed by
   hand is held to 3 decimals.
4. **Export CSV…**, a button beside Delete fit, disabled when the dialog lists no fits. It
   writes every fit the dialog lists, ticked or not, in the table's current order, with the
   numbers the table shows (measured from each line's current time zero). Exporting changes
   nothing and needs no Apply.

## Approaches

- **Chosen: one precision, from `nsgeo.velocity_display`.** `VELOCITY_DECIMALS` (3) and
  `RDP_DECIMALS` (1) already rule the Profile panel; the dialogs, Survey panel and Processing
  panel adopt them, and the "same velocity?" comparisons use one helper rounding to
  `VELOCITY_DECIMALS`. One place to change it later.
- A dialog-local constant: fixes the dialog, leaves the Survey tooltip, the grid dialog and
  the core's `applied_fit_note` at 4, and the two disagreeing about whether a re-measured fit
  "changed". Rejected.
- **CSV from the dialog's own rows** (chosen), not recomputed from the session: the file then
  matches the table by construction, unusable fits and current time zero included.

## The CSV

Columns, ASCII headers so any spreadsheet or R reads them:

| header | holds |
|---|---|
| `line` | the line's label, without the grid dialog's `*` (in a line's dialog too, so files combine) |
| `fit` | the fit's id, e.g. `fit-2` |
| `apex_ns` | apex time, 1 decimal |
| `apex_trace` | the apex's trace index |
| `apex_distance_m` | the line's measuring distance at that trace, 2 decimals; blank when the line has no distance calibration (owner shown this addition, not objected) |
| `v_m_ns`, `v_sigma_m_ns` | 3 decimals |
| `rdp`, `rdp_sigma` | 1 decimal |
| `rms_ns` | 2 decimals |
| `points` | number of clicked points |
| `flag` | the flag column's text |

A fit across a carry has blank `v_m_ns`, `v_sigma_m_ns`, `rdp`, `rdp_sigma` and `rms_ns`, as the
table shows "—". UTF-8, written with Python's `csv` module.

## Builder's calls

- The save dialog opens in the site's folder with the name `<line label>-velocity-fits.csv`
  or `<grid id>-velocity-fits.csv`, characters a file name cannot hold replaced by `_`. A write
  that fails says why in a message box; nothing else changes. A name typed without a suffix
  gets `.csv`.
- The CSV rows come from a pure function (rows in, text out) so they are tested without QGIS.
- σ_RDP = 2 · RDP · σ_v / v, as `velocity_fit_text` already does; factored into a helper in
  `nsgeo.velocity_display` so the column, the average and the CSV share it.
- An average σ below 0.0005 m/ns shows as `± 0.000` until the second piece replaces it.
- Internal names keep `t0_ns` (the stored field); only text shown to the user says "apex".

## Not in this piece

- **The second piece (owner chose A):** a fit's own σ only measures how well its clicks sit on
  its curve; on the owner's Poverty Point fits the fits scatter about 3× more than their σ
  allow. Each row loses its ±; a poorly constrained fit is flagged instead; the average becomes
  a plain mean whose ± and range come from the fits' own scatter; the "disagrees … may be
  layered" warning becomes a check for a trend of velocity with apex time. Its own design.
- A velocity that varies with depth: #187.

## Overlaps

PR #301 (antenna separation) also edits `velocity_dialog.py`; #304 edits `survey_dock.py`;
the new-GPR-grid branch edits `grid_dialog.py`. Whichever merges second resolves.
