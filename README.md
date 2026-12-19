# nsgeo

Near-surface geophysics: survey processing, analysis, and visualisation.

nsgeo processes GPR surveys inside QGIS, so each profile is seen and worked on in
its map context. It is built as an independent core library with a thin QGIS
plugin on top. Today it reads GSSI DZT, Sensors & Software DT1 and MALÅ `.rd3`/`.rd7` files, and SEG-Y
exported by RadExplorer. The core
is laid out so that more radar formats, and other instruments such as
magnetometry, conductivity and resistivity, can be added later without touching
the plugin.

> **Status: 0.5.0, experimental.** The QGIS plugin imports GPR files into grids
> placed on the map or along the GPS track they were walked, lets you fix, fit
> and destagger a line's placement after import, links the map and the profile
> both ways, processes and migrates profiles, shows a vertical section along any
> line you draw (a cut), records picks that stay on their line, measures
> velocities from diffraction hyperbolas, builds time and depth slices for one
> grid or the whole site, and builds surfaces from picks for QGIS's 3-D view and
> ParaView. It also maps Bartington Grad601 magnetometer grids beside the radar.
> It installs from a single zip on QGIS 3.40–3.44 and QGIS 4.x, and each release's
> zip is checked by installing it into QGIS 3.40, 3.44 and 4.2. macOS is
> untested, and the [getting-started guide](docs/guide/getting-started.md) lists
> the known issues.

## Install

