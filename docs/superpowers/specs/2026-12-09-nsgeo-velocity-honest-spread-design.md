# Velocity dialog, second piece: an uncertainty taken from the fits' own scatter

Status: designed with the owner, 2026-12-09 ("build the second piece on the first and we'll PR
them together"). It is built on branch `nsgeo-velocity-dialog-rdp-csv`, on top of the first piece
(`2026-12-08-nsgeo-velocity-dialog-rdp-csv-design.md`), and both go to one PR. It replaces the
grid velocity design's inverse-variance mean (`2026-11-12-nsgeo-grid-velocity-from-fits-design.md`
§4 and §7) for every average made from now on.

## Why

The owner doesn't believe the ± on real data. On their Poverty Point site (19 hyperbola fits on 15
tape lines, 17 of them ticked in the applied average):

- **Each fit's ± is too small.** A fit's σ measures how well its clicked points sit on the curve
  that was clicked. It cannot see errors that move every click together, such as following a
  slightly different phase or placing the apex a little off. The fits scatter about 3–4× more than
  their σ allow (reduced χ² 9.8 over the 17 ticked fits, 17 over all 19). Two fits about 60 traces
  apart on file36 give 0.102 and 0.125.
- **So every row is flagged.** "disagrees with another fit" fires on every row. It tests
  |Δv| > 2·√(σa² + σb²), and the σ are too small.
- **The average looks too precise.** It reads 0.120 ± 0.001, an inverse-variance mean whose ±
  shrinks with every fit added, whatever the scatter. Weighting by an untrustworthy σ also lets the
  three tightest fits carry half the weight, pulling the mean from 0.124 (plain) to 0.120.
- **The layering warning is wrong here.** It cannot tell layering from scatter, so it fires on
  everything. Here velocity has no trend with apex time.

The owner's concern: if the ground *is* layered, no single number is right. The dialog should
check for that pattern before it boils the fits down to one number.

## What it does

### The owner's choices

