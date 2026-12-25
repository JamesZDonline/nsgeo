# nsgeo

Near-surface geophysics core library: readers, survey model, geometry,
processing, and time and depth slices — numpy only, no QGIS.

MIT licensed. See the repository-root [`README.md`](../../README.md) for the
full project overview.

## Public API

This section names the supported surface of the core. Anything not listed
here is internal, and may change or move without notice. Top-level `nsgeo`
exports only `__version__`; everything else is imported from the subpackage
or module named below, for example `from nsgeo.geometry import Grid`. The
plugin imports only these names, and a test enforces that.

The version is 0.x: the surface is named, not frozen. It may still change
between minor releases.

### `nsgeo.io`

Radar readers (GSSI DZT, Sensors & Software DT1, MALÅ and SEG-Y from RadExplorer, through one shared header), and the DZX and DZG readers.

| Name | Purpose |
|---|---|
| `Dt1Error` | Raised when a Sensors & Software DT1 line or its .HD is missing, malformed or unsupported. |
| `Dt1Header` | A DT1 line's header: a `RadarHeader` with the trace count, sample width, step, units and survey mode from its .HD. |
| `DzgError` | Raised when a DZG's trace numbers cannot be trusted. |
| `DzgFix` | One GPS fix: its DZT trace, time, position, quality, satellites, HDOP, altitude and geoid separation. |
| `DzgLog` | The fixes of a DZG in file order, with counts of dropped and unpaired sentences. |
| `DztError` | Raised when a DZT file is malformed or unsupported. |
| `DztHeader` | The parsed DZT header: a `RadarHeader` with the DZT reader's own fields, among them the frequency, antenna separation and start and end positions a converted file's header text records. |
| `DzxError` | Raised when a DZX sidecar exists but cannot be parsed. |
| `DzxInfo` | What the DZX sidecar records: name, scan range, dielectric, system and marks. |
| `DzxMark` | One marker from a DZX sidecar. |
| `FORMATS` | The registered radar formats, in the order the import lists them. |
| `MalaError` | Raised when a MALÅ line or its .rad is missing, malformed or unsupported (multichannel files included). |
| `MalaHeader` | A MALÅ line's header: a `RadarHeader` with the trace count, sample width, trigger and distance interval from its .rad. |
| `NO_GPS_FORMAT` | The reason given for a line whose format has no GPS source yet. |
| `NoGpsLog` | Raised for a line whose format has a GPS source but which has no log. |
| `QUALITY_UNKNOWN` | The quality given to a fix from a log that records none (-1). |
| `RTK_FIXED` | The GGA fix quality of an RTK fixed solution (4). |
| `RadarFileError` | Raised when a radar file is malformed, unsupported, or missing a companion file. |
| `RadarFormat` | One registered format: its name, extensions, three readers, which of its files to prefer when a line has two, and its GPS log reader. |
| `RadarHeader` | The header every radar format shares: sample axis, time zero, spacing, dielectric, antenna and whether it names one, import notes. |
| `SegyError` | Raised when a SEG-Y file is malformed, or of a kind not read yet (any not from RadExplorer). |
| `SegyHeader` | A SEG-Y line's header: a `RadarHeader` with the trace count, stored sample count, delay, largest static, trace step and jumps. |
| `UnsupportedFormat` | Raised for a file whose extension no registered format reads. |
| `companion` | The file beside a radar file with its stem and a given suffix, in the spelling on disk. |
| `dzg_for` | The DZG beside a DZT, either case; None when there is none. |
| `format_for` | The registered format that reads a path, by its extension in any case. |
| `gps_formats` | The registered formats with a GPS source, in registry order. |
| `read_dzg` | Parse a DZG into one fix per GGA sentence, checking trace numbers. |
| `read_dzx` | Parse the sidecar for a DZT, or return None when there is none. |
| `read_gps` | A line's GPS log as a `DzgLog`, by its format: a DZG, a MALÅ .cor, or a SEG-Y's trace positions. |
| `read_header` | Read the header of any registered format, picked by the extension: cheaply, except a static-shifted SEG-Y, which is read whole. |
| `read_samples` | Read all samples of any registered format as (channels, samples, traces). |
| `sidecar_for` | The DZX beside a DZT, or the path itself if it is one; None when there is none. |
| `supported_extensions` | Every registered extension, lower case with the dot. |
| `trace_count` | Number of traces of any registered format, checked against the file size. |

### `nsgeo.mag`

Bartington Grad601 magnetometer files: reading them, marking missing data, and placing each traverse in its grid.

| Name | Purpose |
|---|---|
| `DEFAULT_CELL_M` | The default map cell, 0.125 m. |
| `Despike` | Mag step: replaces a reading far from its along-traverse window's median (in MADs) with that median; never touches a missing reading. |
| `Destripe` | Mag step: sets each sensor-and-direction group's median (or each traverse's) to zero. |
| `MAG_STEPS` | The mag step names in the order a new grid starts in: Zero the grid, Destripe, Despike. |
| `MISSING_RUN` | The default run of consecutive 0.00 readings (4) that counts as missing data. |
| `MagFile` | One Grad601 file on a mag grid: cached readings, per-traverse `scales` and `shifts`, `local_points(grid, readings=None)` in grid-local metres and `points(grid)` in world coordinates. |
| `MagFileError` | Raised, naming the file and row, for a file that does not look like a Grad601 grid file. |
| `MagReadings` | A mag grid's readings in stored row order, with its `MagSetup` and the notes the steps wrote; what a mag stack runs on. |
| `MagSetup` | How a download was walked: traverse axis and starting corner, spacing, readings per metre, sensors, zigzag, flipped. `to_dict` and `from_dict` give the survey-JSON form. |
| `Traverse` | One file row with its `GridPlacement`, and whether its stored order is the reverse of walked. |
| `ZeroGrid` | Mag step: moves the whole grid's median to zero. |
| `bin_readings` | A frame's cells as the mean of the readings in each; NaN where none. |
| `clear_mag_cache` | Empties the cache of files read. |
| `default_mag_stack` | The step dicts a new mag grid starts with: Zero the grid on, Destripe and Despike off. |
| `display_centre` | The median of the finite values, 0.0 when none: the centre of a mag display range. |
| `fit_problems` | What does not fit between a file's shape and its grid, as sentences; empty when it fits. |
| `grid_map` | A mag grid's finished map: readings binned onto a frame, then filled as a GPR slice is. |
| `mark_missing` | A copy of the readings with NaN for each run of zeros at least `MISSING_RUN` long. |
| `missing_summary` | One sentence naming the traverses that hold missing readings. |
| `mosaic` | Several grid maps on one north-up lattice, overlaps averaged, NaN off every grid. |
| `read_grad601` | A file as a float64 array of traverses by readings, as written. |
| `sensor_direction_groups` | A group id per row: rows share one when they share a sensor and a walked direction. |
| `traverses` | Every row placed in its grid, with optional per-traverse scales and shifts. |
| `walked_direction` | Which way a row was walked, +1 or -1, from the setup. |