1. Download `nsgeo_qgis-<version>.zip` from the
   [Releases page](https://github.com/JamesZDonline/nsgeo/releases), not the
   *Source code* downloads, which will not install. Do not unzip it.
2. In QGIS, choose **Plugins → Manage and Install Plugins… → Install from ZIP**,
   choose the zip, and click **Install Plugin**. Click **Yes** at QGIS's security
   warning, which it shows for any plugin installed from a zip.
3. Restart QGIS.

Nothing else needs installing. The
[getting-started guide](docs/guide/getting-started.md) covers installing,
upgrading, a first session from DZT files to slices, where your data lives, and
the known issues.

## What it does

- **Sites, grids and lines.** Grids are placed from corners typed, picked on the
  map or read from a polygon. Tape lines can also come first: Add data ▸ GPR
  lists each file's length, and **New GPR grid…** opens the grid dialog sized
  from them. A new grid left without corners sits in the middle of the map view
  until Edit grid… places it. Then import radar files into a grid: GSSI DZT,
  single- or multi-channel, with their DZX marks, Sensors & Software DT1,
  MALÅ `.rd3`/`.rd7` and RadExplorer SEG-Y. Depths use a line's own
  velocity, else its grid's, else the dielectric in the file header. After import, a line's label, offset, direction,
  start and grid can be edited, one line at a time or several together, and
  lines can be moved to another grid. A line can be stretched or compressed so
  its ends sit on the grid's edges, and destaggered along its direction of
  travel, by an amount typed or measured from the data.
- **GPS lines.** Lines walked with RTK GPS (a GSSI `.DZG` beside the DZT) are
  placed along their track, on their own or in a grid fitted around them; the
  GPS logs of the other formats place their lines too, without RTK. A GPS
  line's profile draws each trace at its true distance, with a gap where the
  cart was carried, and Trim traces removes the filler left where it was
  spun.
- **The map and the profile, linked both ways.** Hover a line on the map to
  preview its radargram. Moving along the profile moves a marker along the line
  on the map, and a range selected on the profile lights up on the map.
- **Processing, under your control.** Each line has a stack of steps, and
  **nothing runs automatically**. The steps are time-zero, dewow, bandpass,
  trace stacking (each trace averaged with its neighbours to cut noise),
  three gains (AGC, parametric, and a manual gain curve you drag on the profile),
  background removal (full-line mean, sliding window, or SVD), and amplitude
  transforms (absolute value, square, envelope), plus a time cutoff you drag on
  the profile and migration (Stolt f-k), which collapses diffraction hyperbolas.
  Stacks can be saved as presets and applied to a whole grid. A
  difference view shows what a step removed.
- **Display.** Display gain and colour tables change only how the profile looks,
  never the data. A Spectrum view, beside the difference view in the Processing
  panel's View menu, shows each trace's frequency content in dB, with the bandpass
  edges marked.
- **Picks.** Click the profile to record a pick at a trace and two-way time. Picks
  are stored in the site's GeoPackage as a QGIS point layer, with the distance
  along the line and the depth. A pick stays on its line when the grid or the
  line is edited, and its depth follows the line's velocity.
- **Velocity.** Click a diffraction hyperbola's points, or drag a box around
  it for nsgeo to trace them, and fit a velocity, allowing for the antenna
  separation when it is known. Fits are saved with their line, and a grid's
  velocity can be the average of the fits you tick. The profile shows the
  wavelength beside the velocity, measured from the line itself, as a guide
  to the smallest thing you can resolve.
- **Time and depth slices.** Bin a grid's processed lines into a volume, fill
  between the lines by kriging, inverse distance or minimum curvature, step
  through slices on the map as a live raster layer, and export them as GeoTIFFs.
- **Cuts and 3-D.** Draw a line anywhere on a grid to see the vertical section
  beneath it, read from the lines it crosses. Picks can be built into
  surfaces, seen in QGIS's 3D view, and exported with the volume for
  ParaView.
- **Magnetometer grids.** Import Bartington Grad601 files into magnetometer
  grids, correct each traverse's destagger and scale, see the grids as a live
  map, one at a time or the whole site, and export the map as a GeoTIFF in nT.

Not built yet: instruments other than GPR and the Bartington Grad601
magnetometer. The [roadmap](#roadmap) below shows what is coming, and known
issues and smaller gaps are tracked in the
[issues](https://github.com/JamesZDonline/nsgeo/issues).

## Roadmap

*Last updated 2026-12-18.* Large pieces of work are numbered milestones (M0,
M1, …), each designed in [`docs/superpowers/specs/`](docs/superpowers/specs/)
before it is built. Smaller requests are issues. This list is updated whenever
a milestone merges or the plan changes.

### Done

One row per milestone, plus one for the smaller work in each release. Each
release's notes list everything in it.

| Milestone | What | Released in |
|---|---|---|
| M0–M3 | The core library: DZT reader, data model, grid geometry, processing steps | [0.1.0](https://github.com/JamesZDonline/nsgeo/releases/tag/v0.1.0) (2026-10-16) |
| M4–M6 | The QGIS plugin: sites, grids and import, the profile viewer, the processing stack | 0.1.0 |
| M7–M9 | The map ↔ profile link, picks, and the first release | 0.1.0 |
| M10–M11 | Time and depth slices, with GeoTIFF export | 0.1.0 |
| M12 | Whole-site slices | [0.2.0](https://github.com/JamesZDonline/nsgeo/releases/tag/v0.2.0) (2026-10-31) |
| M13 | Velocity from diffraction hyperbolas | 0.2.0 |
| | Time cutoff, display gain, grid corners from the map, zigzag profiles, the Panels menu | 0.2.0 |
| M14 | Migration (Stolt f-k) | [0.3.0](https://github.com/JamesZDonline/nsgeo/releases/tag/v0.3.0) (2026-11-06) |
| | Slice interpolation (kriging, IDW, minimum curvature) and line editing | 0.3.0 |
| M15 | Cut anywhere: the vertical section beneath any line drawn on the map | [0.4.0](https://github.com/JamesZDonline/nsgeo/releases/tag/v0.4.0) (2026-11-12) |
| | Faster, sturdier slices at fine cells; time zero sets the clock; line placement corrections (stretch to fit, destagger); grid velocity is optional | 0.4.0 |
| M16 | 3-D: surfaces built from picks, shown in QGIS's own 3-D view and exported for ParaView with the grid's volume, picks and lines; picks made on cuts join them; a 3D Analysis ▾ drop-down on the toolbar | [0.5.0](https://github.com/JamesZDonline/nsgeo/releases/tag/v0.5.0) (2026-12-19) |
| M17 | GPS lines: placed along the track they were walked, into a grid or one fitted around them; true-distance profiles, with carries and spin filler trimmed; a line that lost its RTK fix handed on to Grid | 0.5.0 |
| M18 | Issue cleanup: unsaved picks kept through a change of coordinate system; a saved QGIS project no longer doubles the site's layers or crashes on save; a site whose data files have moved opens once you point nsgeo at them; plugin.py and the site session split into modules that each do one job | 0.5.0 |
| M19a, M19b | Magnetometer grids, M19's first parts: Bartington Grad601 files on the map beside the radar; Zero the grid, Destripe and Despike as processing steps; a destagger per traverse, with Measure | 0.5.0 |
| M21 | Radar formats beyond GSSI: Sensors & Software DT1, MALÅ `.rd3`/`.rd7` and RadExplorer SEG-Y, their GPS logs placing them in GPS mode | 0.5.0 |
| M22 | Panels, one per job: one nsgeo Map panel for GPR and magnetometer, a default layout, and the Survey panel in GPR and Magnetometer sections | 0.5.0 |
| | A grid velocity from its saved fits, a hyperbola tracer, antenna separation, RDP and wavelength; the profile's axes, fit and zoom, pick undo and a Spectrum view; cuts read from the lines they cross; slices in your own colours, with a live ramp and histogram; Whole site in the background at fine cells; lines in bulk at import and after; Edit lines in tabs | 0.5.0 |

### In progress

- **Readability:** the largest source files split into modules that each
  do one job, with no change in behaviour, by the plan in
  [`docs/readability/plan.md`](docs/readability/plan.md). Two of seventeen
  files are done (plugin.py and the site session, in M18 above); it was
  paused for the 0.5.0 release.

### Next, in order

Most are things the next milestones build on, so doing them now is cheaper
than reworking M16–M17 afterwards.

1. **M19: magnetometer data.** The first instrument other than GPR:
   Bartington Grad601 grids placed on the map with the GPR, cleaned up in
   the Processing panel (zero, destripe, despike) and Edit lines (destagger),
   joined into one map with the grids levelled to each other, and a mag strip
   above the radargram on lines and cuts. Designed, in three parts. The first,
   M19a, M19b's first plan, the cleanup steps, and its Plan B's first part,
   Measure on a magnetometer grid, are done (above); levelling across grids,
   Plan B's second part, can start now that the panels work ([#244]) is done.

Not yet placed in the order:

- **M20: topography.** Profiles, slices, cuts and the 3-D view in elevation
  rather than depth below a sloping surface, with each trace's ground
  elevation from a DEM layer, the GPS altitude M17 already stores, or
  surveyed points; and the mast-tilt correction M17 left for later ([#216]).

### Wishlist, not yet scheduled

Grouped by area. The order within a group is not a priority.

- **Line placement and survey geometry:** grids that are not rectangles
  ([#130]); a grid outline, with holes, that blanks its slices outside it and
  keeps the blanked cells out of the colour stretch, designed as M17d's first
  half (`docs/superpowers/specs/2026-11-06-nsgeo-gps-lines-design.md`, §5.4
  and C13) and set aside on 2026-12-08; choose the coordinate system in GPS
  mode rather than only take the suggested one ([#231]); click a row in Add
  data ▸ GPR to see its line in the Profile panel before importing it
  ([#305]); draw the GPS lines' tracks on the map from Add data's GPS page,
  as its Grid page draws its lines ([#322]); set a handed-on line's Start and
  Offset by eye on the Grid page before importing it ([#323]); balancing lines walked in different directions
  (the second half of [#47]); profile-only surveys, lines not walked as a
  grid, such as the MALÅ and SEG-Y samples M21 was walked on: how nsgeo
  should handle them is to be discussed.
- **Radar formats:** after M21, a pulseEKKO `.GPS` reader when a file
  arrives; marks per format; and more formats as files arrive: the `.gpr`
  files once their instrument is known, ReflexW, IDS `.dt`, Impulse Radar,
  Utsi and other SEG-Y flavours.
- **Velocity:** a layered velocity from fits at several depths
  ([#187]); exports record where the grid's velocity came from ([#188]); show
  migration's velocity beside a traced one, as a second, independent number
  ([#195]); warn when a grid's velocity from fits is on another clock than its
  slices ([#201]); the hyperbola tracer's known limits on layered ground and
  on very wide boxes ([#209]).
- **Processing and the profile:** deconvolution, with ways to see whether a
  real reflection hides in a multiple ([#214]); in the Spectrum view, mark
  the centre frequency λ is worked out from ([#319]), and an option to show
  the raw record's spectrum through the ticked bandpasses ([#320]).
- **Sites and the Survey panel:** more than one site in a QGIS project
  ([#132]); Whole site sharpening as you zoom, for sites too big to draw at the
  cell size ([#138]). Whether several sites will ever be open at once is still
  undecided, and M16 added more code that assumes one.
- **Slices:** minimum curvature accurate beyond float32 where a line stands
  alone or the max distance is large ([#147]); lines processed differently in
  one cube, such as migration at each line's own velocity ([#178]); whole site
  at fine cells, the follow-ups: exports of
  large sites at fine cells, holding one grid at a time so they fit in memory
  ([#167]); choose a grid's preset straight from the Whole site grid list
  ([#199]); the fine-cell follow-ups from making the fill background work: a
  cut's section and the ParaView export still build their fills in the
  foreground, the old picture following the slider while a new fill works,
  the colour stretch's remaining memory, and grids outside the window
  ([#252]).
- **Cuts:** a faster minimum-curvature solve and first preview ([#169]); clear
  the picks a deleted cut leaves behind ([#170]); the rest of the review
  follow-ups, the Survey panel's cut items ([#171]); a lines cut with its own processing steps, edited in the
  Processing panel as for a line ([#281]).
- **3-D:** hand-check the 3-D view in a real QGIS 4.2 and 3.40 window
  ([#220]); on a multi-channel line, build the volume, surfaces and 3-D view
  from the channel you chose, with that choice saved per line ([#237]).
- **Magnetometer:** more cleanup steps after M19b: clip, deslope, high-pass
  and low-pass filters, a periodic filter and finer interpolation ([#272]).
- **Output:** annotated, publication-quality profile figures ([#83]); one
  cloud-optimised GeoTIFF per depth band, for hosting slices online ([#146]); a help
  page for each processing step (the first page is built and waiting for a
  walkthrough).
- **In the field:** a cut-down Android app for checking results on the GSSI
  collection tablet while you can still collect more. It's an idea, not yet a
  milestone; first find out whether anything can be installed on the tablet
  and whether its DZT files can be reached ([#232]).

[#47]: https://github.com/JamesZDonline/nsgeo/issues/47
[#83]: https://github.com/JamesZDonline/nsgeo/issues/83
[#130]: https://github.com/JamesZDonline/nsgeo/issues/130
[#132]: https://github.com/JamesZDonline/nsgeo/issues/132
[#138]: https://github.com/JamesZDonline/nsgeo/issues/138
[#146]: https://github.com/JamesZDonline/nsgeo/issues/146
[#147]: https://github.com/JamesZDonline/nsgeo/issues/147
[#167]: https://github.com/JamesZDonline/nsgeo/issues/167
[#169]: https://github.com/JamesZDonline/nsgeo/issues/169
[#170]: https://github.com/JamesZDonline/nsgeo/issues/170
[#171]: https://github.com/JamesZDonline/nsgeo/issues/171
[#178]: https://github.com/JamesZDonline/nsgeo/issues/178
[#187]: https://github.com/JamesZDonline/nsgeo/issues/187
[#188]: https://github.com/JamesZDonline/nsgeo/issues/188
[#195]: https://github.com/JamesZDonline/nsgeo/issues/195
[#199]: https://github.com/JamesZDonline/nsgeo/issues/199
[#201]: https://github.com/JamesZDonline/nsgeo/issues/201
[#209]: https://github.com/JamesZDonline/nsgeo/issues/209
[#214]: https://github.com/JamesZDonline/nsgeo/issues/214
[#216]: https://github.com/JamesZDonline/nsgeo/issues/216
[#220]: https://github.com/JamesZDonline/nsgeo/issues/220
[#231]: https://github.com/JamesZDonline/nsgeo/issues/231
[#232]: https://github.com/JamesZDonline/nsgeo/issues/232
[#237]: https://github.com/JamesZDonline/nsgeo/issues/237
[#244]: https://github.com/JamesZDonline/nsgeo/issues/244
[#252]: https://github.com/JamesZDonline/nsgeo/issues/252
[#272]: https://github.com/JamesZDonline/nsgeo/issues/272
[#281]: https://github.com/JamesZDonline/nsgeo/issues/281
[#305]: https://github.com/JamesZDonline/nsgeo/issues/305
[#319]: https://github.com/JamesZDonline/nsgeo/issues/319
[#320]: https://github.com/JamesZDonline/nsgeo/issues/320
[#322]: https://github.com/JamesZDonline/nsgeo/issues/322
[#323]: https://github.com/JamesZDonline/nsgeo/issues/323

## Why

Most GPR software makes you choose between processing your profiles and seeing
them in spatial context. This aims at both, and specifically at one thing that
is missing from most of it: **map-driven navigation**. Click a survey line on a
map, see its profile, move the cursor along the profile and watch a marker track
across the map — with your excavation plans, imagery, GNSS points, and other
geophysics visible underneath.

## Structure

| Package | Licence | Contents |
|---|---|---|
| [`packages/nsgeo-core`](packages/nsgeo-core) | MIT | Readers, data model, geometry, processing, slices. Pure Python, numpy only. No QGIS, no Qt. |
| [`packages/nsgeo-qgis`](packages/nsgeo-qgis) | GPL-2.0-or-later | QGIS plugin: docks, map tools, rendering. No signal processing. |

The boundary is strict and load-bearing. The core has no `qgis` or `PyQt`
import anywhere, which keeps it testable without a QGIS runtime, reusable by
other front ends, and extensible to new instruments without touching UI code.
The plugin imports only the core's named public API, which
[`packages/nsgeo-core/README.md`](packages/nsgeo-core/README.md) documents.

The core requires **numpy and nothing else**, because QGIS ships its own Python
interpreter that users on Windows and macOS generally cannot `pip install` into.
A numpy-only core can be safely vendored into the plugin zip. scipy and
matplotlib are not used: the bandpass and the slice gridding use numpy's FFT,
and everything else is plain numpy.

To work on the code, see
[`packages/nsgeo-qgis/README.md`](packages/nsgeo-qgis/README.md) for the
development install, the tests, and building the zip.

## Design

The design documents live in
[`docs/superpowers/specs/`](docs/superpowers/specs/), starting with the original
[GPR and QGIS design](docs/superpowers/specs/2026-09-10-nsgeo-gpr-qgis-design.md).
Each milestone's implementation plan is in
[`docs/superpowers/plans/`](docs/superpowers/plans/).

## A note on survey data

Real `.DZT` and `.DZG` files are **never committed**. DZT headers can carry GPS,
and DZG files contain per-trace coordinates; publishing archaeological site
locations is not reversible. The same holds for every other instrument's files
(Sensors & Software `.DT1`, `.HD` and `.GPS`; MALÅ `.rd3`, `.rd7`, `.rad`,
`.cor`, `.mrk` and `.srd`; SEG-Y, whose traces can carry GPS fixes inside the file), which the
`.gitignore` excludes by extension anywhere
in the tree. Local development data goes in
`packages/nsgeo-core/tests/data/local/`, which is gitignored. Committed fixtures
are synthetic, or truncated and coordinate-scrubbed after inspection.

## Prior art

[GPRPy](https://github.com/NSGeophysics/GPRPy) (MIT),
[readgssi](https://github.com/iannesbitt/readgssi) (GPL-3.0), and
[RGPR](https://github.com/emanuelhuber/RGPR) are the existing open-source GPR
tools, and all three are worth your attention. `nsgeo` writes its own DZT reader
rather than wrapping any of them, to keep the core permissively licensed and to
own the component everything else depends on.

## Licence

Core is MIT. The QGIS plugin is GPL-2.0-or-later, as QGIS requires. See each
package's `LICENSE`.
