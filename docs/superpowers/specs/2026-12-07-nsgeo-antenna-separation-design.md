# Antenna separation in velocity fits, read from pulseEKKO-converted DZT headers (#296)

## Why

Every velocity fit uses the zero-offset hyperbola t = √(t0² + 4x²/v²), which puts the
transmitter and receiver at one point. A ground-coupled antenna has them some distance s
apart, so a shallow target's hyperbola is flatter at the top than the model expects and the
fit reads fast. With s = 0.23 m and a true v of 0.12 m/ns, a target 0.05–0.6 m deep reads
5–28 % fast when its times are measured from the first break, as a Time zero step measures
them. Native GSSI antennas have a separation too.

DZT files converted from pulseEKKO data keep the original header as free text in `rh_text`
(offset 44, length `rh_ntext`): `FREQ=500`, `ANTSEP=0.230`, `STARTPOS=…`, `FINALPOS=…`
among other lines. nsgeo does not read it, and `rh_antname` reads "not specified".

## Goals

- A per-line antenna separation, used by every velocity fit through the two-leg
  (bistatic) travel time.
- Time zero handled so the separation removes the whole error, not part of it.
- The separation read from a converted file's header text, with its frequency shown.
- **Every existing velocity stays reproducible.** Separation 0 runs today's fitting code
  unchanged. Every existing site opens with separation 0 on every line, so no saved fit,
  applied velocity, grid velocity or hand-fit test result moves. A test proves it.

## Non-goals

- Changing the DZT reader's data path. The converted data already imports correctly;
  only the header text is new input.
- Treating the exact-zero tail padding of converted files as no-data.
- Depth conversion: the depth axis stays v·t/2.
- Using `STARTPOS` as the line's starting distance.
- A frequency column on the Lines map layer.

## Approaches considered

For each choice, the owner picked option A (2026-12-07, "go with all A").

| Choice | Picked | Not picked |
|---|---|---|
| Where the separation lives | **Per line**, saved in the project, set in the velocity dialogs (the grid dialog sets every line on the grid at once) | per grid plus a site value for GPS lines; one per site; a site table keyed by antenna name |
| Separations for known GSSI antennas | **None built in**: 0 m until set, with a hint on a named antenna | a built-in table (no published figure we trust) |
| How a saved fit uses it | **Fits follow their line's current separation**, as they follow its ruler and time zero; the fit and the velocity record note the model their numbers were measured with | each fit freezes its own separation (grid averages would mix models) |
| Time zero | **Add s/c when the line's stack has a Time zero step**; nothing on the radar's own zero | no handling (removes only a fifth to a half of the error); fit the shift as a fourth unknown (unstable) |
| Header separation on converted files | **Automatic for lines imported from now on; offered, not applied, for lines already in a saved project** | never automatic; always automatic (would move existing fits) |
| Frequency | **Shown in the velocity dialogs and the Add step dialog's header line**; `STARTPOS`/`FINALPOS` parsed and kept, unused | a map-layer column; STARTPOS as starting distance |

The time-zero finding: fitting synthetic two-leg times (s = 0.23 m, v = 0.12 m/ns, times
from the first break) gives a fitted v of 1.27× / 1.22× / 1.14× / 1.07× / 1.05× today at
depths 0.05 / 0.10 / 0.20 / 0.40 / 0.60 m. The two-leg model alone gives
1.22× / 1.12× / 1.08× / 1.05× / 1.03×, and the two-leg model with s/c added back gives
1.00× throughout.

## The model

A point reflector at depth d under a transmitter and receiver s apart, centred at x, with
the apex at x0, records the two-leg time from transmission

    T(x) = (√((x − x0 − s/2)² + d²) + √((x − x0 + s/2)² + d²)) / v

A fit's times are on the line's clock (0 ns where its stack puts it). On that clock

    t(x) = T(x) − L

where L, the **lead**, is the time from transmission to 0 ns:

- **L = s / c** when the line's stack has an enabled Time zero step (any mode). 0 ns is
  then the direct wave, and the direct wave's first arrival is the air wave crossing s.
- **L = 0** with no Time zero step: the radar's own zero is taken as transmission.

`t0` stays what it is today: the apex time on the line's clock, t(x0) = 2√(d² + s²/4)/v − L,
which is where the drawn curve peaks. With s = 0, L is 0 and the model is today's.

### Fitting

- **s = 0 runs today's code path unchanged**, branch for branch, so its numbers are
  bit-for-bit today's.
- **s > 0**: for each apex in today's search window (same window, same 101 steps, same
  "best rms wins"), fit d and v by least squares in time. For a fixed d, T is g(d)/v, so
  the best 1/v is a closed form (Σgτ/Σg², τ = t + L). That leaves a one-dimensional search
  over d in (0, c·max(τ)/2]: a coarse scan, then golden-section refinement around the best
  scan point. A best d at either end of the range counts as non-physical, with today's
  message. v's standard error comes from the Jacobian of t with respect to (d, v) at the
  best fit, scaled by the residual variance with today's degrees of freedom. The rms is in
  time, as today.
- Today's input checks, the "singular" rule (every point the same distance from the apex)
  and the "faster than light" refusal are unchanged.
- The estimator differs from today's linearised fit in t², so a fit at 0.001 m differs from
  one at 0 m by that change as well as by the separation (tiny on real data).

### Drawing

`HyperbolaFit` carries `antsep_m` and `lead_ns` (default 0). `hyperbola_time` evaluates the
fit's own model, so a drawn curve uses the same model as the fit. `hyperbola_sample_x`
keeps its spacing rule (positions only; the times come from `hyperbola_time`).

## What is stored