### `nsgeo.model`

The survey data model.

| Name | Purpose |
|---|---|
| `CUT_KEY_PREFIX` | The prefix (`cut:`) of a cut's key, which no line key can have. |
| `Cut` | A path drawn on a grid, in grid metres, whose vertical section the cube gives. |
| `Line` | One collected survey line; headers are eager, samples are lazy. `carries()` gives a GPS line's carry rows, one per hatch of `gap_flags()`; `real_carries` holds the windows of rows marked Real carry. |
| `Profile` | One channel of one radargram; its data is raw and never mutated. |
| `Site` | The grids, lines, step stacks, presets, saved cubes, slice sources and site view of a survey. |
| `TRIM_KINDS` | The kinds of a trimmed row: `spin` for a suggested spin filler, `yours` for the user's own. |
| `Trim` | A row of traces, by original trace number, taken out of a line or kept against a suggestion. |
| `add_trim` | Add a trim row to a line's trims; overlap with an existing trim is clipped off the new row. |
| `add_trim_pieces` | As `add_trim`, but every part the clip leaves is added as its own row, so a row straddling a smaller trim is trimmed on both sides. |
| `move_trim` | Move a trim row, clamped to its neighbours. |
| `remove_trim` | Take a trim row out. |
| `mostly_covered` | Whether more than half of a range lies inside the given rows. |
| `clear_profile_cache` | Drop the cached profiles. |
| `cut_key` | A cut's key from its id. |
| `cut_record` | A cut's section as a record (a cut has no trims). |
| `is_cut_key` | Whether a key names a cut rather than a line. |
| `kept_radargram` | A profile as a record of the line's kept traces, each column's original trace number in `trace_index`. |
| `raw_record` | A line's raw samples, trimmed traces included, for measuring only (the trim suggestions); never a product. |
| `line_record` | The gate: the record a product runs on, with a line's placement rules applied and its trimmed traces left out. |

### `nsgeo.geometry`

Coordinate frames and trace placement.

| Name | Purpose |
|---|---|
| `ANCHOR_ALL` | `TrackPlacement.anchor_on` for a line without RTK: every fix with a position places traces. |
| `ANCHOR_RTK` | `TrackPlacement.anchor_on` for a line with RTK: only RTK-fixed fixes place traces (the default). |
| `Grid` | A survey grid: origin, azimuth, size, CRS, default line spacing, and an optional velocity model and elevation setting. |
| `GridFit` | The result of fitting a grid to corner points. |
| `GridPlacement` | A line positioned parametrically within a grid frame. |
| `INSTRUMENTS` | The instrument names a `Grid` accepts, in order: `gpr`, `mag`. |
| `Placement` | How traces are positioned; the protocol placements satisfy. |
| `fit_grid_from_corners` | Least-squares rigid fit of grid-local metres to world coordinates. |
| `TrackPlacement` | A line placed along its GPS track. RTK-fixed fixes place traces, or every fix for a line without RTK (`anchor_on`), optionally smoothed (`smooth_m`); a dropout is bridged by a straight segment (`bridges`), the ends run on by wheel at the line's heading (`end_runs`), and `travel_shift` moves every trace forward along the walked path. `windows()` lists its anchor windows, and `not_carries` holds the windows of hatches the user called not a carry (`rejected_windows()` keeps those that are anchor windows; a pair that is not one, or any pair on a track without RTK or a line with no wheel, changes nothing). |
| `TrackFix` | One fix of a track: trace, projected x and y (NaN with no position), latitude and longitude as read, altitude, geoid height and quality. |
| `Bridge` | A dropout: the anchor trace before and after it and the straight distance between them. |
| `Carry` | One row of a GPS line's carries, a hatch (`Line.carries()`): the anchor traces either side, the anchor windows it spans, the GPS and wheel distances between its ends, and whether every window was rejected (`not_carries`) or marked real (`Line.real_carries`). |
| `anchor_rule` | Whether a `DzgLog` places on its RTK fixes (two or more) or on all its fixes. |
| `gps_length_note` | A note when a line's thinned GPS track and its wheel disagree on its length by more than 20 %. |
| `track_from_log` | Projects a `DzgLog` with an injected `to_xy(lon, lat)` into a `TrackPlacement`, anchored by `anchor_rule`. Raises `ValueError` when there is no position, or only one. |
| `ALONG_DEG` | 20 degrees: a line within this of the main direction runs along it. |
| `MIN_VOTE_M` | 1 m: a line whose first-to-last chord is shorter does not vote for the main direction. |
| `TrackFrame` | A fitted grid rectangle (origin, azimuth, `size_x`, `size_y`, `lined_up`); `as_grid(id, crs, spacing)` makes the `Grid`. |
| `fit_frame` | The rectangle around tracks: lined up with their main direction, half a spacing outside the outer lines or further to hold every trace, else the smallest rectangle around every trace. Raises `ValueError` for no tracks, a track with no finite point or a non-positive spacing. |
| `main_direction` | The axial azimuth in [0, 180) the tracks share (length-weighted, lines within `ALONG_DEG`), or `None` when they share none. |
| `measure_spacing` | The median gap between neighbouring along lines, or `None` with fewer than two or no main direction. |
| `metres_outside` | Metres of trace-to-trace steps whose midpoint lies outside a `Grid`, and whether any trace lies inside. |
| `MIN_GAP_M` | 0.5 m: a gap is a stretch of steps each longer than 10 usual steps that adds up to at least this. |
| `gap_steps` | Per step along a GPS line: is it part of a gap (a stretch of steps each longer than 10 usual steps, adding up to `MIN_GAP_M` or more). `ordinary` marks steps never counted as long, which break a run. |
| `CARRY_RATIO` | 2.0: a GPS carry needs the GPS distance between two anchors to be at least this many times the wheel's, and `MIN_GAP_M` more. |
| `carry_windows` | The `(i, j)` anchor-trace pairs that are GPS carries: not an RTK bridge, and only on a line with a wheel. `TrackPlacement` places a carry's traces by the wheel from the first anchor. |
| `SQUEEZE_FACTOR`, `SQUEEZE_MIN_TRACES` | 0.25 usual steps and 10 traces: the size of a squeezed stretch. |
| `squeezed` | Stretches `(first, last)` of at least 10 traces whose steps are each under a quarter of the usual step: the GPS barely moved while the wheel turned. |
| `usual_step` | The median step between neighbouring traces along a line. |
| `wheel_with_carries` | A GPS line's distance laid out by the wheel, one trace every 1 / traces per metre, with each gap step kept at its GPS length; and the gap flags; `gaps` gives the flags to use in place of the gap rule. `None` without a usable traces per metre. |
| `MeasuringAxis` | Metres along a line as fits, the tracer and migration measure them (`Line.measuring_axis()`): `metres` per trace, `carries` per step (a break no measurement reaches across, `crosses_carry(first, last)`), and `by_gps` for a GPS line measured by its GPS for want of traces per metre. |
| `GridRun`, `grid_run` | Which grid axis a grid-local track runs along (within `ALONG_DEG`; `None` at an angle or under `MIN_VOTE_M` long), its `direction` (+1/-1) and mean cross `offset`. |
| `RuledLine` | A line on its grid's ruler (`Line.ruled(grid)`): `axis`, `direction`, `offset`, `distance` per trace in metres on the ruler, and `carries` per step. A GPS line's is its projection on the axis it runs along, kept from turning back; its walked distance is untouched. |
| `monotonic_along` | A projection with no step against its direction: a backward or flat stretch is spread between its neighbours, one at the end runs on at the usual step. |
| `wheel_on_ruler` | `wheel_with_carries` re-based to start at a ruled distance and run the way the ruler runs; `None` where the wheel is. |
| `ToXY` | The projection a track is placed with: `(lon, lat)` arrays in degrees to `(x, y)` arrays in metres. |
| `END_LIMIT_M` | A start or end run longer than this many metres (2.0) is flagged. |

