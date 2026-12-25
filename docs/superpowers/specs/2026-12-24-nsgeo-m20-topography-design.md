# nsgeo topography (M20) — design

Draw profiles, slices, cuts and the 3-D view in **elevation** (meters above sea level) instead of
depth below a sloping surface. Each trace hangs from the elevation of the ground it was recorded on.
The ground comes from a DEM (digital elevation model: a raster whose values are ground elevations)
already loaded in QGIS, or from the GPS altitude recorded with the lines. It is turned on for a grid
in a new **Elevation** tab of the Edit lines dialog.

Issue #216, milestone M20. Designed with the user, 2026-12-24. Mockup the user approved, with the
changes recorded in §4: the artifact "Edit lines elevation tab mockup", third version.

Three plans follow from this document (§11): **A**, elevation sources, the Elevation tab and
profiles; **B**, slices and the cube; **C**, cuts, the 3-D view, surfaces and exports.

Words used throughout:

- **Trace:** one vertical recording, one column of a profile. **Two-way time:** the time in
  nanoseconds for the pulse to go down and come back, which is what the radar measures.
- **Ground:** the elevation of the ground surface under one trace.
- **Hang:** place a trace vertically so that its zero depth sits at its ground.
- **Before the hang:** the profile as nsgeo draws it today, in time, with the ground flat at the top.

---

## 1. What this is for

In the user's words: *"I'm wanting to design a general tool i can apply from a DEM [...] But the
impetus for doing this now is Sunnyside. I've already seen that topography shapes interpretation
there and we're getting ready to do more work out there in the next few months."*

**The case.** *"Grid 1 has a horseshoe shaped feature in its southern portion and an underlying
surface (planer reflection) in particular that appears sloped without correction."* A trial
correction with public lidar *"suggested that sloped surface was in fact flat"*.

**Why nsgeo misleads here.** Every profile, slice and cut hangs from the ground surface. On a slope
that disguises the shape of anything buried: a level floor reads as a dipping one, and a slice at
one time cuts a level floor at an angle, so it shows as a band sweeping across the grid from slice
to slice. Issue #216 puts it this way: "The slope hid the most important fact about the feature,
and hours of analysis went into shapes that were the hill."

**What success looks like.** The user ticks one box for Grid 1, picks the lidar layer and presses
Apply. The reflector under the horseshoe reads level on the profiles, fills in on one or two
neighboring slices instead of sweeping across many, and is level in cuts and in the 3-D view. They
can do the same for every grid on the site with one more click, and for the next season's
GPS-recorded grids without a DEM.

---

## 2. Goals, non-goals and anti-goals

**Goals**

1. Ground elevation for every trace of a grid, from a DEM layer or from GPS altitude.
2. Profiles, slices, cuts, the 3-D view, surfaces and exports in elevation, turned on by one setting
   per grid. Slices can also be flipped between depth and elevation at any time (decision 15).
3. The user can see which source a grid uses, where the ground is missing or filled, how well two
   sources agree where both exist, and where the slope is too steep for this correction.
4. A project reopens the same whether or not the DEM is loaded.
5. A grid with no elevation source keeps working in depth exactly as today.

**Non-goals** (each is out of this milestone)

- Surveyed points (grid corners, RTK points) as an elevation source. The user: *"Leave it out for
  now."* This narrows #216, which listed them.
- Correcting the sideways lean of the GPS mast on a slope. The user: *"I think our new gps unit does
  lean correction on its own."* This also narrows #216.
- Adjusting a line's height by hand. The first mockup had the column; the user removed it as not
  realistic.
- Migration that follows the topography (§3, slope). The migration design already leaves it out
  (`2026-10-30-nsgeo-migration-design.md`, out of scope).
- Downloading elevation data from nsgeo.
- Magnetometer grids: their readings have no depth.

**Anti-goals** (it would be a failure even if it worked)

- An elevation picture that is wrong without saying so: a stale ground, two vertical datums mixed, a
  DEM in feet read as meters, or a slice painted above the ground.
- Changing what is stored about a pick, a fit or a line's position. Turning the correction off must
  lose nothing.
- Changing any picture, file or number for a grid whose box is not ticked.
- Bumps in the ground that come from noise or from the steps of the raster.

---

## 3. Constraints

- **Elevation is only as good as the velocity.** It is the ground minus the depth, and depth is
  velocity × time / 2. In #216 the level result held for every velocity from 0.06 to 0.08 m/ns, but
  the level itself moves: a reflector at 33 ns moves 1.7 cm for each 0.001 m/ns. So every elevation
  view says which velocity it used.