- **Option A** (over B, which widens each fit's ± by the extra scatter):
  - no ± on a single fit;
  - a fit whose points don't pin its velocity down is flagged "poorly constrained";
  - the average is a **plain mean**, its ± and range taken from the fits' own scatter;
  - a check for a **trend of velocity with apex time** replaces "the ground may be layered".
- **A per-row "far from the other fits" flag at 2 standard deviations**, replacing "disagrees with
  another fit". The owner chose 2 over the 3 proposed. They were shown the risk: unticking the
  flagged fits makes the next extremes look far. The call below, comparing each fit with every
  listed fit, is what keeps 2 from cascading. (The fixed 2 was later replaced; see the next item.)
- **Student's t for few fits, in both tests** (2026-12-10, after the whole-branch review). A
  simulation of fits that scatter with no outliers and no trend showed what a fixed 2 gives. It
  flags 17% of fits at 5 fits and 7% at 19, and the depth check warns on 17% of 4-fit selections.
  The cause is that the others' spread, or the slope's uncertainty, is estimated from few fits.
  The owner chose the standard small-sample correction (two-sided 95%, Student's t) for both tests,
  which tends to 2 as the fits grow. Its rules are in items 3 and 5 below.

### Proposed to the owner, who approved them by saying "build"

1. **No ± on any single fit's velocity**, wherever it shows:
   - the dialog's table: headers become **"v (m/ns)"** and **"RDP"**;
   - the Survey panel's fit tooltip: `apex 4.3 ns · 0.109 m/ns`;
   - the Delete fit question: `Delete file37's fit at 6.0 ns (0.128 m/ns)?`;
   - the Profile panel's live readout while clicking, and its "Fit saved: …" line;
   - the CSV, which loses `v_sigma_m_ns` and `rdp_sigma`.

   The stored σ (`StoredFit.v_stderr_m_ns`) is kept. It drives "poorly constrained".
2. **"poorly constrained"** goes in a row's flag when the fit's σ/v > 0.2. That is the threshold
   at which the Profile panel already advises "The velocity is poorly constrained; try points
   spread further along the limbs." One shared constant serves both. It is advice, not a gate: the
   fit stays tickable and counts in every statistic below.
3. **"far from the other fits"** goes in a row's flag when:
   - |v − mean of the others| > k × the others' sample standard deviation, where, for m others,
     k = t(0.975, m − 1) × √(1 + 1/m). That is the 95% prediction interval for one more fit drawn
     like the others. k is 3.56 at 5 fits listed, 3.04 at 6, 2.62 at 8, 2.43 at 10 and 2.17 at 19,
     and tends to 1.96;
   - "the others" are all the other fits the dialog lists, ticked or not, leaving out fits that
     cross a carry or cannot be measured (as the old flag did);
   - at least 5 such fits are listed, because a spread from 2–3 others is too rough.

   Ticking or unticking never changes a flag. In the grid dialog the pool is the grid's fits; in a
   line's dialog, the line's fits.

   On Poverty Point's 19 fits (k = 2.17), only file52's 2.2 ns fit (2.66 SD) is flagged.
   file54's 5.2 ns fit (2.02) and file9's 2.1 ns fit (1.77) are not. Under the first rule, a
   fixed 2, file54's fit was flagged too. file54's own dialog (3 fits) flags nothing.
4. **The average**, over the ticked fits, each counting once:

   | ticked | average line | line under it |
   |---|---|---|
   | 3 or more | `0.124 ± 0.003 m/ns · RDP 5.8 ± 0.3` | `17 fits on 14 lines · apex from 1.5 to 9.2 ns · v from 0.102 to 0.150` |
   | 2 | `0.122 m/ns · RDP 6.0` (no ±) | `2 fits · apex from 4.3 to 6.4 ns · v 0.109 and 0.136` |
   | 1 | `0.128 m/ns · RDP 5.5` | `1 fit · apex 6.0 ns` (as now) |

   - The ± is the standard error of the mean: the sample SD over √n.
   - The RDP ± is 2 · RDP · ± / v (`rdp_sigma`).
   - "on N lines" appears only in the grid dialog, as now.
   - The note under the box, "Weighted by each fit's ±: tighter fits count for more.", becomes
     **"Each fit counts once."**
5. **The depth check** replaces `_DISAGREE_WARNING` and works on the ticked fits:
   - **4 or more ticked:** fit v = a + b·t (apex time) by least squares. Say something only when
     |b| > t(0.975, n − 2) × its standard error (residual SD over √Σ(t − t̄)²), the same 95% level
     as the row flag: 4.30 at 4 fits, 3.18 at 5, 2.78 at 6, 2.45 at 8, 2.11 at 19. Then
     the warning reads, for example, `Velocity rises with apex time, from about 0.104 at 5.0 ns to
     0.131 at 40.0 ns; one number may not suit every depth.` ("falls" for a negative slope; the
     ends are the fitted line at the shallowest and deepest ticked apex.)
   - **2 or 3 ticked:** a plain note, not a warning: `Too few fits to check for a change with
     depth.`
   - **1 ticked, or every ticked apex at one time:** nothing.

   On Poverty Point the slope is 0.8 of its standard error, so nothing shows.
6. **An average applied before this change** keeps its stored velocity and record. Nothing moves
   until the owner applies again. Its note's first line says why the box and the average differ:
   `This velocity is the average of 17 fits (applied 2026-11-14), weighted the old way; these fits
   now average 0.124.`
   - "These fits" means the record's members that are still present and measurable, each at its
     line's current time zero.
   - The clause after the semicolon is left out when that plain mean reads the same as the stored
     velocity at 3 decimals, or when no member is left to average.
   - The per-member "… now gives …" lines below it are unchanged.

## Approaches

- **Chosen: the statistics in `nsgeo-core`**, in a new pure module beside `velocity_source`, with
  the dialog only formatting.
  - The applied record (`VelocitySource.from_fits`, core) must use the same mean the dialog shows.
  - Core is tested without QGIS.
  - The plugin's `disagreeing_fit_ids` (in `ui/velocity_fits.py`) is replaced by a call into core.
- **Rejected: keep the statistics in the plugin** next to `disagreeing_fit_ids`. The record would
  still need the mean in core, so there would be two means that can drift apart.
- **Rejected by the owner:** B (keep each fit's ±, widened by the scatter beyond what it
  predicts); a 3 SD row flag.

## The record

- **A new method `"mean"`** (`METHOD_MEAN`) for every average applied from now on:
  `VelocitySource.from_fits` with 2 or more members gives the plain mean.
  - Its `v_stderr_m_ns` is the standard error from the members' scatter. It is stored even for 2
    members, though the dialog shows a ± only from 3.
  - One member stays `"fit"`, with that fit's own numbers, as now.
- **`"weighted mean"`** stays readable, so old files load unchanged, but is never written again.
- Everything that asks "is this an average?" treats both the same:
  - the dialog's note and Delete fit question;
  - the Profile panel's "line override, average of N fits";
  - `summary()`.

  A property such as `is_average` keeps those three checks from drifting.
- **No field is added or removed, but the file version goes up (my call, the repo's rule).** A
  build without this change refuses `"mean"` (`unknown method`), and the site then fails to load
  with a misleading "invalid velocity source". So a site holding any `"mean"` record saves as a new
  version, `MEAN_RECORD_SCHEMA_VERSION = TRACK_ANCHOR_SCHEMA_VERSION + 1` (7). Older builds then
  refuse it cleanly, saying which version the file declares.
  - It sits at the top of `save_site`'s "highest feature names the version" chain, and it joins
    `READABLE_SCHEMA_VERSIONS`.
  - A site without a `"mean"` record saves exactly as before, so applying nothing new keeps every
    file readable by older builds.
  - PR #301 claims 7 for antenna separation (`ANTENNA_SEP_SCHEMA_VERSION`). Whichever merges second
    renumbers to 8 and chains from the other, as M19's mag version and the track-anchor version
    did.
  - The consequence, for the owner: once an average is applied with this build, main's build can't
    open that site until this merges.

## Constraints

- The core may not use scipy. numpy and `math` are enough.
- 3 decimals for velocity and 1 for RDP, through `nsgeo.velocity_display`, as in the first piece.
- Untouched Apply/OK, picked-fit and applied-average rules from the first piece are unchanged:
  stored values unrounded, an untouched Apply keeps the stored velocity and record exactly.

## Settled after the builder check (my calls)

- **The far-from-others pool leaves out both kinds of fit:** those that cross a carry and those
  that cannot be measured. The old flag left out only carry-crossers, but an unmeasurable fit has
  no current velocity to compare.
- **Initial ticks are unchanged.** With no record, every usable fit is ticked, including any
  flagged "far from the other fits". The flag is advice.
- **Two ticked fits are listed in ascending order** of velocity: `v 0.109 and 0.136`.
- **"Every ticked apex at one time"** is tested by exact equality. The slope then has no standard
  error, and the check says nothing.
- **Statistics, checked against the owner's file:**
  - the row flag uses the mean of the other fits and their sample standard deviation (n − 1);
  - the average's ± is the sample standard deviation over √n;
  - the trend uses the residual standard deviation over n − 2.

  These reproduce every number above: 2.66, 2.02 and 1.77 at the flag; 0.1241 ± 0.0031 and RDP
  5.83 ± 0.29 for the average; a slope 0.79 of its standard error.

## Left to the builder

- **The new core module:** its name and API. For example, `nsgeo.velocity_spread` with a spread
  of values (n, mean, sd, se, min, max), the far-from-others keys, and the apex trend (or `None`).
  Add its rows to the core README.
- **Removal:** whether `weighted_mean` and the dialog's `_cannot_weight` are removed. Remove them
  if nothing else uses them; a plain mean of finite velocities cannot fail.
- **Edge cases:**
  - others with zero spread: flag only a fit that differs from them;
  - two identical ticked fits: a stored σ of 0 is fine.
- **Layout:** where the "too few fits" note sits. It must not look like the warning.
- **The Profile panel's readout:** keep it fixed-width while clicking so it doesn't jitter. Either
  `velocity_fit_text` loses its σ argument or `velocity_text` gains a padded form.
- **The order of flags in a row:** "far from the other fits", then "poorly constrained", then the
  existing carry / cannot-measure / "applied …; now measures …" notes, joined with "; ".
- **Docs:**
  - `docs/guide/getting-started.md` (the velocity paragraph near line 205: no ±, plain average,
    far-from-others, the depth check);
  - module docstrings in `velocity_dialog.py` and `velocity_source.py`;
  - the core README rows for `VelocitySource`, `weighted_mean`, `METHOD_*`, `velocity_fit_text`
    and the new module.
- **Tests:** synthetic hand-computed cases in core (spread, far-from-others at the edge of its 95% threshold and
  with fewer than 5 fits, trend present and absent, fewer than 4), plus the dialog's strings.

## Not in this piece

- A velocity that varies with depth, from a trend the check finds: #187.
- How a single fit's σ is computed (unchanged), and antenna separation (PR #301, which also edits
  `velocity_dialog.py`; whichever merges second resolves the conflict).
- Weighting a grid's average by line, so that a line with 3 fits counts once. Each fit counts
  once.