### `nsgeo.processing`

User-ordered processing steps. Nothing runs automatically.

| Name | Purpose |
|---|---|
| `ParamSpec` | One declared parameter of a step. |
| `REQUIRED` | Marks a parameter with no default. |
| `Radargram` | A radargram as the steps see it. |
| `STEP_GROUPS` | The groups a step menu is laid out in, in processing order. |
| `Step` | A pure function of (parameters, radargram). |
| `StepRefused` | The `ValueError` a stack raises when a step refuses its input; names the step. |
| `StepStack` | An ordered list of steps applied to a radargram. |
| `TIME_BASE_RADAR` | `"radar"`: times are on the radar's own clock. |
| `TIME_BASE_TIME_ZERO` | `"time_zero"`: times are measured from each line's first break. |
| `available_steps` | The names of the registered steps. |
| `build_step` | The one way to construct a step; validates its parameters. |
| `default_params` | Constructor parameters that have a real default. |
| `first_break_ns` | The radar-clock time of a radargram's first break, by the Time zero step's own rule. |
| `first_break_row_or_none` | The row of a radargram's first break by the Time zero step's own rule, or None when it has no signal. |
| `zero_crossing_ns` | The time of the zero crossing into a radargram's direct wave's first strong lobe, where Time zero's `zero_crossing` mode puts 0 ns; raises with the reason when the direct wave is missing, weak or clipped. |
| `zero_crossing_row` | The row nearest that zero crossing. |
| `get_step` | Look a step class up by name. |
| `grouped_steps` | The registered steps by group, in menu order. |
| `is_unipolar` | Whether a step's output has no negative side. |
| `nyquist_mhz` | Nyquist frequency in MHz for a sample interval in ns. |
| `param_problem` | Why a parameter value is refused (bounds, type, finiteness), or None when it is acceptable. |
| `param_visible` | Whether a parameter applies under the step's current mode (its `when`). |
| `required_params` | Parameters that must be collected before a step can be built. |
| `retime_ns` | A time on one clock, read on another: `t + (from_zero_ns - to_zero_ns)`. The one conversion rule between clocks. |
| `sets_time_zero` | Whether a list of step dicts has an enabled Time zero step. |
| `step_instrument` | Which instrument a step is for: `"gpr"` unless it says `"mag"`. |
| `step_title` | The human title a front end shows for a step. |
| `time_base_of` | `TIME_BASE_TIME_ZERO` when a list of step dicts sets a time zero, else `TIME_BASE_RADAR`. |

### `nsgeo.slices`

Time and depth slices: binning lines into a cube and cutting it, and composing
several grids' slices into one site view.