- **`Line.antenna_sep_m: float | None`**, default None. None means "not set" and fits use
  0 m. Saved as `"antenna_sep_m"` in the line's entry only when it is not None.
  `Line.open` sets it from the header's `ANTSEP` when the header has one (a new import).
  `load_site` sets it from the entry, None when absent, never from the header. So an
  existing project opens with every line at 0 m.
- **`StoredFit.antsep_m` and `StoredFit.lead_ns`** (default 0.0): the model its stored
  numbers were measured with. Written to the file only when non-zero, so a site with no
  separation saves exactly as today. `fit_at_zero` takes the line's current separation and
  lead, refits with them, and records them on the fit it returns.
- **`SourceFit.antsep_m` and `SourceFit.lead_ns`** (default 0.0): copied by
  `SourceFit.of`. Written only when non-zero, and read with default 0.0.
- **Schema version 7** (`ANTENNA_SEP_SCHEMA_VERSION`, chained after M21d's track-anchor
  version 6, which reached main first): a site where any line has a non-zero
  separation, or any stored fit or record member notes one, saves as 7. An older nsgeo then
  refuses the file instead of opening it at 0 m and dropping the separation on its next
  save. Any other site saves as 1 to 6, as today.
  *Renumbered 2026-12-10:* #312's mean-record version took 7 on main first, so this is
  now 8, chained after it, and any other site saves as 1 to 7.

## The header text

`DztHeader` gains `frequency_mhz`, `antsep_m`, `start_pos_m` and `final_pos_m`, all
`float | None` and default None.

- The text is parsed only when `rh_antname` is blank or "not specified" (case and
  surrounding space ignored). A named antenna is left as today.
- The block is `rh_ntext` bytes at offset `rh_text`, decoded as Latin-1 and cut at the first
  NUL. `read_header` reads past 1024 bytes only when the block runs past them, and never past
  the start of the data or 64 KiB. `rh_text` counts from the start of the file. The layout
  (CRLF lines, then LF lines, a run-on `ANTSEP=… PULSER VOLTAGE…` line, a trailing NUL) was
  checked read-only against real converted files. Tests rebuild that shape synthetically,
  because no converted file may be committed.
- Each value is matched as `KEY=number` anywhere in the block (spaces around `=` allowed,
  key not preceded by a letter or underscore), so a run-on line such as
  `ANTSEP=0.230 PULSER VOLTAGE (V)=180` still reads.
- `UNITS=` meters/metres/m keeps the distances, feet/ft converts them to metres, an absent
  `UNITS` counts as metres, and any other unit drops the distances (`ANTSEP`, `STARTPOS`,
  `FINALPOS`).
- `FREQ` must be finite and positive. `ANTSEP` must be finite and from 0 to 5 m.
  `STARTPOS`/`FINALPOS` must be finite. A value that fails is dropped on its own.
- Tolerant throughout: a missing, cut-short, out-of-range or differently worded block, or
  an offset past the bytes read, leaves the four fields None. It never raises.

## The QGIS side

- **Velocity dialogs.** A line's **Set velocity override…** dialog gets "Antenna separation
  (m)" (0 to 5 m, mm steps), with a note saying where the value came from: "from the file's
  header" (it equals the header's `ANTSEP`), "set by you", or "0 m, not set". For a line not
  set whose header has `ANTSEP`, the field is filled with it and the note says "0.230 m from
  the file's header — Set to use it". The grid's velocity dialog has the same field for
  every line on the grid. When the lines differ, it shows "mixed" and leaves them alone
  until a value is typed. A line with a named antenna at 0 m gets the hint "Set your
  antenna's transmitter–receiver separation from its manual to correct shallow fits." The
  frequency shows beside it ("Antenna: not specified, 500 MHz from the header text").
  The field has its own **Set** button, which saves the separation at once, as Delete fit
  does. It does not wait for the dialog's Apply, and Cancel does not undo it, so a grid
  with no velocity yet can still take a separation, and Clear never touches it. Set
  re-measures the listed fits at once. Nothing re-applies by itself: an applied velocity
  keeps its number and the dialog notes "applied …; now measures …", as for a time-zero
  change. In the grid dialog the field shows the lines' common separation. When every line
  is unset and their headers agree on one `ANTSEP`, the field is filled with it and the
  note says "0.230 m from the files' headers — Set to use it on every line"; nothing
  changes until Set. Lines whose separations differ (an unset line counts as 0 m) show
  "mixed". (Builder's calls, after the builder check.)
- **Profile panel.** Fits made on the panel, the saved fits it draws, and the radar-clock
  note's "measured from the first break" figure all use the line's separation, the last
  with L = s/c, since it imagines a Time zero step. A saved fit records the separation and
  lead it was made with. The read-out adds "· separation 0.23 m" when it is not 0.
- **Add step dialog.** The header line gives the frequency when the header text has it:
  "antenna not specified, 500 MHz".
- **Box tracer.** Its internal shape check keeps the zero-offset model; it only decides
  which dots to keep. The dots it returns are fitted with the line's separation, like
  clicked points.
- **User guide.** A short section on the antenna separation and time zero.

## Order of work

The core (fit, saved fits, velocity records, header parsing, line and project file) and
the QGIS files no open PR touches come first. The velocity dialogs' separation field, the
Profile panel and the session's setter wait for PRs #291 and #292 to merge, because they
touch `plugin.py`, `session.py`, `layers.py`, `ui/profile_dock.py` and `ui/profile_view.py`.

## Left to the builder

- Scan size and tolerance of the depth search, as long as synthetic two-leg points recover
  v to within 1e-6 relative.
- The names of the helper that gives a line's separation and lead.
- Exactly where the separation field sits in each dialog.