- **How accurate the inputs must be.** Lehmann and Green (2000, cited in #216) ask for antenna
  positions to about 10% of the wavelength, about 2 cm for a 350 MHz antenna at 0.071 m/ns, and
  velocity to 10–20%. The lidar in the trial matched the survey's RTK points to +3 cm (median of 48).
- **Slope.** Hanging a trace is exact for a level reflector whatever the ground slope, and close for a
  gently dipping one. Lehmann and Green found it adequate below a gradient of about 10% (6°). Above
  that, migration that follows the topography is needed, which nsgeo does not have. So nsgeo warns.
  At Sunnyside the warning will show: on public lidar, Grid 2 averages 11.0%, Grid 8 9.9% and Grid 1
  8.1%.
- **Wheel distance along a slope** is 0.3% too long at an 8% gradient and 1.1% at 15%. It is
  negligible below the warning limit and is not corrected above it.
- **Resolution and noise.** A 1 m DEM cell spans about 100 traces. GPS fixes come once a second, every
  14–62 traces, with one or two centimeters of vertical noise (standard deviation). Between them the
  ground is interpolated and smoothed (§6.4).
- **Memory.** Grid 1's time cube to 60 ns takes 53 MB (5 cm cells, 0.05 ns levels). A second cube in
  elevation would take 90 MB, because it spans the record (2.25 m at 0.0751 m/ns) plus the 1.58 m the
  ground rises and falls under the lines. §7 avoids the second cube.
- **Privacy.** nsgeo makes no network request for elevation: a request for a DEM tile tells a server
  where the site is. No real coordinate goes into a committed test, figure or document.
- **The core has no Qt and no QGIS.** Reading a raster happens in the plugin. The core receives
  plain numbers.
- **QGIS 3.40 to 4.x** (`metadata.txt`).

---

## 4. Decisions taken in brainstorming

These are the user's, 2026-12-24, in the order they were made. Decisions 8 to 13 were proposals the
user accepted or did not correct. Decision 15 came last, after the measurements in §7.

1. **The control is a tab in Edit lines.** *"I think another tab on edit lines maybe with a check box
   to turn the elevation corrections on and off. A drop-down for selecting which raster is the DEM,
   (maybe we could do it directly from the gps if we have it?)"*
2. **The check box is at the very top and greys out the rest of the tab when it is off.** There is no
   manual height adjustment.
3. **An Apply to site button,** *"so we don't have to go select for each grid if there's a lot of
   them"*.
4. **A trace where the DEM has no data takes the closest good elevation, up to a distance.**
5. **The axis reads meters above sea level.** *"I think masl is good."*
6. **GPS altitude is in this milestone,** with the antenna's height as *"an adjustable and optional
   subtraction number"*: *"I think our future scans out there will be gps enabled, so I'd like that."*
7. **Surveyed points and the mast's downhill lean are out** (§2).
8. **One setting per grid.** Every line on a grid reads elevation together, and its profiles, slices,
   cuts and 3-D view switch together. (Decision 15 later gave the slices a switch of their own.)
9. **Apply to site** copies the check box, the raster, the fill distance and the antenna height to
   every grid. It leaves a grid the raster does not cover as it was, and names it. Like everything
   in Edit lines, it takes effect on Apply or OK. The button sits beside the check box and stays
   usable when the box is off, so it can also turn the whole site off.
10. **The fill distance starts at 2 m.** Beyond it a trace is left out of the elevation view. The
    line's note says how many traces and where, whether filled or left out.
11. **With GPS altitude chosen,** a box reads "GPS antenna height above the ground (m)". It is
    optional and blank means 0. Each trace's ground is the GPS altitude minus that height.
12. **Picks stay stored as times** and are only drawn at elevation. Each trace's ground is read again
    whenever its placement changes on the other tabs.
13. **In elevation a slice is a level surface.** On a slope the shallow slices are partly empty. That
    is expected, not missing data.
14. **Approach A** (§5). *"Go with A."*
15. **Slices flip between depth and elevation on the Map panel.** *"Let's build it to allow flipping
    between them on the map panel."* One switch on the Slices page covers one grid and the whole site.
    The Elevation tab's check box decides which grids can show elevation (§7.4).

From #216, standing as decided scope: the velocity is used and stated; vertical datums are never
mixed silently; the ground is interpolated and smoothed without inventing bumps; a grid with no
source keeps working in depth; no network fetch, with a help page on adding a DEM such as USGS 3DEP;
a warning per grid where the slope passes a 10% gradient, measured from the same source and showing
where; and velocity fits and the hyperbola tracer read the profile before the hang.

---

## 5. Approaches considered

- **A. Store the ground with each line. Chosen.** On Apply, nsgeo reads the ground under every
  trace, smooths it and stores it with the line in the project file, the way the file already keeps
  every GPS fix. Every view turns time into elevation from that stored ground.
  - *For:* a project reopens identically even if the DEM has moved or is not loaded; the core gets
    plain numbers; the fits and the tracer keep reading the uncorrected profile.
  - *Against:* a DEM edited later is not noticed until the tab is opened. When the user chose A, a
    second cost was expected: a slice cube in elevation, rebuilt whenever the velocity changes. A
    measurement on Grid 1 afterward showed that no such cube is needed (§7.1).
- **B. Read the raster whenever a view draws.** It always matches the layer. But the DEM must be
  loaded every time, and a project opened without it quietly loses its elevation view.
- **C. A processing step that writes shifted copies of the traces.** It changes the views least. But
  the control would sit in the Processing panel instead of Edit lines, the fits and the tracer would
  need a second, unshifted copy, turning it off would mean processing again, and padding every trace
  by the site's relief costs memory.

---

## 6. Part A: the ground, the tab and profiles

### 6.1 What is stored

- **On the grid** (`nsgeo/geometry/grid.py`): an optional elevation setting. It holds whether the
  correction is on, the source (a raster, or GPS altitude), the raster's name and file path, the fill
  distance, and the antenna height. A grid that never had one has none.
- **On the line** (`nsgeo/model/survey.py`): an optional ground record. It holds the ground at every
  original trace number, with no value where the trace has none; which traces were filled; which
  source it came from; and enough about the trace positions it was read at to tell later whether the
  line has moved since. It is not part of the placement, so `SiteSession.edit_lines`'s check that a
  placement is still the one the table saw is unaffected.
- **Compact on disk** *(writer's call)*. A survey has a few hundred thousand traces, and
  `save_site` writes with `indent=2`, which puts every number on its own line. The ground is smooth,
  so the file keeps only the traces needed to rebuild it to within 1 mm by straight lines between
  them. The value used in memory is always the one rebuilt from that stored form, also right after
  Apply, so a reopened project is identical rather than nearly so.
- **A new schema version,** following the pattern in `nsgeo/project.py`: a site with any elevation
  setting saves as the next free number (9 today, after `ANTENNA_SEP_SCHEMA_VERSION` 8), so an older
  build refuses the file instead of dropping the ground on its next save. Any other site saves
  exactly as before.
- **Turning the box off keeps** the setting and the ground *(writer's call)*, so turning it on again
  does not need the DEM.

### 6.2 Reading a raster

- **Which layers are listed** *(writer's call)*. "Ground from" lists the QGIS project's raster layers
  with one band, read from a file on this machine. nsgeo's own slice, mag and export layers are left
  out. A layer served over a network (WMS, WCS, a web address) is listed but cannot be chosen, with
  "save it as a file first", because reading it would send the site's location to its server.
- **Position.** Each trace is sampled at its placed position (`Line.trace_coords`, which already
  includes scale, line start and destagger), converted from the grid's CRS to the raster's.
- **Between cell centers** the value is bilinear (a weighted blend of the four nearest cells). Taking
  the nearest cell would put a step every 1 m into every line.
- **No data.** A trace whose own cell has no data takes the nearest good cell within the fill
  distance, or no ground beyond it (decision 10).
- **The vertical unit is shown and can be changed** *(writer's call)*. A box, "Heights are in", offers
  meters, US survey feet and feet. It starts at what the raster states (its vertical CRS or its band's
  unit), or at meters with "unit not stated". Feet are converted to meters. The choice is stored with
  the grid's setting, and Apply to site copies it with the raster.
- **A stated unit can be wrong.** The USGS 1 m DEM that covers Sunnyside labels its band "US survey
  foot", while its published metadata and its values are in meters. Converting it would put Grid 1 near
  50 m instead of 166 m, and would shrink its slope to a third. QGIS sees only the label. So whenever
  the raster states feet, the tab shows the grid's median ground both ways: "Read as US survey feet:
  50.7 m. Read as meters: 166.2 m."
- **Datum** *(writer's call)*. The vertical datum, the zero that heights are measured from, is shown when
  the layer states it ("NAVD88") and otherwise reads "datum not stated". nsgeo does not convert between
  datums.

### 6.3 Reading GPS altitude

- **What the file holds.** `TrackFix.alt_m` (`nsgeo/geometry/track.py`) is the altitude field of the
  GGA sentence (`nsgeo/io/dzg.py`, `_fix`, field 9) and `geoid_m` is its geoid separation (field 11).
  In the GGA format the altitude is already height above mean sea level by the receiver's own geoid
  model, and the separation has already been taken out. #216 describes it as height above the
  ellipsoid with the separation beside it; that is the sum of the two fields. **So the ground is
  `alt_m` minus the antenna height, and `geoid_m` is never added or subtracted.**
- **When it is offered.** "GPS altitude" is a choice when at least one line on the grid has two or
  more RTK-fixed fixes (quality 4) with an altitude. Otherwise it is listed, greyed, with the reason.
  Only RTK-fixed altitudes are used *(writer's call)*, because other fixes can be wrong by meters
  vertically.
- **Along a line** the altitude is interpolated between fixes by distance walked and read at each
  trace's placed distance, destagger included, because ground belongs to a place, not to a trace
  number.
- **A trace with no altitude of its own** *(writer's call)*, past the ends of the fixes, on a line that
  lost its RTK, or on a tape line in the same grid, takes the nearest ground among the grid's GPS
  lines within the fill distance: the same rule as for a raster.
  A gap between RTK fixes is not bridged from its own line: a trace between its line's first and last
  RTK fixes, but farther than the fill distance from every one, takes ground only from the grid's
  other GPS lines.

### 6.4 Smoothing

At each trace, fit a straight line to the ground on either side along the line, weighted toward the
trace, and take its value there *(writer's call)*. The fit reaches 1 m either side for a raster and
2 m for GPS altitude, which is noisier. Fitting a line rather than averaging keeps a steady slope
exact, right up to the ends. The two reaches are constants in the core, not settings.

The reach is a trade: a longer one removes more noise and rounds off more of the real ground. These
figures come from a simulation of the rule on 15.5 m lines, and the build must meet them:

- **A steady slope** sampled through a 1 m raster comes back to within 1 mm.
- **GPS noise:** with fixes 0.6 m apart (the widest usual spacing) and independent errors of 2 cm
  (standard deviation), the smoothed ground is off by about 1 cm (standard deviation). With errors of
  1 cm it is off by about 0.5 cm. Reaching only 1 m gives 1.3 cm and 0.6 cm.
- **A sudden 10% change of slope** is rounded off by at most 2 cm for a raster and 3.5 cm for GPS.

No reach removes an error that drifts slowly or shifts a whole line, as RTK errors can. The line table
and the comparison between sources (§6.5) are where that shows.

### 6.5 The Elevation tab

As the approved mockup, after the dialog's existing tabs. The mockup shows two; a grid with GPS lines
has a third, "GPS lines" (`EditLinesDialog`, `TAB_TITLES`), and Elevation comes after it.

```
┌ Alignment ┬ Fix placement ┬ Elevation ┐
│ [x] Correct Grid1 for elevation                      [ Apply to site ]
│ ───────────────────────────────────────────────────────────────────────
│ Ground from      [ Sunnyside lidar DEM (1 m)      v ]
│ Heights are in   [ meters v ]      Fill gaps up to  [ 2.0 ] m
│ Depth to elevation uses Grid1's velocity, 0.0751 m/ns.  Datum: NAVD88.
│
│ Label  Dir  Length  Ground low  Ground high  Rise   Note
│ L01    N    15.50   ...         ...          ...
│ L06    S    15.50   ...                             No DEM under 3 traces at
│                                                     14.8–15.5 m: nearest used
│ ┌ Ground along L01 ─────────────┐
│ │        a sketch of the ground │
│ └───────────────────────────────┘
│ Slope passes 10% on L33–L40, 2–6 m along (steepest 15%).
└────────────────────────────────────────────  [Apply] [OK] [Cancel]
```

"Heights are in" is new since the mockup (§6.2). The names and numbers above are examples.

- **The table** is the dialog's one table with this tab's columns (`TAB_COLUMNS`): Label, Dir, Length,
  Ground low, Ground high, Rise along the line, Note.
- **It shows the ground before it is written.** Choosing a source fills the columns at once, for the
  placements as they stand in the table, including changes on other tabs not yet applied. Nothing is
  stored until Apply or OK.
- **When the raster and the stored ground differ** by more than 1 mm on opening the tab, the
  difference counts as a pending change: the tab gets its dot, and the status line says how many lines
  would change *(writer's call)*. That is how an edited DEM, or a layer that was missing, is taken up.
- **When the chosen raster is not in the QGIS project,** the drop-down keeps its name with "(not
  loaded)", the table shows the stored ground, and the box can still be turned on and off.
- **The velocity line** names the velocity and where it came from. When the grid has none of its own
  and its first line's header supplies it (`SiteSession.grid_depth_velocity`), the line says so and
  suggests setting one. When there is none at all, the box cannot be ticked and says why.
- **Agreement between sources.** When a grid has both a raster chosen or choosable and GPS altitude,
  the tab gives the median difference and spread: "GPS altitude reads 0.03 m above this raster
  (half the traces within 0.02 m)". Over 0.25 m it is shown as a warning that names the usual
  causes: another vertical datum, a missing antenna height, or a raster in feet *(writer's call for
  the number)*. It compares against the last raster chosen on the grid.
- **Apply to site** copies the tab as it stands when pressed. Changing the tab afterwards cancels the
  pending copy and the status line says to press it again *(writer's call; the mockup does this for
  the check box)*. A grid is "not covered" when no trace on it gets a ground. A grid where only some do
  gets the setting, and its notes say which traces are out. Magnetometer grids are skipped. A grid
  with no lines yet takes the setting.
  - *Turning the site on* replaces each covered grid's own source, unit, fill distance and antenna
    height, as decision 9 says. The status line names the grids whose source would change, for example
    from GPS altitude to the raster, before Apply *(writer's call)*. With GPS altitude chosen, the
    grids "not covered" are those without usable GPS altitude (§6.3).
  - *Turning the site off* reaches every grid, covered or not, as the mockup shows ("off on all 12
    grids"). It changes only the check box: each grid keeps its own source, settings and ground, so
    nothing is lost *(writer's call)*.
- **Cancel** after an Apply puts back every grid's setting and ground as they were when the dialog
  opened, on every grid the Apply reached, as it does for placements today
  (`EditLinesDialog._put_back`). A grid whose elevation was changed elsewhere in the meantime is
  skipped and named.
- **The slope warning** measures the ground's gradient in both directions, along and between the lines,
  over about 3 m so that noise is not read as slope *(writer's call for the 3 m)*. It uses only
  directions in which the nearby ground's points spread by at least 0.1 m RMS (root mean square), so a
  line with no neighbor nearby gives the slope along it, not across it. The tab says where it
  passes 10%, each affected line's note gives its stretch, and Apply repeats it once on the message bar.
- **A magnetometer grid** has no tabs (`self.tabs.hide()` for `_mag`) and gets none.

### 6.6 When a line moves

Placement can change on the other tabs, and also through Edit grid…, Move to grid, Set destagger…,
Not a carry, and adding lines to a grid whose box is on. In every case the ground is read again in the
same step as the change, for the lines that moved.

**When the raster is not loaded at that moment** *(writer's call)*, the ground stored for a moved line
no longer belongs to it. Those lines are left out of the elevation view, their notes say "moved since
its ground was read", and the message bar names the raster to load. Opening the Elevation tab with the
raster loaded reads them again. Drawing them with the old ground would be a wrong picture that looks
right. GPS altitude never has this problem, since the fixes are in the project.

### 6.7 Profiles

- **The picture.** With the box on, each trace is drawn from its ground downward, at
  elevation = ground − `VelocityModel.depth_at(time)`, using the velocity the profile already uses
  (`SiteSession.resolved_velocity`: the line's own if it has one, otherwise the grid's). A layered
  velocity works without extra code, because `depth_at` already takes one (#187 adds the way to fit
  one). The ground is drawn as a line. Above the ground, below the record, and at traces with no
  ground, the profile shows its no-data hatch.
- **Time zero.** Depth 0 is time 0 on the clock the profile shows today, with or without a Time zero
  step.
- **The axes** *(writer's call beyond decision 5)*. Both read meters above sea level, "m a.s.l.". Time,
  sample number and depth no longer have one height across the picture, so the axis menu does not offer
  them; the hover read-out gives all of them for the trace under the pointer, plus the elevation.
- **Everything drawn on a profile follows the trace it belongs to:** picks, saved fit curves, the
  cursor. A click gives a trace and an elevation, which is turned back into a time before anything is
  stored, so a pick made in elevation is the same record as one made in time.
- **The slice band** shows where the slice on the map cuts this profile, whichever way each is drawn
  *(writer's call)*. On a profile in elevation, an elevation slice is one level band and a depth slice is
  a band that follows the ground. On a profile before the hang it is the other way round.
- **Tools that work in time show the profile before the hang** *(writer's call)*. While Velocity,
  Trim traces or Spectrum is on, or while the gain strip or a time handle (the time cutoff, Time
  zero's first row) shows, the profile is drawn as today, with a caption saying so, and returns to
  the same elevation window afterwards. This is what keeps fits and the tracer reading the profile
  before the hang (after it, every hyperbola is skewed), and the gain strip shares one time axis with
  the whole picture (`ui/gain_strip.py`), which a hung profile does not have.
- **The brightness scale** *(writer's call)* is measured on the profile before the hang, so ticking the
  box changes no color.
- **Holding the window.** A vertical window held from line to line on a ruler is held in elevation,
  separately from the one held in time.
- **Lines on no grid** (GPS lines imported before M17b) have no setting and stay as they are.
- **Picks in the GeoPackage** gain a derived `elevation_m` beside `depth_m`, empty where there is no
  ground, kept up by the same `SiteLayers.follow_lines` *(writer's call)*. The map, the 3-D view and
  exports read it. `time_ns` stays the record.

---

## 7. Part B: slices and the cube

**Where the figures come from.** They were measured on 2026-12-24 in a throwaway test on a copy of
Sunnyside's real lines, with a public 1 m lidar DEM as the ground. Accuracy was checked on Grid 1 only,
at 5 cm cells, with squared amplitude and minimum curvature. "Off by" is the typical difference divided
by the slice's own spread (standard deviation).

### 7.1 Elevation slices are read out of the time cube

**There is no elevation cube** *(writer's call, for one grid as well as Whole site)*. The cube stays in
two-way time. For an elevation slice, each cell reads the levels that lie at that elevation below its
own ground: the time at a level is the time at depth (ground − level). `VelocityModel` has `depth_at`
and needs its inverse. A cell's ground is the average ground of the traces in it.

- **Accuracy.** At the default 5 ns thickness the slice is 0.4–1.0% off one binned with every trace at
  its own ground. At 1 ns it is 0.7–2.4% off. For scale, choosing kriging instead of minimum curvature
  changes the same slice by about 10%.
- **Speed.** A 5 ns slice of Grid 1 takes 6–8 ms to read. The whole redraw takes 19–22 ms, against about
  23 ms for today's time slice.
- **Switching** between depth and elevation is only a redraw, and so is a velocity change.
- **It depends on the cell being small.** Traces that share a 5 cm cell differ in ground by at most 7 mm
  on Grid 1. The default cell is 10 cm (`DEFAULT_CELL_M`), which was not tested. Part B measures it
  there, and at the largest cell the panel allows, before relying on this.

**The axis.** `ZAxis` (`nsgeo/slices/frame.py`) is two-way time, and its docstring reserves room for an
elevation axis. A second axis gives levels in elevation, evenly spaced, highest first. It serves
positions, labels and bands; no array is stored on it.

- **Range:** from the highest ground on the grid down to the lowest ground minus the deepest recorded
  depth in the panel's z0–z1 window.
- **Spacing** *(writer's call)*: z0, z1 and dz stay in the Slices panel in nanoseconds, since they say
  how much of the record to use. The level spacing in meters is dz × the slowest layer's velocity / 2,
  so no layer loses detail.
- **Position, Thickness and Step** are in meters. The readout is the band's elevations,
  "164.95–165.05 m a.s.l.", from the levels actually averaged, as `window_label` does for time.
- **Velocity:** the grid's own for every trace (`SiteSession.grid_depth_velocity`), as slice depths use
  now. A layered velocity takes 20–24 ms a slice with untuned code, so it needs tuning once #187 lands.

**Traces with no ground** *(writer's call)* stay in the time cube, so depth slices do not change. They
do not count toward a cell's ground. A cell where no trace has a ground is blank in elevation.

### 7.2 The edge of the data, and filling between lines

In elevation a cell has data only between its ground and the end of its record. With 5 ns bands, only 8
of Grid 1's 39 slices have data in every cell. Today's interpolation weights are made once per grid for
one pattern of cells, and making new ones for every slice (0.1–0.36 s) would be too slow to drag. So,
in this order *(writer's call)*:

1. **A cell on a line** averages only the band's levels that are inside its record. When less than half
   the band is inside, the cell is passed to the fill as **no data** (NaN).
2. **The fill** works around those cells. Both kinds of plan already do: `CurvaturePlan.solve`
   (`curvature.py`) makes a new plan without them, and `FillWeights` (`interpolate.py`) spreads the
   weight over the neighbors that remain.
3. **After the fill and the smoothing,** the slice is **blanked** wherever less than half the band lies
   between the ground and the end of the record at that place. Between lines the ground is
   interpolated from the traces' ground.

- **Minimum curvature** is 0.2–0.9% off weights made fresh for each slice, for about 50 ms more per
  solve. The solve already runs in the background once the slider rests.
- **Kriging and IDW** keep today's weights while the slider moves. That was measured for kriging, at
  1.8–7.1% off. When one of them is the chosen method and not only the preview, its weights are made
  fresh once the slider rests, about 0.3 s on Grid 1.
- **Not chosen:** continuing each trace past its ends, filling, then blanking. It costs nothing extra
  but is 3–13% off over the picture and 21–76% off within 0.25 m of the edge.

The builder may use another mechanism that gives the same slices at the same speed.

### 7.3 What is held in memory, and when it is rebuilt

- **Resident or streamed.** Today nsgeo reads slices straight from the lines, without a cube, when that
  is quick enough (`choose_residency`, `slices_plan.py`). It does so for all 8 Sunnyside grids that could
  be read. In elevation, a grid holds its time cube when it fits the memory budget, and otherwise reads
  the elevation slice from the lines (21–23 ms on Grid 1) *(writer's call)*. Both must give the same
  slice, as `stream_slice` and `build_cube` do today.
- **Cost:** 53 MB for Grid 1's cube and about 1 MB for its ground. For all of Sunnyside the time cubes
  come to about 277 MB (231 MB for the 8 grids, the rest estimated).
- **In Whole site the budget is checked against the sum of the grids** *(writer's call)*. Today each
  grid's engine checks only itself, and more grids will now hold a cube.
- **A change of velocity** relabels and redraws, as today (`SliceEngine._relabel_cube_for_velocity`).
- **A change of ground, or of the setting,** works out the ground per cell again (about 5 ms) and
  redraws. A change of placement rebuilds the cube, as today (`SliceEngine._on_lines_changed`).
- **`estimate_memory` and `level_limit_problem`** do not count the relief, since no array spans it.

### 7.4 The switch between depth and elevation

The Slices page of the nsgeo Map panel (`ui/slices_dock.py`, shown by `ui/map_dock.py`) gains a switch
beside its This grid / Whole site buttons:

```
[ This grid | Whole site ]      [ Depth below ground | Elevation ]
```

It flips whatever the page shows. The time cube serves both, so a flip is a redraw. **Depth below
ground** is today's view, unchanged. The rest of this section is the *writer's call*, item by item:

- **When elevation is available.** On This grid, the switch is greyed on a grid that cannot show
  elevation, and the slice is in depth. A note says why: "Grid5 is not corrected for elevation. Turn it
  on in Edit lines, Elevation tab." On Whole site it is greyed only when no grid on the site can.
- **One choice for the page,** shared by This grid and Whole site and remembered in the project. A
  greyed switch does not change it, so passing through an unticked grid and back returns to elevation.
- **What it opens in.** A site opens in the remembered choice, and in depth when there is none.
- **Ticking a grid's box** and applying turns the switch to Elevation, so that one tick still puts
  profiles, slices and cuts in elevation together (decision 8). From then on the user flips it freely.
  Flipping it never changes a check box, a profile or a cut.
- **A flip keeps the place.** The slice at 1 m below ground becomes the elevation 1 m below the median
  ground of the grids shown, and Thickness and Step convert with the velocity (the median one, when
  grids differ). Flipping back without moving returns exactly to the same slice.

**Considered.** A control in Whole site alone, letting the check box and Apply to site do the
flipping, and keeping Whole site in depth only. The user chose the switch on the panel.

### 7.5 Whole site in elevation

Whole site joins the grids on one time axis today (`site_axis`, `window_on`), so one slice is one time
below each grid's own ground. In elevation one slice is one level across the site, on one elevation
axis from the highest ground on any grid that takes part to the lowest end of record.

- **Which grids take part** *(writer's call)*: those whose box is ticked. A grid that is not ticked, or
  has no record at that level, is blank, and the grid list names it and says which reason applies.
- **What to expect at Sunnyside.** The twelve grids span 2.85 m of ground against 2.25 m of record.
  Going down from the highest ground in 0.5 m steps, the number of grids with some record at that
  elevation is 1, 7, 10, 10, 10, 12, 10, 7, 5, 4, 2. Elevation is most useful in the middle of the
  range, and depth near the surface.
- **Datums.** Grids whose ground comes from different sources may be on different datums. The panel
  names the sources when there is more than one: "Heights come from 2 sources and may not line up".

---

## 8. Part C: cuts, the 3-D view, surfaces and exports

### 8.1 Cuts

Both kinds of section follow the grid's check box, as profiles do, and not the switch on the Slices
page (`cut_sections.py`) *(writer's call)*.

- **From the lines** (`nsgeo/slices/lines_section.py`): the shared gain is still worked out against
  time, then each column hangs from its own line's ground at the crossing. Columns are blended along
  the cut at equal elevation.
- **From the slice cube:** the section reads the time cube level by level, as elevation slices do
  (§7.1), with the same no-data rule (§7.2). Minimum curvature solves one level at a time and there are
  more levels: about 221 s against 121 s today for a 12 m diagonal cut on Grid 1 (estimated from a
  sample of levels).
- **The ground** along the cut is drawn, interpolated between lines as in §7.2.
- **Cut picks** keep a distance and a time (`Picks.add_cut_pick`). A click in elevation is turned
  into a time through the ground at that point of the cut.

### 8.2 Surfaces

**Surfaces are built before the hang, as today, and hung afterward** *(writer's call)*: a surface's
elevation at a cell is the ground there minus its depth. So a built surface does not go stale when the
box is ticked or the ground changes, and the strength test stays right. That test divides by a trend
with depth (`nsgeo/slices/volume.py`), which follows how far the pulse has traveled through soil, not
elevation. Surface layers on the map gain an elevation dataset beside the depth one. Between lines a
surface differs a little from elevation slices, for the reason given for ParaView in §8.4.

### 8.3 The 3-D view

The 3-D scene design's decision 8 put "ground at 0" in one place for this milestone: `stretched_z` in
`scene3d_plan.py`. With the box on, a point's height is (elevation − the grid's highest ground) ×
stretch *(writer's call)*. Measuring from the highest ground keeps the vertical stretch from multiplying
165 m. True elevation is an attribute, beside true depth. The window title says "elevation" and names
the reference: "0 = 166.20 m a.s.l.". Surface meshes are written with depth as their height, so they
need hung copies.

### 8.4 Exports

- **GeoTIFF, This grid and Whole site:** the file follows the switch on the Slices page: what is on the
  map is what is written *(writer's call)*. In depth it is today's file, unchanged. In elevation, band
  descriptions, the tags and the unit give elevations. The whole-site file's `NSGEO_SITE_Z_UNIT`,
  always `ns` today, becomes `m`, with a new tag naming each grid's ground source and datum. Grids that
  are not ticked are listed in the existing `NSGEO_SITE_LEFT_OUT` tag. Bands still step through QGIS's
  Temporal Controller from the top down; the times are only for navigation, as today.
- **Save cube (`.npz`)** *(writer's call)*: the file stays a time cube. When the grid's box is ticked it
  also carries the ground per cell and the velocity used, so another program can place it in elevation.
  Such a file saves as store version 3, because the reader refuses a file with arrays it does not know
  (`_read_blocks`, `nsgeo/slices/store.py`), and a new number gives an older build a clear reason. Any
  other cube still saves as version 2.
- **Restoring a saved cube** never changes the box or the switch. It brings back the lines, preset and
  resolution and shows them in whichever view the switch is on.
- **ParaView:** for a grid whose box is ticked, the volume, surfaces, picks and line walls are hung at
  write time, each with both true depth and true elevation. **The volume will not match QGIS's elevation
  slices exactly between lines.** It is filled in time and then hung, so gaps are bridged at equal depth
  instead of equal elevation. On a 5 ns slice of Grid 1 the two differ by about 8% (part of that is the
  test, which averaged every fifth level). The export's notes and the help page say so. Filling in
  elevation instead would take about 16 s against 9 s, and is not done *(writer's call)*.

---

## 9. The help page

`docs/guide/` gains a page on adding a DEM: finding one (USGS 3DEP for the United States), downloading
it in a browser, adding it to QGIS, checking its units and vertical datum, and choosing it in the
Elevation tab. It warns that a USGS file can be labeled in feet while its values are meters (§6.2). It
says why nsgeo does not download it: the request would give away the site's location.

---

## 10. Starting state (main at `45d0d338`, 2026-12-19)

- **Altitude is stored and nothing reads it.** `TrackFix.alt_m` and `geoid_m` are written to and read
  from the project file (`project.py`, `_fix_to_row`, `_fix_from_row`). The GPS lines spec kept them
  for this (§7, §12).
- **Time becomes depth in one function,** `VelocityModel.depth_at`, called by the profile
  (`ui/profile_view.py`), slices (`slices/display.py`, `window_depths_m`), picks
  (`session_parts/picks.py`), the prepared volume (`slices/volume.py`) and the ParaView export.
- **The profile's vertical axis is linear in time.** `ViewTransform` (`ui/view_transform.py`) maps one
  time window to the height of the widget, and one cached image is drawn through it. Either vertical
  axis can read ns, samples or meters of depth (`AXIS_UNITS`).
- **The cube's vertical axis is time** (`ZAxis`), and `plan_line` (`slices/binning.py`) refuses a line
  whose record does not cover the whole axis.
- **Edit lines** has one dialog per grid (`plugin_parts/line_edits_flow.py`), a tab per job, and writes
  as one step through `SiteSession.edit_lines`. Apply keeps it open; Cancel puts back. The wording of
  what each control reaches lives in `edit_lines_panel.py`.
- **Cuts** come from the lines by default, or from the slice cube (`cut_sections.py`).
- **Rooms reserved for this:** the slices spec §5.2 (an elevation axis, "designed for and not built"),
  the cut spec's decision 10, the 3-D scene spec's decision 8, and the GPS lines spec §7 and §12.

---

## 11. Milestones

Each part gets its own plan, build and walkthrough on a new QGIS profile.

- **Part A** (§6, §9): the ground and its two sources, the project file, the Elevation tab with Apply to
  site, the slope warning, profiles and picks in elevation, and the help page. Useful alone: the
  Sunnyside reflector reads level on profiles. Until Part B, slices of a grid whose box is on keep
  reading depth and the Slices panel says so. The same holds for cuts and the 3-D view until Part C.
- **Part B** (§7): the elevation axis, elevation slices read from the time cube, the edge of the data,
  the switch on the Slices page, positions in meters, Whole site.
- **Part C** (§8): cuts, the 3-D view, surfaces and exports.

---

## 12. Acceptance: Grid 1's level reflector

**#216's grid is Sunnyside Grid 1.** #216 does not name its grid, so this was checked against a copy of
the Sunnyside site and the public 1 m lidar DEM:

- **The reflector is at #216's elevation.** Grid 1 has a picked surface named "bottom" under the
  horseshoe, 84 picks over 5 × 7 m in the south of the grid. Hung from the lidar ground, their median
  elevation is 164.99 m at Grid 1's velocity of 0.0751 m/ns, and 165.06 m at 0.071. #216 gives 165.02 m.
- **It is nearly level along the lines.** A plane fitted through the picks gets deeper by 6.3 cm per
  meter northward. In elevation it rises 1.4 cm per meter. The ground above it rises 7.7.
- **The survey matches.** Grid 1 is 20 × 15.5 m with 40 lines 0.5 m apart, recorded with an HS350 at
  0.2165 ns per sample; #216 and #214 describe a 15.5 m line, 0.5 m spacing and that antenna and
  sampling. The site has 12 grids, so 48 corners; #216 compared the lidar with 48 RTK points.

**Velocity.** Grid 1's saved velocity is 0.0751 m/ns, from one fitted hyperbola (± 0.0052). #214 and the
M16 design used 0.071. The test uses the saved one.

**The test,** with the lidar DEM read in meters and Grid 1's saved velocity. The figures above came from
the DEM without §6.4's smoothing, so expect small differences:

1. **Profiles (A):** a plane fitted through all the "bottom" picks tilts less than 2 cm per meter along
   the lines in elevation, against about 6 before the hang. Judge the whole surface, not single lines:
   the picks on one line can tilt by 10 cm per meter either way.
2. **Level:** the median elevation of those picks is within 10 cm of #216's 165.02 m. #216 also found
   80% of its reflector within ±6 cm. These picks give 57% (25% before the hang), and #216 does not say
   which points it measured, so record that share but do not require 80%.
3. **Slices (B):** the reflector fills in on neighboring elevation slices over its 5 × 6 m, where time
   slices show a band moving across the grid.
4. **Cuts and 3-D (C):** a cut across the horseshoe shows the reflector level beneath it, and the
   built surface is level in the 3-D view.
5. **Off again:** unticking the box gives today's pictures back exactly, with every pick unchanged.

---

## 13. Testing

- **Core:** synthetic ground, no real coordinates. A level reflector under a sloping plane, and under a
  curved ground, comes out level in a profile, a slice and a section. Smoothing meets §6.4. Time to
  elevation and back returns the same time, for a constant and a layered velocity.
- **Unticked means unchanged:** an existing site saves the same bytes, and its slices, sections and
  exports are bit-identical.
- **Reopening:** a project saved with a DEM and reopened without it draws the same pictures.
- **Elevation slices** match slices binned with every trace at its own ground, at 5 cm and 10 cm cells
  and at the largest cell the panel allows. Resident and streamed agree. A velocity change matches a
  build from scratch. Cells outside the record do not affect the fill.
- **The switch:** flipping back and forth returns the same slice; it is greyed on an unticked grid and
  the choice survives a visit there, a save and a reopen; no flip changes a check box or a profile.
- **Rasters:** small ones written by the tests: a tilted plane, holes at an edge and in the middle,
  another CRS, feet, no stated unit, and a band labeled feet that holds meters.
- **GPS altitude:** synthetic GPS logs with the format of the real ones, a known antenna height, a
  dropout, and a destagger on sloping ground.
- **Moving a line** by every route in §6.6, with and without the raster loaded.
- **Real data:** no test may need the Sunnyside files; the walkthrough does §12 by hand.

---

## 14. Out of scope

Beyond §2's non-goals: correcting wheel distance for slope; converting between vertical datums;
reading elevations carried in other radar formats (the RadExplorer statics the radar formats spec
mentions); drawing the ground surface itself in the 3-D view.

---

## 15. Left to the builder

- The classes and names for the elevation axis, the ground record and the raster reader, and how the
  session is given a reader without the core or the session importing QGIS raster classes needlessly.
- How the hung profile is drawn: one resampled image, or columns drawn one by one.
- How the ground is interpolated between lines (§7.2), as long as it passes through the traces' ground.
- How the 10% stretches are grouped into the wording of the notes, and all other wording not quoted here.
- Whether the read under many lines needs a wait cursor or a background task.