| Name | Purpose |
|---|---|
| `BACKGROUND_FRACTION` | The weakest fraction of populated cells that `background_level` averages. |
| `CoverageError` | A line cannot contribute to the requested cube. |
| `CubeBlock` | The covered cells of one travel direction, packed: cell ids, means and counts. |
| `CubeFrame` | An affine raster frame in world coordinates. |
| `Crossing` | Where a cut crosses a line: the line, the distance along the cut and along the line, and the sine of the angle there. |
| `CubeStoreError` | A cube file is missing, unreadable or not a cube. |
| `CurvaturePlan` | Where minimum curvature solves and its operator; solves any slice's values. |
| `FillWeights` | Where to fill and from which neighbours, with weights; applied to any slice's values. |
| `FinishSettings` | How a slice is finished: interpolation method and distances, then smoothing. |
| `DISPLAY_STEPS` | The steps a lines section leaves out of the slice preset: AGC and the three amplitude transforms. |
| `FIT_CLOSE_M` | How near a pick must sit to the surface to count as fitting: 2 cm. |
| `FIT_NEAR_M` | The looser fit distance, 5 cm. |
| `Footprint` | Where one grid lands on a site lattice: a window, and the bilinear taps of its pixels. |
| `GAIN_SMOOTH_NS` | The running mean that smooths a lines section's shared gain: 4 ns. |
| `HULL_MARGIN_M` | How far past the picks' convex hull a surface may reach: 0.3 m. |
| `IDW_MIN_DISTANCE_M` | The nearest distance inverse-distance joining uses, 5 cm, so a pick does not spike. |
| `JOIN_REACH_M` | How far from a pick the minimum-curvature join reaches: 2 m. |
| `JOINS` | The ways picks can be joined into a guide: `min_curvature`, `idw`. |
| `JUMP_M` | The depth step between neighbouring cells above which a surface mesh does not join them: 6 cm. |
| `LinesSection` | A section read from the lines a cut crosses: signed values on the drawn columns, the crossings and the lines crossed. |
| `LinePlan` | Everything about one line that does not change when the window moves. |
| `METHODS` | The interpolation methods: none, IDW, kriging, minimum curvature. |
| `MIN_SEAM_CELLS` | Populated cells a seam needs on each side. |
| `NEIGHBOURS_PER_QUADRANT` | How many nearest data cells each of the four quadrants contributes to a fill. |
| `NORMALISATION_METHODS` | The method names `normalise` accepts. |
| `OFFSET_SEARCH_M` | How far from a pick the strongest swing is sought when measuring the offset: 5 cm. |
| `Outlier` | A pick the surface does not honour, with its `reason`: `hole`, `edge` (the surface is held at the window's edge) or `far` (further than the window). |
| `PreparedLine` | One line, processed and transformed, ready to bin. |
| `PreparedVolume` | A cube turned into one body per reflection: the depth trend and geometry, with strength on demand by depth slab. |
| `Provenance` | What a reader needs to trust a cube. |
| `SEAM_WIDTH_SPACINGS` | A seam's width, in multiples of the pair's larger line spacing. |
| `CROP_MAX_DISTANCE_SPACINGS` | The most a section's max distance may be, in line spacings, for its minimum curvature to be solved on crops; above it the whole frame is solved. |
| `SECTION_MARGIN_SPACINGS` | How far a section's curvature crops reach round the cut, in line spacings. |
| `SECTION_PIECE_M` | The most of a cut one crop covers, in metres. |
| `Seam` | Two grids' facing strips, where their levels are compared. |
| `SectionColumns` | Where a section's columns sit along a cut and among the frame's cells, with their taps. |
| `SectionCrop` | A box of cells round one piece of a cut, and the columns it serves. |
| `SiteLattice` | A north-up pixel lattice in the site's CRS. |
| `SliceCube` | Binned amplitude over a frame and a z axis. |
| `SliceFill` | A planned fill, whichever method built it: what finishing a slice needs. |
| `SliceWindow` | A half-open level range, the unit a slice is cut from. |
| `SolveStopped` | A minimum-curvature solve gave up because it was asked to stop. |
| `Surface` | A built surface: depth, strength, the joined-picks guide, the region, the offset with its `offset_votes`, `offset_at_limit` and `offset_reliable` (False when at least half the votes sit on the search limit: a stronger reflection out of reach is likely pulling the surface, so check the picks; a sidelobe inside the search can still pull it unflagged), and the fit. |
| `SurfaceFit` | How a surface sits against its picks, every pick counted once: within 2 cm, within 5 cm, further, `at_edge` (held at the window's edge) or on a hole; and the outliers. |
| `SurfaceSettings` | How a surface is built: the join, the tracking window, the strength test and the smoothing. |
| `Taps` | Where world points sit among a frame's cells: nearest cell and bilinear weights. |
| `VolumeSettings` | How a volume is prepared: the RMS wave period, the sideways blur and the depth-trend window. |
| `VolumeStopped` | Preparing a volume gave up because its progress callback asked it to stop. |
| `WINDOW_M` | How far from a cut a line's traces are averaged into its column: 5 cm. |
| `ZAxis` | The cube's vertical axis, in two-way travel time. |
| `background_level` | The mean of the weakest `|values|` over populated cells. |
| `blend_columns` | A lines section's columns blended linearly onto the drawn columns, held half a spacing past the ends. |
| `bilinear_taps` | The taps of world points on a frame, for blending the four cells around each. |
| `build_cube` | Bin every line into a resident cube. |
| `build_surface` | Follow the reflection a set of picks names, leave holes where it fades, and report the fit. |
| `clear_north_up_plans` | Drop every cached north-up plan. |
| `compose_footprints` | Sample each grid over its own footprint and average the overlaps. |
| `covered_cells` | How many distinct in-frame cells the lines fall in; the size of a packed cube. |
| `covered_pixels` | About how many lattice pixels the grids' windows hold together at a pixel size. |
| `crossing_column` | One line's column at a crossing: the mean of its traces within the window, else the nearest trace. |
| `crossings` | Every crossing of a cut with lines' placed trace positions, sorted along the cut; never inside a trimmed run. |
| `curvature_margin_cells` | The crop margin, in cells, that a minimum-curvature section needs. |
| `depth_axis` | A uniform depth axis from time zero, and each depth's fractional source level, through a velocity model. |
| `edge_match_solve` | Per-grid gains from a weighted least squares over the seams. |
| `fill_levels` | Fill every level of a cube as the Slices panel does and write squared amplitude into an array. |
| `find_seams` | Every pair of grids with enough populated cells on each side of their seam. |
| `finest_fitting_cell` | The finest cell, rounded up to 0.01 m, at which the site draws in full under both size limits. |
| `finish_section` | Every level of a cube, finished and read along a section's columns, as the slice picture would show it. |
| `finish_slice` | Interpolate a slice's gaps, then smooth it. |
| `fitting_lattice` | The site lattice at the cell, doubled until it fits both a lattice-pixel limit and a covered-pixel limit. |
| `footprint` | The tight window around the inside points of a block of taps. |
| `frame_lattice` | The north-up lattice over a frame's own extent at any pixel; at the cell it reproduces an axis-aligned grid exactly. |
| `grid_axis` | The levels of the site axis inside one grid's time bounds. |
| `lines_section` | A cut's section from the lines it crosses: a column per crossing, divided by the shared gain, blended for drawing. |
| `limit_over_slices` | A display limit measured over every finite value in some slices. |
| `load_cube` | Read a cube written by `save_cube`. |
| `max_pool_counts` | Each count becomes the largest within a reach, so a preview pixel cannot skip a one-cell line. |
| `normalise` | An affine gain and offset per grid, by a named method, with any manual multiplier folded in. |
| `north_up_plans_nbytes` | Bytes the cached north-up plans hold, for the status line. |
| `npz_path` | Normalise a path to the `.npz` name the store writes. |
| `picks_span_an_area` | Whether picks are enough to join: at least three, not all on one line. |
| `plan_curvature` | Plan a minimum-curvature solve near the data, within a max distance of it. |
| `plan_fill` | Plan the interpolation of empty cells within a max distance of data. |
| `plan_line` | Precompute the resampling and grouping for one line. |
| `plan_section_curvature` | One minimum-curvature plan per crop of a cut, built once for every level. |
| `plan_windows` | Every window of a thickness, at a step. |
| `prepare_volume` | Take the RMS over a wave period, blur and balance a filled cube against its depth trend. |
| `resample_onto` | A line's samples, linear in time onto a section's axis as a cube bins them; blank outside the record. |
| `sample` | The bilinear blend of a slice at each tap, blank where the nearest cell is blank. |
| `sample_counts` | The largest corner count at each tap (the nearest cell's, for exact taps), so a line one cell wide stays visible. |
| `save_cube` | Write a cube to disk. |
| `seam_masks` | The cells of each of two frames within a width of the other's footprint. |
| `column_distances` | Distances of a section's columns along a path: 0, step, ... and the length. |
| `section_columns` | Columns half a cell apart along a path, with the pixel rule's taps. |
| `section_crops` | Boxes round a cut, each serving at most a piece of it. |
| `shared_gain` | The RMS over every sample of some lines at each level, smoothed by a running mean: a lines section's gain. |
| `shared_limit` | One display limit for the whole cube. |
| `site_axis` | The union of the grids' time bounds, clipped to a time range. |
| `slice_extent` | The world bounding box of a frame. |
| `smooth` | Gaussian smoothing along frame X and Y in metres; blanks stay blank. |
| `smoothing_reach_cells` | The smoothing kernel's radius in cells. |
| `solve_section_level` | One level solved by minimum curvature on a cut's crops and read along its columns. |
| `solve_section_level_whole` | One level solved by minimum curvature on the whole frame and read along a cut's columns. |
| `stretching_grids` | The grids whose omission alone lets the site draw at full detail under both size limits. |
| `stream_slice` | One slice, binned straight from the lines, holding no cube. |
| `surface_mesh` | Points, triangles and flat cell ids of a surface's kept cells, never joining cells that jump in depth. |
| `surface_volume` | `prepare_volume` without the sideways blur, the volume a surface is built on. |
| `to_north_up` | Resample a grid-local slice into a north-up raster, bilinear at the cell size. |
| `track_along` | The running distance along a line's trace positions. |
| `uses_crops` | Whether a section's max distance is small enough for its minimum curvature to be solved on crops. |
| `warm_north_up_plan` | Build and keep a frame's north-up plan, so its first `to_north_up` is one sample (safe off the GUI thread). |
| `window_depths_m` | A window in metres, through a velocity model. |
| `window_label` | A window's text label. |
| `window_m` | How far along a line a crossing's traces are averaged: 5 cm from the cut, at most half the line spacing. |
| `window_on` | A site window as a window on one grid's z axis. |
| `window_times_ns` | A window's first and last two-way time. |
| `without_display_steps` | A preset's steps without AGC and the amplitude transforms, and the names of those left out. |

### `nsgeo.project`

The survey definition file (`survey.nsgeo.json`).

| Name | Purpose |
|---|---|
| `MissingFile` | One file a site refers to that is not where it says: its kind (line or mag), its path as stored, where it was looked for, and a label. |
| `MissingFilesError` | A `ProjectError` raised by `load_site` naming every missing file at once (`missing`). |
| `ProjectError` | A survey definition file is malformed or unreadable. |
| `line_key` | The string a line is stored, keyed and looked up by. |
| `load_site` | Read a site from a survey definition file; `relocated` opens it with moved files at their new paths. Never writes the file. |
| `save_site` | Write a site to a survey definition file. |

### `nsgeo.relocate`

Finding a site's data files after they have moved (#317). Writes nothing.

| Name | Purpose |
|---|---|
| `Outcome` | What one point or search did: the files it found, the ones it refused and why, and names found more than once. |
| `Relocator` | Finds a site's missing files: `point` at one infers how its folder moved and finds the rest there; `search` a folder by name; `choose` one file. Its `found` goes to `load_site(relocated=...)`. |
| `folder_move` | How a folder moved, from one file's old and new paths; None when the file names differ. |
| `relocation_problem` | Why a candidate is not the same file as a missing one (format, readability, and the trace and sample, or traverse and reading, counts the site saved; for a site saved before those, the traces or traverses it refers to), or None. |

### `nsgeo.render`

Amplitude to pixels, with no Qt.

| Name | Purpose |
|---|---|
| `DEFAULT_COLORMAP` | The default colormap's name. |
| `FixedRange` | A user-chosen display limit. |
| `Normalizer` | The protocol that chooses a symmetric amplitude limit. |
| `PercentileClip` | A limit at a percentile of the absolute amplitude. |
| `RangeHistogram` | What `range_histogram` returns: the counts per bin and the shares of the values below and above the range. |
| `UNIPOLAR_COLORMAPS` | Names of the colormaps for data with no negative side. |
| `UnipolarClip` | A limit for data with no negative side. |
| `colormap` | A 256-entry RGB lookup table, by name. |
| `colormap_names` | The table names, optionally filtered by polarity. |
| `decimate_columns` | Block-mean along the trace axis to a maximum width. |
| `display_range` | The colour range for an array by one of QGIS's computed rules: minimum and maximum, cumulative cut, or mean ± standard deviations. |
| `fitted_stops` | A chosen number of colour stops that redraw a lookup table as closely as that many can, for cutting a ramp of hundreds of stops down to a few to drag. |
| `gradient_stops` | The fewest colour stops that redraw a lookup table by straight-line blending, for a GIS gradient editor. |
| `range_histogram` | An array's finite values counted in equal bins over a colour range, with the shares that fall below and above it, for the histogram behind a ramp's stops. |
| `row_envelope` | Per-row percentile of amplitude magnitude over the traces (strided above a cap), for showing headroom against the display limit. |
| `sample_stride` | The step of the strided subsample a clip measures a large array by; `limit_over_slices` takes the same values without joining its slices. |
| `section_rgba8` | A section's values to (H, W, 4) uint8, transparent wherever blank, in either polarity. |
| `to_index8` | Map amplitudes to 0..255, zero at 128. |
| `to_index8_unipolar` | Map 0..limit to 0..255. |
| `to_rgb8` | Amplitudes, a limit and a (256, 3) lookup table to an (H, W, 3) uint8 RGB array, mapped as `to_index8` does. |
| `to_rgba8` | Amplitudes, a limit and a lookup table to an (H, W, 4) uint8 RGBA array. Keyword-only `unipolar`: when true, maps as `to_index8_unipolar` does and alpha is 0 wherever the data is not finite; when false, maps as `to_rgb8` does, fully opaque. |

### `nsgeo.spectrum`

Each trace's amplitude spectrum in dB, for the Profile panel's Spectrum view.

| Name | Purpose |
|---|---|
| `trace_spectra` | `(n_freq, n_traces)` linear amplitude of each trace: mean removed, the first and last `TAPER_FRAC` faded with a cosine, zero-padded as the Bandpass step pads. A trace with any non-finite sample gives a NaN column. |
| `spectrum_size` | The number of frequency rows and the MHz between them for traces of a given length and sample interval. Raises `ValueError` for no samples or a sample interval that is not positive. |
| `to_db` | Amplitude in dB against the strongest finite value: 0 dB at the strongest, −∞ at zero, NaN kept; all NaN when nothing is positive. |
| `open_extent_mhz` | The frequency a spectrum view first opens down to: the highest row where the average over traces is no more than `OPEN_FLOOR_DB` below its peak, never under four rows, Nyquist when no trace has a spectrum. |
| `TAPER_FRAC` | The fraction of each trace faded at each end (0.1). |
| `OPEN_FLOOR_DB` | How far below its peak the average spectrum may fall and stay in the opening view (60 dB). |

### `nsgeo.elevation`

What a project stores for drawing a grid in elevation: the grid's setting and each line's ground. Working the ground out is `nsgeo.ground`.

| Name | Purpose |
|---|---|
| `ElevationSetting` | A grid's setting, kept on `Grid.elevation`: on or off, the source (a raster or GPS altitude), the raster's name, path, unit and datum, the fill distance and the antenna height. `read_key` is what the ground depends on. |
| `RASTER`, `GPS` | The two sources: `"raster"` and `"gps"`. |
| `UNITS` | Meters in one unit of a raster's heights: `"m"`, `"us-ft"`, `"ft"`. |
| `DEFAULT_FILL_M` | The fill distance a setting starts with (2.0 m). |
| `Ground` | A line's ground by trace, kept on `Line.ground`: the few traces that rebuild it, which traces were filled, its source and its stamp. `build` makes one from a height per trace; `at_traces` gives the heights back, NaN where there is none. |
| `REBUILD_M` | A stored ground rebuilds to within this (0.001 m). |
| `ground_stamp` | A hash of what places a line and of what a setting's ground depends on; a `Ground` whose stamp still matches belongs to the line. |

### `nsgeo.ground`

Working out the ground under each trace from plain numbers, and its slope; it never sees a raster file.

| Name | Purpose |
|---|---|
| `read_grounds` | The ground under every trace of one grid's lines, from a raster or from GPS altitude: smoothed, converted to meters, and filled from nearby ground for GPS. |
| `GroundRead` | One line's ground as read: a height and a filled flag per trace; `covered` when some trace has one. |
| `RasterReader` | The function a caller gives `read_grounds` to read a raster: points, their CRS and the fill distance to heights and which were filled. |
| `gps_problem` | Why GPS altitude cannot give a grid's lines a ground, or `""`. |
| `bilinear` | A raster's values at points between its cell centers. NaN where the point's own cell has no data or it is outside. |
| `nearest_within` | For each point, the value of the nearest source within a limit, NaN beyond it. |
| `smooth_ground` | The ground along a line smoothed by a weighted straight-line fit around each trace; a steady slope stays exact. |
| `RASTER_REACH_M`, `GPS_REACH_M` | How far either side the fit reaches: 1 m for a raster, 2 m for GPS altitude. |
| `steep_stretches`, `SteepStretch` | The parts of each line where the ground, measured along and between lines, is steeper than `STEEP`. |
| `STEEP`, `SLOPE_SPAN_M` | The gradient above which ground is steep (0.10), and about how far the slope is measured over (3 m). |
| `compare_sources`, `Agreement` | GPS altitude minus a raster over the traces both measured: the median, the spread and the count; `None` with too few. |
| `DISAGREE_M` | A median difference above this (0.25 m) means the two sources do not agree. |

### `nsgeo.velocity`

Wave velocity and time-to-depth conversion.

| Name | Purpose |
|---|---|
| `C_M_PER_NS` | The speed of light, in metres per nanosecond. |
| `VelocityModel` | A layered velocity model; converts time to depth (`depth_at`) and depth back to time (`time_at`). |
| `resolve_velocity` | The model for a line: line override, then grid, then header dielectric. |

### `nsgeo.velocity_display`

How a velocity is written for the user: in m/ns, or as relative dielectric permittivity, RDP = (c/v)². Display only; velocities are stored and applied in m/ns.

| Name | Purpose |
|---|---|
| `QUANTITY_VELOCITY`, `QUANTITY_RDP`, `QUANTITIES` | The two ways to show a velocity: `"velocity"` and `"rdp"`. |
| `VELOCITY_DECIMALS` | Decimals of m/ns in every velocity readout in the plugin (3). |
| `RDP_DECIMALS` | Decimals of RDP (1). |
| `check_quantity` | Raises `ValueError` unless its argument is one of `QUANTITIES`. |
| `rdp_from_velocity` | (c / v)²; raises `ValueError` for a velocity that is not positive and finite. |
| `velocity_text` | `v = 0.100 m/ns` or `RDP = 9.0`. |
| `velocity_number` | A velocity to `VELOCITY_DECIMALS`, no unit: `0.117`. |
| `rdp_number` | An RDP to `RDP_DECIMALS`: `6.6`. |
| `rdp_sigma` | The σ of the RDP a velocity implies: 2 · RDP · σv / v. |
| `same_velocity` | Whether two velocities read the same at `VELOCITY_DECIMALS`. |
| `velocity_fit_text` | A single fit's value at a fixed width, with no ±: `v = 0.101 m/ns` or `RDP =  8.8`. |

### `nsgeo.wavelength`

The wavelength at a line's centre frequency, for the Profile panel's velocity read-out: a ballpark of what the line can resolve. The frequency is measured on the raw record put through the line's enabled Bandpass steps and nothing else.

| Name | Purpose |
|---|---|
| `FLOOR_MHZ` | 50 MHz: frequencies below it are left out of the centre, so a slow drift ("wow") in a raw record cannot drag it down. |
| `enabled_bandpasses` | A stack's enabled Bandpass steps, in their order. |
| `measured_record` | A raw record put through the given bandpasses in turn (the record itself when there are none). Raises the bandpass's own `ValueError` when one refuses. |
| `centre_frequency_mhz` | The amplitude-weighted mean frequency of a radargram's average amplitude spectrum above `FLOOR_MHZ`, in MHz, over the traces that have one. None when none has one or nothing is left above the floor. |
| `wavelength_m` | λ = v / f in metres, for m/ns and MHz. Raises `ValueError` unless both are positive and finite. |
| `wavelength_text` | `λ 0.27 m`. |
| `wavelength_tip` | `Centre frequency 360 MHz (raw record + bandpass). Smallest you can resolve ≈ λ/2 = 0.10 m, a little more at depth`; without a bandpass it says `(raw record)`. |

### `nsgeo.destagger`

The destagger a grid's lines need, measured from the lines themselves: each line is compared with its neighbours walked the other way. A magnetometer grid's traverses are measured the same way, with their own tuning.

| Name | Purpose |
|---|---|
| `AXIS_FAILED` | The reason a line gets when its grid's value could not be measured. |
| `AxisResult` | One axis's grid value, its 95% spread in metres, the lines used, and the reason when it could not be measured. |
| `DestaggerResult` | The result per axis and per line. |
| `EnvelopeBins` | An envelope averaged into time bins, with the time of bin 0 and the bin spacing. |
| `GPR_TUNING` | Measure's numbers for GPR lines, tuned on the GPS survey's Grids 1 and 2. |
| `GPS` | The kind of a GPS line: Measure reads it apart from tape lines. |
| `LineResult` | One line's status, value for its Destagger cell (None when not measured) and reason. |
| `LineStatus` | Grid value, own value, changes partway along, no clear match, or not measured. |
| `MAG_TUNING` | Measure's numbers for magnetometer traverses, tuned on six Grad601 grids. |
| `MagLine` | One magnetometer traverse to measure: its readings in walked order (NaN where missing) and its place on the grid's ruler at destagger 0. |
| `MeasureLine` | One line to measure: its bins, its placement as shown now, and its DZT header. |
| `MeasureStopped` | Raised when the caller's `should_stop` returns True. |
| `NO_NEIGHBOUR` | The reason a line gets when no line walked the other way lies beside it. |
| `TAPE` | The kind of a tape line, the default of a `MeasureLine`. |
| `Tuning` | The numbers Measure was tuned with for one kind of instrument: end trim, filter lengths, how clear a match must be, and the per-line thresholds. |
| `envelope_bins` | Dewow, background removal, analytic envelope, then 8-sample time bins, for one channel's samples. |
| `measure_destagger` | The grid value per axis, and each line's result, for a set of placed lines: its own value when it is clearly off on its own, otherwise the grid value. |
| `measure_mag` | `measure_destagger` for magnetometer traverses, with `MAG_TUNING`. |
| `one_way_result` | What `measure_destagger` gives when no axis was walked both ways, from the placements alone, so no line need be read; None when some axis was. |
| `traverse_lines` | A mag file's traverses as `MagLine`s: its readings, never its cleanup steps, placed as given at destagger 0. |

### `nsgeo.hyperbola_trace`

Trace a diffraction hyperbola from a box, as dots on the outer edge of its top band: the zero crossing into the band's first strong lobe.

| Name | Purpose |
|---|---|
| `TraceBox` | The box: first and last trace, earliest and latest time on the clock the fit uses. |
| `trace_hyperbola` | The strongest hyperbola in a box as at most `MAX_DOTS` `(trace, time)` dots, the apex-nearest first, ready for `fit_hyperbola`. Each dot is the zero crossing into the band's first strong lobe, chosen once from the stack along the hyperbola of the traces near its apex (so a bigger box does not change it), looked for only in a narrow window around where that lobe is expected on each trace (none there, no dot) and read between samples by linear interpolation; no dot is kept a lobe away from the rest. It takes no Time zero fraction. Raises `ValueError` with a plain reason when the box is too small, too big, empty (no hyperbola, including when the fit's apex lies outside the dots), too faint, leaves too few points, or leaves dots too flat to give a velocity. |
| `MAX_DOTS` | The most dots one trace returns (10). |
| `MIN_DOTS` | The fewest dots a trace may leave after cleaning (4). |
| `MAX_BOX_CELLS` | The largest box, in traces times samples, that is traced. |
| `V_MIN_M_NS` | The slowest velocity the trace looks for (0.03 m/ns). |
| `V_MAX_M_NS` | The fastest velocity the trace looks for (0.30 m/ns). |

### `nsgeo.velocity_fit`

Radar velocity from a diffraction hyperbola, with its standard error.

| Name | Purpose |
|---|---|
| `HyperbolaFit` | A fitted hyperbola: apex position, apex time, velocity, velocity standard error, RMS residual and point count, and the antenna separation and lead it was fitted with. |
| `fit_hyperbola` | Least-squares hyperbola through points in metres and nanoseconds; scans the apex near a guess. With an antenna separation (keyword `antsep_m`) and a lead (`lead_ns`, the time from transmission to 0 ns) it fits the two-leg travel time; with both 0, the zero-offset hyperbola. Raises `ValueError` when no physical fit exists. |
| `fit_lead_ns` | The lead of a line's clock: the air wave's time across the antenna separation under a Time zero step, else 0. |
| `two_leg_time_ns` | Time from transmission to reception for a point reflector under a transmitter and receiver a separation apart. |
| `MAX_ANTSEP_M` | The largest antenna separation a fit takes, in metres (5). |
| `hyperbola_time` | Two-way time in nanoseconds of a fitted hyperbola at given positions in metres, in the fit's own model; the one statement of the model outside the solver, for drawing a fit. |
| `hyperbola_sample_x` | Positions in metres to draw a fitted hyperbola through: even in its own sinh parameter, so they crowd at the bend however long the line, with the apex among them. |
| `fit_number` | N of a stored fit's id `fit-N`, and 0 for any other id; a line's next fit id is one above the highest it has used. |
| `StoredFit` | A fit as persisted on a `Line`: trace indices not metres, with the clicked points (radar-clock times), the zero, antenna separation and lead its numbers were measured with, and a UTC timestamp, so several fits can later feed a Dix conversion. `to_dict` and `from_dict` give the survey-JSON form. |
| `refit` | A stored fit's clicked points fitted again with times measured from a given radar-clock zero. Raises `ValueError` as `fit_hyperbola` does, and `CROSSES_CARRY_FIT` when the points lie either side of a carry. |
| `CROSSES_CARRY_FIT` | Why a saved fit across a carry gives no velocity: "crosses a carry, so it cannot be measured". |
| `fit_crosses_carry` | Whether a stored fit's points (less any left out) lie either side of a carry, given the line's carry flags; needs no time zero. The rule `refit` refuses by. |
| `fit_at_zero` | A stored fit measured from a given zero with a given ruler, antenna separation and lead: always its points refitted, so a fit made on one ruler reads true on another. Raises `ValueError` when the refit fails or the points cross a carry. |
| `radar_clock_note` | The note for a fit made on the radar's own clock when the first break is more than half a sample from zero; says what the velocity would be from the first break, in m/ns or as RDP (keyword `quantity`). |
| `applied_fit_note` | Says so when a velocity applied from a fit is no longer what that fit measures. |
| `unusable_fit_note` | The text for a stored fit that cannot be measured again, with the reason. |
| `poorly_constrained` | Whether a fit's standard error is over a fifth of its velocity: strictly greater, so exactly 0.2 is not flagged. |
| `POORLY_CONSTRAINED_RATIO` | The fraction `poorly_constrained` tests against (0.2). |

### `nsgeo.velocity_source`

Where a line's or a grid's velocity came from: the saved fits that made it.

| Name | Purpose |
|---|---|
| `VelocitySource` | The record on a `Line` or `Grid`: how the velocity was made (`fit` or `mean`; an older file's `weighted mean` still loads), its member fits, the velocity and its standard error, and when it was applied. `from_fits` builds it (the plain mean and its standard error for several fits), `is_average` is true for `mean` and old `weighted mean` records, `summary` names it, `to_dict` and `from_dict` give the survey-JSON form. |
| `SourceFit` | One member of a record: the line key, fit id and `fitted_at` that identify the fit, and a copy of its numbers (t0, velocity, standard error, zero) as used, so the record holds after the fit is deleted or its line changes. `of` copies a `StoredFit`. |
| `METHOD_FIT`, `METHOD_MEAN`, `METHOD_WEIGHTED_MEAN` | The ways a record's velocity is made: one picked fit, the plain mean of several, or (read from older files, never written) their inverse-variance mean. |

### `nsgeo.velocity_spread`

How much a set of hyperbola fits scatter, in place of each fit's own optimistic standard error.

| Name | Purpose |
|---|---|
| `Spread` | The mean, sample SD, standard error (SD over root n) and range of some velocities; SD and standard error are `None` for one value. |
| `fit_spread` | The `Spread` of a list of values. Raises `ValueError` for none, or one that is not finite. |
| `far_from_others` | The keys whose value lies more than `far_limit` sample SDs from the mean of all the other values (others taken by position, so equal values count separately). When the others have no spread, any differing value is far. Fewer than `FAR_MIN_FITS` values give an empty set. |
| `far_limit` | How many sample SDs from the others' mean a fit must lie to be far, given the number of others: the 95% prediction interval for one more fit like the others (3.56 with 4 others, 2.17 with 18). Raises `ValueError` for fewer than 2 others. |
| `FAR_MIN_FITS` | The far-from-others rule needs at least 5 fits. |
| `ApexTrend` | A least-squares line of velocity against apex time: slope and its error (m/ns per ns), the shallowest and deepest apex, and the line's velocity at each. `clear` is true when the slope is over `trend_limit(n)` times its error; `n` is the number of points. |
| `apex_trend` | Fits `(apex_ns, v)` pairs by ordinary least squares; `None` with fewer than `TREND_MIN_FITS` pairs or when every apex time is equal. |
| `trend_limit` | How many standard errors a slope must exceed to be clear, given the number of points: the 95% two-sided Student's t for n - 2 degrees of freedom (4.30 with 4 points, 2.11 with 19). Raises `ValueError` for fewer than 3 points. |
| `TREND_MIN_FITS` | The trend rule needs at least 4 fits. |

### `nsgeo.vtkxml`

Streaming VTK XML writers, numpy only, for files ParaView opens directly.

| Name | Purpose |
|---|---|
| `write_image_data` | Writes float32 point arrays on a regular grid (`.vti`), each array fed as chunks so a volume never sits in memory whole. Written to a `.part` file and renamed; an array of the wrong length raises `ValueError` and leaves no file. Returns the bytes written. |
| `write_poly_data` | Writes points, point arrays and vertex, line and polygon cells (`.vtp`). An empty point set is a valid file. Returns the bytes written. |
| `image_data_bytes` | The exact payload `write_image_data` will write for a shape and array count, plus a fixed 4096-byte header allowance. |

### `nsgeo.suggest`

Finds the traces a crew's wheel spin leaves behind, from the raw record alone, numpy only.

| Name | Purpose |
|---|---|
| `Suggestion` | A stretch `first`..`last` (inclusive, original trace numbers) that looks like spin filler, with the `reason` to show. |
| `find_repeats` | The suggestions for a raw record: runs of quiet steps (each change between neighbouring traces under `REPEAT_FACTOR` of the median), bridged, with edges snapped to operator marks and overlapping GPS squeezes merged in. A squeeze on its own is a suggestion too. Given the header's `traces_per_metre`, every suggestion spans at least `min_spin_traces` of them. |
| `min_spin_traces` | The fewest traces a suggestion may span: `MIN_GAP_M` of the wheel's traces, rounded up (30 at 60 traces/m), never fewer than `REPEAT_MIN_TRACES`, which is the whole rule for a line with no usable traces per metre. A spin fills a carry, and a carry is a gap only at `MIN_GAP_M`. |
| `step_change` | Per step, `‖xᵢ₊₁ − xᵢ‖ / ‖xᵢ‖` over the rows from `skip_rows` down with the mean trace removed; `n_traces - 1` long. |
| `skip_rows_for` | The rows to skip: the raw record's first break plus `SKIP_BELOW_BREAK`. |
| `REPEAT_FACTOR` | 0.35: a step is quiet under this fraction of the median change. |
| `REPEAT_MIN_TRACES` | 10: the quiet steps a run needs, and the fewest traces a suggestion may span. |
| `REPEAT_BRIDGE` | 2: loud steps a run may bridge. |
| `MARK_SNAP` | 3: an edge this close (in traces) to an operator mark snaps to it. |
| `SKIP_BELOW_BREAK` | 10 rows below the first break are kept out of the measure too. |
