# nsgeo

Near-surface geophysics: survey processing, analysis, and visualisation.

nsgeo processes GPR surveys inside QGIS, so each profile is seen and worked on in
its map context. It is built as an independent core library with a thin QGIS
plugin on top. Today it reads GSSI DZT, Sensors & Software DT1 and MALÅ `.rd3`/`.rd7` files, and SEG-Y
exported by RadExplorer. The core
is laid out so that more radar formats, and other instruments such as
magnetometry, conductivity and resistivity, can be added later without touching
the plugin.

> **Status: 0.4.0, experimental.** The QGIS plugin imports GPR files into grids
> placed on the map, lets you fix, fit and destagger a line's placement after
> import, links the map and the profile both ways, processes and migrates
> profiles, shows a vertical section along any line you draw (a cut), records
> picks that stay on their line, measures velocities from diffraction
> hyperbolas, and builds time and depth slices for one grid or the whole site.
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
| | Whole site at fine cells: both exports at a finer cell and pixel, run in the background, with a style file beside the GeoTIFF ([#108], [#175]) | next release |
| | The Survey panel marks lines with saved velocity fits; Save fit clears the points for the next hyperbola ([#126], [#128]); a line is identified by itself, settled before M17's GPS lines ([#89]) | next release |
| | Colour a slice with QGIS's own symbology: a colour ramp, typed min/max or a cut that follows each depth, kept per scope and in the export ([#180]) | next release |
| | A grid velocity from its fits: a grid's Set velocity… lists every saved fit on its lines, averages the ones you tick and remembers which fits it used; slices take their depths from the grid's velocity. A site that remembers its fits saves as schema 3, which 0.4.0 cannot open ([#127], [#86]) | next release |
| | Processing steps keep one bad sample from spreading and refuse a setting that cannot work, saying which to change; a project holding a now-refused setting still opens, with that step turned off or reset and a note in the log; migration's real-data test; a new Trace stack step averages each trace with its neighbours ([#43], [#40], [#44], [#42], [#46], [#125], [#114]) | next release |
| | The Slices panel: dz stops at the radar's sample interval and says so, and a cube too deep is refused; warnings and refusals get their own section, and the settings sections fold out of the wheel's way; a Whole site refresh leaves a box you are typing in alone; Edit lines' Grid column ignores the wheel until clicked; grids start at a 0.1 m cell; the panel fits the Processing panel's width ([#177], [#176], [#105], [#121]) | next release |
| | Export for ParaView, the first of M16's four plans: one action writes a grid's prepared volume, picks and lines, at the grid's own 3-D cell, depth step and depth end, to a folder ParaView opens ready to explore ([#190]) | next release |
| | Surfaces from picks, M16's second plan: select picks on the map and nsgeo builds the surface they name, leaving holes where the radar saw nothing; it shows on the map coloured by depth, goes into the ParaView export, and is listed in a Surfaces panel with its fit and whether it needs a rebuild; a pick can belong to several surfaces ([#202]) | next release |
| | A restored cube comes back on the clock it was saved on, even if its preset has since gained or lost Time zero or you edit while it prepares, and says how it moved in Warnings; a quick switch of survey or grid carries nothing over, a new survey opens at its first slice, and a grid the panel falls back to opens on the preset Whole site draws it with ([#162], [#102], [#152], [#200]) | next release |
| | Trace a hyperbola from a box: in velocity mode, drag a box around a diffraction hyperbola and nsgeo marks about ten dots on the leading edge of its band, ready to edit and save like clicked ones, or says why it can't; Ctrl+click (Cmd+click on a Mac) places velocity dots without switching velocity mode on first ([#140], [#88]) | next release |
| | QGIS's own 3-D view, M16's third plan: a 3D view button shows a grid's picks at their depths and its surfaces, depth stretched per grid from the Surfaces panel and saying so, keeping up as you pick and rebuild; QGIS no longer warns that the Slices layer is a temporary layer ([#217]) | next release |
| M17a | GPS lines, M17's first plan: lines placed along the RTK track they were walked, with no grid; stretches without an RTK fix marked on the map; a destagger you can type. A site with GPS lines saves as schema 4, which 0.4.0 cannot open ([#208]) | next release |
| | The Processing panel: a step that can't run stays marked under the step list until it is fixed, and opening a line whose steps can't run says so instead of showing the last picture; the gain strip stops at ±120 dB, reaches every point, fits its caption and gets a Reset; the Difference view follows a dragged step; the panel names its line ([#197], [#49], [#8], [#9], [#13], [#48], [#33], [#224]) | next release |
| | Lines in bulk and at import: choose a processing preset when importing lines (remembered per grid; the first import into an empty grid sets its Slices preset too); a selection of lines on the map selects them in the Survey panel and back; apply a preset, the open line's steps or a velocity to a selection at once; removing lines says what processing, velocity and saved fits go with them; a comma in a number box is refused, not read as a decimal point ([#129], [#57], [#58], [#221], [#16], [#17], [#225]) | next release |
| M16 | Cuts in 3-D, M16's fourth and last plan: picks made on a cut join surfaces, the ParaView export's picks and the 3-D view, on the clock the cut was made on; deleting a cut marks its surfaces stale and a rebuild says which picks it left out. Walls in the ParaView export were built and dropped at the walkthrough ([#229]) | next release |
| M17b | Add data and GPS grids, M17's second plan: one Add data ▾ ▸ GPR… dialog with a Grid / GPS switch; GPS lines go into an existing grid or a new one fitted around their tracks, holding every trace and previewed on the map; files GPS cannot place are handed on to Grid mode with their direction and first line guessed; GPS lines in Edit lines, Move to grid and Fit to these tracks; a site with only GPS lines hides them when you zoom out ([#222], [#233]) | next release |
| | A 3D Analysis ▾ drop-down on the toolbar, after Cut, holds Surface from picks…, 3D view and Export for ParaView…; ParaView… leaves the Slices panel ([#227]) | next release |
| | Whole site never stuck, never frozen: a fine cell no longer freezes QGIS while its fill and colour stretch are worked out, in Whole site or This grid; the work happens in the background with its progress, a Cancel that puts the picture's settings back, and the last picture kept until the new one lands (Whole site at 0.02 m on ten grids: 197 s frozen before, now the picture in about 93 s with QGIS responsive). Also: a stuck site wait names what holds it, the stretch's memory peak is lower, Export is greyed while an export runs, and the site engine's review follow-ups ([#193], [#166], [#75], [#157], [#235]) | next release |
| | The profile: a Show slice band checkbox; Fit becomes a button with Fit width and Fit height, and 1:1 shows true scale; each vertical axis shows ns, samples or m, chosen by clicking it; a cursor read-out that gives a selection's length while you drag it; a time zoom stays put when Time zero changes; and Time zero set by dragging its line on the profile, which shows the processed record to full depth while you do; Ctrl+wheel zooms along the line only and Shift+wheel in time only ([#131], [#5], [#11], [#14], [#158], [#163], [#238], [#275], [#276]) | next release |
| | Move the colour ramp's stops and watch the slice recolour: with my own colours on, Ramp… in the Slices panel keeps QGIS's Select Color Ramp open and live on the slice, its title giving the amplitudes at each end; Fewer stops cuts a ramp such as Turbo's 253 stops down to a handful to drag, and Ramp… does it by itself, to 7, on a ramp of more than 20 stops ([#183], [#294]) | next release |
| | The slice's histogram in Ramp…: how many cells have each amplitude, drawn above the stops so each sits under the amplitude it colours, with log counts and the share outside the range; Min and Max boxes beside it recolour the slice live, a computed range becoming typed numbers until Reset range ([#239], [#240]) | next release |
| | 3-D follow-ups: surfaces stay fresh after an untouched ParaView export and after a reopen without Save site; the 3-D view reports a line it can't read only once, and reads time zero from channel 0, as the volume does; a cut pick in the outlier list moves the profile's cursor to it ([#204], [#203], [#219], [#218], [#228], [#243]) | next release |
| M18 | Issue cleanup, the batches so far: changing a grid's coordinate system keeps unsaved picks and your own picks style; a saved QGIS project takes over the site's restored layer group instead of doubling it; saved velocity fits follow a line's Scale; a grid velocity change keeps a cut's solve, and adding, renaming or deleting a cut refills only the cuts; clearer Whole site wording while it places grids or after a Cancel; closing a site tells the panels before it goes; a sturdier release build; the display stretch starts on “this slice”, and a change that rescales the values shows the slice's own range until the shared one lands; GPR slices binned in grid-local metres, so lines on cell boundaries of a rotated grid stay in one row; the grid velocity follow-ups; the cut code split into smaller modules; plugin.py's slot guards swept; a site whose data files have moved opens once you point nsgeo at where they are, a found file checked against the trace and sample counts saved for its line; plugin.py and the site session code split into modules that each do one job, behaviour unchanged; and tests and developer tools tightened from earlier reviews ([#245], [#246], [#247], [#248], [#249], [#250], [#251], [#253], [#254], [#255], [#256], [#257], [#258], [#259], [#265], [#266], [#271], [#273], [#274], [#286], [#317], [#318], [#324], [#325]) | next release |
| M19a | Magnetometer grids on the map, M19's first part: Bartington Grad601 files added onto magnetometer grids with Add data ▾ ▸ Magnetometer…, mapped in a new Mag panel one grid at a time or the whole site beside the GPR; missing readings left blank; a typed destagger and stretch per traverse in Edit lines; a file's setup changed after import; the mag map exported as a GeoTIFF in nT. A site with magnetometer data saves as schema 5, which 0.4.0 cannot open ([#267]) | next release |
| | Lines cuts: a cut shows a signed section by default, read from the lines it crosses: a column at each crossing with the slice preset's steps but not AGC or an amplitude transform, and one smooth gain shared by the grid's lines, drawn like a line; a **Section from** choice on the profile goes back to what the slice shows ([#215], [#284]) | next release |
| | The profile and velocity: delete a pick with a right-click and undo with Ctrl+Z ([#36], [#292]); show velocity or relative permittivity (RDP), chosen by clicking the velocity ([#289], [#290]); a Spectrum view of each trace's frequency content, from the Processing panel's View menu ([#34], [#293]); a zero-crossing Time zero mode on the tracer's edge ([#210], [#282]); a fit's curve drawn smooth, its points crowded at the bend ([#278], [#279]); the tracer says when a box reaches into the direct wave instead of returning a wrong fit ([#297], [#298]); selecting a fit in a velocity dialog shows it on the profile, previewing its line ([#185], [#291]); the wavelength λ beside the velocity, from the centre of the line's raw record and its bandpass, as a yardstick for the smallest thing you can resolve ([#315], [#321]) | next release |
| | Sites and the map: Open site… and New site move the map onto the site ([#205], [#287]); the hover cache keeps loaded lines under a 512 MB budget ([#32], [#285]); Add data's Grid mode draws each ready line where Import would put it ([#230], [#288]); Add magnetometer data keeps its message in view and greys out Import on an empty list ([#268], [#280]) | next release |
| M17c | True-distance profiles, M17's third part, in four plans ([#134]): a GPS line's profile draws each trace at its true distance, with a gap where the cart was carried and a Spacing switch ([#260]); Trim traces finds the spin filler left where a cart was carried and spun, as suggestions you trim or mark Not filler, and trimmed traces leave the profile, slices, cuts, the 3D view, ParaView and surfaces, the DZT never changed ([#241], [#261]); velocity fits, the box tracer and migration measure a GPS line by the wheel, each carry a break a fit does not cross ([#262], [#264]); a GPS line in a grid is drawn on the grid's ruler, so lines walked back are mirrored and share a held zoom with their neighbours, destagger's Measure works on GPS lines, and new fitted grids point +Y the way the first line was walked ([#300]). A site with trims saves in a newer schema, which 0.4.0 cannot open | next release |
| M21 | Radar formats beyond GSSI, in four plans: Sensors & Software DT1, MALÅ `.rd3`/`.rd7` and RadExplorer SEG-Y lines open the way a DZT does, imported onto a grid, drawn, processed, sliced and cut, through one shared header and a reader per format, so each new format is one module; of a MALÅ line chosen as both `.rd3` and `.rd7` only the `.rd7` is ticked, and SEG-Y reads as recorded with the export's static shift undone; their GPS logs place them in GPS mode, a track without RTK on its fixes with optional smoothing and no carries. A site with such a track saves as schema 6, which 0.4.0 cannot open ([#303]) | next release |
| M19b Plan A | Magnetometer cleanup, M19b's first plan: Zero the grid, Destripe and Despike as steps in the Processing panel for a mag grid, added, repeated and reordered like a line's, saved per grid with presets kept apart from the GPR ones, and Apply to mag grids…; Difference on the Mag map shows what a step removed; the map and the export run each grid's steps, never changing the `.dat` file. A click on a mag grid in nsgeo Survey keeps Processing in front, and Whole site has no Source box ([#302]) | next release |
| | New GPR grid…: tape files go into Add data's Grid page before their grid exists, with their lengths in the table, and New GPR grid… opens the grid window sized from them, the new grid becoming the import's target; from the toolbar the page opens on no grid; Import and add another keeps Add data open for the next grid; the page runs files, target grid, settings, as the GPS page does; a new grid with no corners is centred on the map view; the corners table runs clockwise from the origin, as Pick all and Rotate do ([#307]) | next release |
| | Not a carry, M17c's last follow-up: on a GPS line, Trim traces lists each carry as a row, one per hatch on the profile, and outlines the selected one; **Not a carry** rejects a carry the GPS invented, so its traces are placed by the GPS and its gap closes in the profile, slices, cuts and fits; **Real carry** keeps the gap and stops asking; carries still to judge are counted in the strip and on the Survey panel's badge, and Undo puts a row back. Older sites open unchanged ([#263], [#304]) | next release |
| M19b Plan B | Measure on a magnetometer grid, Plan B's first part: in Edit lines, Measure compares each traverse with its neighbours walked the other way, over the whole grid and from the file's own readings (not the cleanup steps), and fills each selected traverse with the grid's value or its own; a traverse whose halves disagree keeps the grid's value and is named, and nothing changes until Apply or OK. Tuned on six Grad601 grids, the radar numbers unchanged ([#310]) | next release |
| | The velocity dialog, in two pieces: an RDP column beside each velocity, **Apex** in place of t0, velocities to 3 decimals everywhere, and **Export CSV…** for the fit table; a single fit shows no ±, and a fit is flagged **far from the other fits** when it lies outside the range 95 in 100 fits like the others would (wider when there are few fits) or **poorly constrained** when its points leave it loose; **Use average** takes the plain mean of the ticked fits, with a ± and range from how they scatter, and warns when velocity rises or falls with apex time. An average applied before keeps its value and says what its fits average now. A site with an average applied by this version saves as schema 7, which 0.4.0 cannot open ([#312]) | next release |
| | Edit lines, reorganised: a tab per job over one table, **Alignment** (Scale and Destagger, with Fit and Measure), **Fix placement** (line start, shift, flip, grid and order) and **GPS lines** when the grid has any; value boxes in place of Set, showing the selected lines' value and taking what you type even when you click OK straight away; beside each control a chip saying how many of the selected lines it changes and why it skips the rest, and a line of help under it; **Apply** writes and keeps the dialog open, and **Cancel** after Apply puts back the lines, their order and the grid's slice lines ([#299], [#309]) | next release |
| | Antenna separation in velocity fits: both velocity dialogs have an **Antenna separation (m)** field whose **Set** saves it on the line or every line on the grid at once and measures their fits again with the two-leg travel time, so shallow fits no longer read too fast; an applied velocity keeps its number and says what its fit now measures; a DZT converted from pulseEKKO data gives its separation and frequency from its header text, and a line imported from one takes the separation; the Profile panel's velocity mode uses the line's separation too. A site with a separation saves as schema 8, which 0.4.0 cannot open ([#296], [#301]) | next release |
| M22 | Panels, one per job, in three parts: **Panels ▾ ▸ Default layout** puts nsgeo's panels back in their places, Survey on the left, Profile at the bottom and the rest tabbed on the right with Processing in front, docking a floating one back and leaving QGIS's own panels alone; one **nsgeo Map** panel in place of Slices and Mag, with a GPR page and a Magnetometer page switched by tabs, both maps staying on the canvas whichever page shows, and **Map** and **Map work** in the Panels menu; a Survey click turns the Map panel's page without opening it, and a GPR grid click takes Processing back to the open line; on a site with magnetometer grids, Survey lists a **GPR** and a **Magnetometer** section, and a click on a section turns the Map panel to that page ([#244]) | next release |
| | Magnetometer follow-ups from M19a and M19b Plan A: a `.dat` edited on disk is read afresh, and one reshaped says why; a file gone mid-session leaves the Processing page its own rows; in Whole site a grid whose steps can't run, or whose file can't be read, is left out and named, the rest still drawn; cleaned readings are kept, so a new cell, interpolation or placement no longer re-runs every grid's steps, and Apply to mag grids… redraws the map once; Difference sits under **View**, as on a line's page; the mag steps are safe off the GUI thread, and the magnetometer session code has a module of its own ([#306], [#316]) | next release |
| M17d | A line that lost its RTK fix, M17's last part: in a GPS survey with RTK, a line whose GPS never fixed is handed on to Grid and placed by the tapes, its offset and direction guessed from the lines either side of it in file order, or from the grid's own lines for a line added on its own; a **Place by** column on the GPS page changes it per line, both ways, and a survey without RTK keeps placing such lines on their fixes. M17 is done ([#134], [#308]) | next release |

### In progress

- **M18: issue cleanup**, in small batches, each its own pull request (the
  batches so far are in Done above). Open now, the last before release
  0.5.0: saving the QGIS project crashed QGIS after a project saved with
  the site open was read back in, a bug since early December that 0.4.0
  does not have; the fix, on a branch, takes over the project's copies of
  the site's tables once the read has finished ([#326]).
- **Readability:** the largest source files split into modules that each
  do one job, with no change in behaviour, by the plan in
  [`docs/readability/plan.md`](docs/readability/plan.md). Two of seventeen
  files are done (plugin.py and the site session, above).

### Next, in order

Most are things the next milestones build on, so doing them now is cheaper
than reworking M16–M17 afterwards.

1. **M18: issue cleanup.** Work through the backlog of open bugs and review
   follow-ups in the [issues](https://github.com/JamesZDonline/nsgeo/issues).
   In progress (above).
2. **M19: magnetometer data.** The first instrument other than GPR:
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

[#5]: https://github.com/JamesZDonline/nsgeo/issues/5
[#8]: https://github.com/JamesZDonline/nsgeo/issues/8
[#9]: https://github.com/JamesZDonline/nsgeo/issues/9
[#11]: https://github.com/JamesZDonline/nsgeo/issues/11
[#13]: https://github.com/JamesZDonline/nsgeo/issues/13
[#14]: https://github.com/JamesZDonline/nsgeo/issues/14
[#16]: https://github.com/JamesZDonline/nsgeo/issues/16
[#17]: https://github.com/JamesZDonline/nsgeo/issues/17
[#32]: https://github.com/JamesZDonline/nsgeo/issues/32
[#33]: https://github.com/JamesZDonline/nsgeo/issues/33
[#34]: https://github.com/JamesZDonline/nsgeo/issues/34
[#36]: https://github.com/JamesZDonline/nsgeo/issues/36
[#40]: https://github.com/JamesZDonline/nsgeo/issues/40
[#42]: https://github.com/JamesZDonline/nsgeo/issues/42
[#43]: https://github.com/JamesZDonline/nsgeo/issues/43
[#44]: https://github.com/JamesZDonline/nsgeo/issues/44
[#46]: https://github.com/JamesZDonline/nsgeo/issues/46
[#47]: https://github.com/JamesZDonline/nsgeo/issues/47
[#48]: https://github.com/JamesZDonline/nsgeo/issues/48
[#49]: https://github.com/JamesZDonline/nsgeo/issues/49
[#57]: https://github.com/JamesZDonline/nsgeo/issues/57
[#58]: https://github.com/JamesZDonline/nsgeo/issues/58
[#75]: https://github.com/JamesZDonline/nsgeo/issues/75
[#83]: https://github.com/JamesZDonline/nsgeo/issues/83
[#86]: https://github.com/JamesZDonline/nsgeo/issues/86
[#88]: https://github.com/JamesZDonline/nsgeo/issues/88
[#89]: https://github.com/JamesZDonline/nsgeo/issues/89
[#102]: https://github.com/JamesZDonline/nsgeo/issues/102
[#105]: https://github.com/JamesZDonline/nsgeo/issues/105
[#108]: https://github.com/JamesZDonline/nsgeo/issues/108
[#114]: https://github.com/JamesZDonline/nsgeo/issues/114
[#121]: https://github.com/JamesZDonline/nsgeo/issues/121
[#125]: https://github.com/JamesZDonline/nsgeo/issues/125
[#126]: https://github.com/JamesZDonline/nsgeo/issues/126
[#127]: https://github.com/JamesZDonline/nsgeo/issues/127
[#128]: https://github.com/JamesZDonline/nsgeo/issues/128
[#129]: https://github.com/JamesZDonline/nsgeo/issues/129
[#130]: https://github.com/JamesZDonline/nsgeo/issues/130
[#131]: https://github.com/JamesZDonline/nsgeo/issues/131
[#132]: https://github.com/JamesZDonline/nsgeo/issues/132
[#134]: https://github.com/JamesZDonline/nsgeo/issues/134
[#138]: https://github.com/JamesZDonline/nsgeo/issues/138
[#140]: https://github.com/JamesZDonline/nsgeo/issues/140
[#146]: https://github.com/JamesZDonline/nsgeo/issues/146
[#147]: https://github.com/JamesZDonline/nsgeo/issues/147
[#152]: https://github.com/JamesZDonline/nsgeo/issues/152
[#157]: https://github.com/JamesZDonline/nsgeo/issues/157
[#158]: https://github.com/JamesZDonline/nsgeo/issues/158
[#162]: https://github.com/JamesZDonline/nsgeo/issues/162
[#163]: https://github.com/JamesZDonline/nsgeo/issues/163
[#166]: https://github.com/JamesZDonline/nsgeo/issues/166
[#167]: https://github.com/JamesZDonline/nsgeo/issues/167
[#169]: https://github.com/JamesZDonline/nsgeo/issues/169
[#170]: https://github.com/JamesZDonline/nsgeo/issues/170
[#171]: https://github.com/JamesZDonline/nsgeo/issues/171
[#175]: https://github.com/JamesZDonline/nsgeo/pull/175
[#176]: https://github.com/JamesZDonline/nsgeo/issues/176
[#177]: https://github.com/JamesZDonline/nsgeo/issues/177
[#178]: https://github.com/JamesZDonline/nsgeo/issues/178
[#180]: https://github.com/JamesZDonline/nsgeo/issues/180
[#183]: https://github.com/JamesZDonline/nsgeo/issues/183
[#185]: https://github.com/JamesZDonline/nsgeo/issues/185
[#187]: https://github.com/JamesZDonline/nsgeo/issues/187
[#188]: https://github.com/JamesZDonline/nsgeo/issues/188
[#190]: https://github.com/JamesZDonline/nsgeo/pull/190
[#193]: https://github.com/JamesZDonline/nsgeo/issues/193
[#195]: https://github.com/JamesZDonline/nsgeo/issues/195
[#197]: https://github.com/JamesZDonline/nsgeo/issues/197
[#199]: https://github.com/JamesZDonline/nsgeo/issues/199
[#200]: https://github.com/JamesZDonline/nsgeo/issues/200
[#201]: https://github.com/JamesZDonline/nsgeo/issues/201
[#202]: https://github.com/JamesZDonline/nsgeo/pull/202
[#203]: https://github.com/JamesZDonline/nsgeo/issues/203
[#204]: https://github.com/JamesZDonline/nsgeo/issues/204
[#205]: https://github.com/JamesZDonline/nsgeo/issues/205
[#208]: https://github.com/JamesZDonline/nsgeo/pull/208
[#209]: https://github.com/JamesZDonline/nsgeo/issues/209
[#210]: https://github.com/JamesZDonline/nsgeo/issues/210
[#214]: https://github.com/JamesZDonline/nsgeo/issues/214
[#215]: https://github.com/JamesZDonline/nsgeo/issues/215
[#216]: https://github.com/JamesZDonline/nsgeo/issues/216
[#217]: https://github.com/JamesZDonline/nsgeo/pull/217
[#218]: https://github.com/JamesZDonline/nsgeo/issues/218
[#219]: https://github.com/JamesZDonline/nsgeo/issues/219
[#220]: https://github.com/JamesZDonline/nsgeo/issues/220
[#221]: https://github.com/JamesZDonline/nsgeo/issues/221
[#222]: https://github.com/JamesZDonline/nsgeo/issues/222
[#224]: https://github.com/JamesZDonline/nsgeo/pull/224
[#225]: https://github.com/JamesZDonline/nsgeo/pull/225
[#227]: https://github.com/JamesZDonline/nsgeo/issues/227
[#228]: https://github.com/JamesZDonline/nsgeo/issues/228
[#229]: https://github.com/JamesZDonline/nsgeo/pull/229
[#230]: https://github.com/JamesZDonline/nsgeo/issues/230
[#231]: https://github.com/JamesZDonline/nsgeo/issues/231
[#232]: https://github.com/JamesZDonline/nsgeo/issues/232
[#233]: https://github.com/JamesZDonline/nsgeo/pull/233
[#235]: https://github.com/JamesZDonline/nsgeo/pull/235
[#237]: https://github.com/JamesZDonline/nsgeo/issues/237
[#238]: https://github.com/JamesZDonline/nsgeo/pull/238
[#239]: https://github.com/JamesZDonline/nsgeo/issues/239
[#240]: https://github.com/JamesZDonline/nsgeo/issues/240
[#241]: https://github.com/JamesZDonline/nsgeo/issues/241
[#243]: https://github.com/JamesZDonline/nsgeo/pull/243
[#244]: https://github.com/JamesZDonline/nsgeo/issues/244
[#245]: https://github.com/JamesZDonline/nsgeo/pull/245
[#246]: https://github.com/JamesZDonline/nsgeo/pull/246
[#247]: https://github.com/JamesZDonline/nsgeo/pull/247
[#248]: https://github.com/JamesZDonline/nsgeo/pull/248
[#249]: https://github.com/JamesZDonline/nsgeo/pull/249
[#250]: https://github.com/JamesZDonline/nsgeo/pull/250
[#251]: https://github.com/JamesZDonline/nsgeo/pull/251
[#252]: https://github.com/JamesZDonline/nsgeo/issues/252
[#253]: https://github.com/JamesZDonline/nsgeo/pull/253
[#254]: https://github.com/JamesZDonline/nsgeo/pull/254
[#255]: https://github.com/JamesZDonline/nsgeo/pull/255
[#256]: https://github.com/JamesZDonline/nsgeo/pull/256
[#257]: https://github.com/JamesZDonline/nsgeo/pull/257
[#258]: https://github.com/JamesZDonline/nsgeo/pull/258
[#259]: https://github.com/JamesZDonline/nsgeo/pull/259
[#260]: https://github.com/JamesZDonline/nsgeo/pull/260
[#261]: https://github.com/JamesZDonline/nsgeo/pull/261
[#262]: https://github.com/JamesZDonline/nsgeo/issues/262
[#263]: https://github.com/JamesZDonline/nsgeo/issues/263
[#264]: https://github.com/JamesZDonline/nsgeo/pull/264
[#265]: https://github.com/JamesZDonline/nsgeo/pull/265
[#266]: https://github.com/JamesZDonline/nsgeo/pull/266
[#267]: https://github.com/JamesZDonline/nsgeo/pull/267
[#268]: https://github.com/JamesZDonline/nsgeo/issues/268
[#271]: https://github.com/JamesZDonline/nsgeo/pull/271
[#272]: https://github.com/JamesZDonline/nsgeo/issues/272
[#273]: https://github.com/JamesZDonline/nsgeo/pull/273
[#274]: https://github.com/JamesZDonline/nsgeo/pull/274
[#275]: https://github.com/JamesZDonline/nsgeo/issues/275
[#276]: https://github.com/JamesZDonline/nsgeo/pull/276
[#278]: https://github.com/JamesZDonline/nsgeo/issues/278
[#279]: https://github.com/JamesZDonline/nsgeo/pull/279
[#280]: https://github.com/JamesZDonline/nsgeo/pull/280
[#281]: https://github.com/JamesZDonline/nsgeo/issues/281
[#282]: https://github.com/JamesZDonline/nsgeo/pull/282
[#284]: https://github.com/JamesZDonline/nsgeo/pull/284
[#285]: https://github.com/JamesZDonline/nsgeo/pull/285
[#286]: https://github.com/JamesZDonline/nsgeo/pull/286
[#287]: https://github.com/JamesZDonline/nsgeo/pull/287
[#288]: https://github.com/JamesZDonline/nsgeo/pull/288
[#289]: https://github.com/JamesZDonline/nsgeo/issues/289
[#290]: https://github.com/JamesZDonline/nsgeo/pull/290
[#291]: https://github.com/JamesZDonline/nsgeo/pull/291
[#292]: https://github.com/JamesZDonline/nsgeo/pull/292
[#293]: https://github.com/JamesZDonline/nsgeo/pull/293
[#294]: https://github.com/JamesZDonline/nsgeo/issues/294
[#296]: https://github.com/JamesZDonline/nsgeo/issues/296
[#297]: https://github.com/JamesZDonline/nsgeo/issues/297
[#298]: https://github.com/JamesZDonline/nsgeo/pull/298
[#299]: https://github.com/JamesZDonline/nsgeo/issues/299
[#300]: https://github.com/JamesZDonline/nsgeo/pull/300
[#301]: https://github.com/JamesZDonline/nsgeo/pull/301
[#302]: https://github.com/JamesZDonline/nsgeo/pull/302
[#303]: https://github.com/JamesZDonline/nsgeo/pull/303
[#304]: https://github.com/JamesZDonline/nsgeo/pull/304
[#305]: https://github.com/JamesZDonline/nsgeo/issues/305
[#306]: https://github.com/JamesZDonline/nsgeo/issues/306
[#307]: https://github.com/JamesZDonline/nsgeo/pull/307
[#308]: https://github.com/JamesZDonline/nsgeo/pull/308
[#309]: https://github.com/JamesZDonline/nsgeo/pull/309
[#310]: https://github.com/JamesZDonline/nsgeo/pull/310
[#312]: https://github.com/JamesZDonline/nsgeo/pull/312
[#315]: https://github.com/JamesZDonline/nsgeo/issues/315
[#316]: https://github.com/JamesZDonline/nsgeo/pull/316
[#317]: https://github.com/JamesZDonline/nsgeo/issues/317
[#318]: https://github.com/JamesZDonline/nsgeo/pull/318
[#319]: https://github.com/JamesZDonline/nsgeo/issues/319
[#320]: https://github.com/JamesZDonline/nsgeo/issues/320
[#321]: https://github.com/JamesZDonline/nsgeo/pull/321
[#322]: https://github.com/JamesZDonline/nsgeo/issues/322
[#323]: https://github.com/JamesZDonline/nsgeo/issues/323
[#324]: https://github.com/JamesZDonline/nsgeo/pull/324
[#325]: https://github.com/JamesZDonline/nsgeo/pull/325
[#326]: https://github.com/JamesZDonline/nsgeo/issues/326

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
