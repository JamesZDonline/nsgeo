# Getting started with nsgeo

nsgeo is a QGIS plugin for processing GPR surveys in their map context. You import
radar files (GSSI DZT, Sensors & Software DT1, MALÅ or SEG-Y) into a grid placed
on the map, or along the GPS track they were walked, then view and process each
profile while the map shows where you are on the line. You can also pick
reflections, build time and depth slices across a grid, and see surfaces built
from your picks in 3-D. It also maps magnetometer grids from Bartington Grad601
files.

This guide covers nsgeo 0.5.0. It is **experimental**, so keep
backups of your site folders. You need QGIS 3.40 to 3.44, or QGIS 4.x. You do not
need to install anything else.

1. [Install](#1-install)
2. [The toolbar and the panels](#2-the-toolbar-and-the-panels)
3. [A first session](#3-a-first-session)
4. [Where your data lives](#4-where-your-data-lives)
5. [Known issues in 0.5.0](#5-known-issues-in-050)
6. [Reporting a problem](#6-reporting-a-problem)

---

## 1. Install

### Windows

1. Download `nsgeo_qgis-0.5.0.zip` from the
   [Releases page](https://github.com/JamesZDonline/nsgeo/releases). It is listed
   under **Assets**. Download that file, not the *Source code* downloads listed
   beside it, which will not install. Do not unzip it, because QGIS installs the
   zip file as it is.
2. In QGIS, open **Plugins → Manage and Install Plugins…** and choose **Install
   from ZIP** on the left.
3. Click the **…** button next to **ZIP file**, choose the zip, and click
   **Install Plugin**.
4. QGIS shows a **Security warning**: *"Installing a plugin from an untrusted
   source can harm your computer. Only continue if you received the plugin from a
   source you trust."* QGIS warns like this about plugins installed from a zip
   rather than from its own plugin list. Click **Yes** if the zip came from the
   Releases page above or from a colleague you trust.
5. When QGIS reports *Plugin installed successfully*, close the Plugins window
   and **restart QGIS**: close it completely and open it again.
6. To check the install, choose **Plugins → nsgeo → About nsgeo**. The message
   bar above the map should show `plugin 0.5.0 · core 0.5.0 · build`, followed by
   a 12-character code.

Restarting matters. Until QGIS restarts, it can keep parts of an earlier nsgeo
in memory, and old and new parts mixed together can misbehave in ways that are
hard to diagnose.

If the nsgeo toolbar is missing after the restart, open **Plugins → Manage and
Install Plugins… → Installed** and tick **nsgeo**.

### macOS (untested)

The steps are the same, from the **Plugins** menu inside QGIS. Safari unzips
downloads by itself, leaving a folder where QGIS needs the zip file, so turn off
**Open "safe" files after downloading** in Safari's **Settings → General** before
you download, or use another browser. nsgeo 0.5.0 has not been tried on a Mac.
If you try it, please report what happens, whether it works or not (see
[Reporting a problem](#6-reporting-a-problem)).

### Linux

The steps are the same. Every release is checked by installing its zip into
QGIS 3.40, QGIS 3.44 and QGIS 4.2 on Linux.

### Upgrading

Install the new zip exactly as above. QGIS replaces the old version. Then
**restart QGIS** and check **Plugins → nsgeo → About nsgeo** for the new
version number. Upgrading does not touch your site folders: nsgeo 0.5.0 opens
a site made with any earlier version, and converts nothing in it.

**A site that uses something new in 0.5.0 does not open in 0.4.0.** nsgeo saves
such a site with a newer schema version in `survey.nsgeo.json`, and 0.4.0
refuses to open it rather than drop what it cannot read the next time it saves.
A site that uses none of these still saves as before, and still opens in 0.4.0:

- a grid velocity worked out from saved fits (schema version 3);
- GPS lines, or trimmed traces (4);
- magnetometer grids or files (5);
- GPS lines placed without RTK, or smoothed (6);
- a velocity average applied by 0.5.0 (7);
- an antenna separation on a line or a fit (8).

So update nsgeo on every computer that opens the site. In the same way, a site
with cuts saves as schema version 2, and 0.3.0 refuses to open it.

**Coming from 0.3.0 or earlier?** The first time nsgeo opens such a site, the
picks table gains a `zero_ns` column. Nothing is converted: a pick with no zero
was measured on the radar's clock, and keeps reading that way. If the site has
picks, nsgeo also puts any pick that had drifted off its line back onto it, with
its depth at the line's current velocity, and the message bar says how many
picks it updated. Do not reopen the site in 0.3.0 afterwards: 0.3.0 drops the
`zero_ns` column, and a pick made or moved on a profile that Time zero
relabelled would then read 0.5 to 1.5 ns off.

A cube saved before 0.4.0, whose preset has a Time zero step, comes back
shifted by the median line zero when you restore it, so its slices sit at the
depths they showed before, and the Map panel says so. A cube whose preset
has gained or lost Time zero since it was saved comes back the same way, and
the Map panel's Warnings says by how much.

### Uninstalling

Open **Plugins → Manage and Install Plugins… → Installed**, select **nsgeo**,
and click **Uninstall Plugin**. This removes the plugin only. Your site folders
stay exactly where they are.

---

## 2. The toolbar and the panels

### The nsgeo toolbar

| Button | What it does |
|---|---|
| **New site…** | Starts a new site in a folder you choose. |
| **Open site…** | Opens an existing site by its `survey.nsgeo.json` file. |
| **Save site** | Saves the site (see [Where your data lives](#4-where-your-data-lives)). |
| **Add grid…** | Places a new grid on the map. |
| **Add data ▾** | Adds survey data to the site. **GPR…** opens one dialog with a **Place lines by: Grid \| GPS** switch: GPR files placed by a grid's tapes (see [Step 3](#step-3-import-radar-files)), or placed along their GPS tracks (see [Step 3a](#step-3a-import-gps-lines)). **Magnetometer…** adds Bartington Grad601 grid files to magnetometer grids (see [Step 11](#step-11-magnetometer-grids)). |
| **Pick** | Turns pick mode on and off. Click the profile to make a pick. |
| **Velocity** | Turns velocity mode on and off. Click a diffraction hyperbola on the profile, or drag a box around it to trace it, to measure the radar velocity from it. Ctrl+click (Cmd+click on a Mac) does the same with velocity mode off. |
| **Cut** | Turns cut mode on and off. Click points on a grid to draw a line, and the profile shows the vertical section beneath it (see [Step 8](#step-8-draw-a-cut)). |
| **3D Analysis ▾** | The 3-D tools. **Surface from picks…** makes a surface from the picks you have selected on the map (see [Making a surface from picks](#making-a-surface-from-picks)). **3D view** opens QGIS's 3-D view of the grid the Map panel shows: its picks at their depths and its surfaces, with depth stretched (see [The 3D view](#the-3d-view)). **Export for ParaView…** writes one grid's volume for ParaView (see [Step 9](#step-9-export-for-paraview)). |
| **Panels ▾** | Shows or hides each nsgeo panel, and switches layouts (see [The panels](#the-panels)). |

**Save site**, **Add grid…**, **Add data**, **Cut** and **3D Analysis** stay greyed
out until a site is open, and **Pick** and **Velocity** until a line is open.

### The panels

QGIS docks the nsgeo panels around the map. You can drag, float or close them like
any other QGIS panel.

- **nsgeo Survey** (left) lists the site, its grids and the lines in each grid. A site
  with magnetometer grids lists a **GPR** section and a **Magnetometer** section
  under the site, each holding its own grids. Click a section row to turn **nsgeo
  Map** to that page; it does nothing else. Click a line to open it. Right-click a grid for **Edit grid…**, **Edit
  lines…**, **Add GPR data…**, **Set velocity…** and **Remove grid**, which
  removes the grid along with its lines. **Edit lines…** is greyed out while the
  grid has no lines. Right-click a line for **Open**, **Edit line…**, **Set
  velocity override…**, **Move to grid** and **Remove line from site**. To work
  on several lines at once, Ctrl-click (⌘-click on a Mac) or Shift-click to
  select them. Press Delete to remove them, or right-click the selection. Lines
  on one grid offer **Edit N lines…**. Any lines offer **Move N lines to grid**
  and **Remove N lines from site**. Removing never deletes the DZT files, and
  the site file isn't changed until you choose **Save site**. A magnetometer grid
  has its own row, with one file row under it once a file is imported. Click
  either to show the grid on the **nsgeo Map** panel's Magnetometer page.
  Right-click the grid for **Edit grid…**, **Edit lines…** (enabled once a file
  is imported), **Add magnetometer data…** and **Remove grid**, or the file row for
  **Edit lines…**, **Change setup…** and **Remove file from site**, which never
  deletes the `.dat` file.
- **nsgeo Profile** (bottom) shows the open line's radargram. Its title names the
  line and its trace count. The **Display gain** slider and the colour table
  change only how the profile looks, never the data. Every line on a grid is
  drawn against the grid's length, with the low end on the left, so a line that
  was walked the other way is shown mirrored. A line shorter than the grid
  leaves hatched blank space. Zoom and pan stay on the same stretch of ground
  when another line on the same grid, parallel to it and walked in either
  direction, opens or is hovered on the map, and they come back after a glance
  at a cross-line. **Fit** is a button with a menu (**Fit**, **Fit width** and
  **Fit height**): it shows the whole grid length and the whole record, or just
  one of the two, and the button repeats whichever you picked last. **1:1**
  shows true scale, a metre down as long as a metre along the line, at the
  line's velocity; it is greyed out where the line has no velocity or no
  distance along it. **Trim traces**, after **1:1**, cuts spin filler out of the
  line (see [Trimming traces](#trimming-traces)); it is greyed out until a line is
  open. The
  **Show slice band** checkbox, next to the colormap,
  hides or shows the depth window of the slice on the profile. Click an axis
  beside the profile to show it in ns, samples or metres of depth. The read-out
  above the profile gives the position under the pointer in those units, and the
  length of the stretch while you drag a selection. The arrow under the
  distance axis shows which way the line was walked. The mouse wheel zooms; hold
  **Ctrl** (**Cmd** on a Mac) to zoom along the line only, or **Shift** to zoom
  in time only. Dragging with the middle button pans.
- **nsgeo Processing** (right) holds the processing steps for the open line:
  **Add step**, **Remove**, **↑** and **↓**, **View** (**Difference** and
  **Spectrum**), **Apply to grid…** and **Presets**.
- **nsgeo Map** (right) holds the slices and the magnetometer maps. When the site
  has both GPR and magnetometer grids, two tabs at the top, **GPR** and
  **Magnetometer**, switch its page; with only one kind of grid there are no
  tabs. The **GPR** page builds time and depth slices across a grid. The first
  time nsgeo starts, the panel sits as a tab behind **nsgeo Processing**. The
  **Magnetometer** page maps a magnetometer grid, or every magnetometer grid that
  holds a file: **This grid** and **Whole site** choose what is drawn. The map is
  drawn as the layer **Mag (live preview)**, and it stays drawn when the GPR page
  is showing. Click a magnetometer grid in **nsgeo Survey** to show it on the
  Magnetometer page; click a GPR grid or line to switch back to the GPR page.
  Clicking the **GPR** or **Magnetometer** section row turns to that page as you
  left it. A click never opens the panel once you have closed it: it turns the
  page, so the panel opens on what you clicked last when you bring it back.
- **nsgeo Surfaces** (right) lists the surfaces you have made from picks, and
  shows how well each one fits. It sits as a tab beside **nsgeo Map**.

**Panels ▾** on the nsgeo toolbar ticks each panel that is open, including one
sitting behind another tab. Tick a panel to bring it back in front, or untick it
to close it. Below the ticks are four layouts:

- **Profile work** keeps **nsgeo Survey** and **nsgeo Profile**, and closes
  Processing, Map and Surfaces.
- **Map work** keeps **nsgeo Survey** and **nsgeo Map**, and closes Profile,
  Processing and Surfaces.
- **Show all** opens all five again.
- **Default layout** puts nsgeo's panels back in their places: Survey on the left,
  Profile at the bottom, the rest as tabs on the right. A panel that is closed
  stays closed.

Apart from Default layout, a layout only opens and closes panels: each one
comes back at the size and in the place you left it. Every layout, Default layout
included, leaves QGIS's own panels alone. **View → Panels** works too. The toolbar is under **View → Toolbars → nsgeo**.

**Set velocity override…** on a line's right-click menu sets or clears that line's
own velocity. It also lists the velocity fits you have measured on the line, and
you can apply one of them as the override. Without an override, the line uses its
grid's velocity (right-click the grid, then **Set velocity…**). If the grid has
none either, it uses the dielectric in its file header. The profile names the
source next to the velocity, for example `v = 0.080 m/ns (header ε 14)`. Click the
velocity and choose **Relative permittivity (RDP)** to show it as `RDP = 14.0 (header
ε 14)` instead, or **Velocity (m/ns)** to go back. Velocity mode's read-outs follow
the same choice, and it is kept for your next session.

Once the line's samples are loaded, the velocity is followed by the wavelength, as
in `v = 0.080 m/ns · λ 0.21 m (header ε 14)`. It is a ballpark of what the line can
resolve, worked out at the centre frequency of the line's raw record put through
its ticked Bandpass steps, and nothing else. On raw data from a 350 MHz antenna that
centre lands near 350 MHz. A bandpass moves it, wherever it sits in the list; the
other steps, pan and zoom do not. Its tooltip gives that frequency and the smallest
thing you can resolve, about λ/2. Deeper reflections come back at somewhat lower
frequencies, so resolution there is a little coarser. A cut shows no wavelength.

**Set velocity…** on a grid's right-click menu opens the grid's velocity dialog.
It lists every velocity fit saved on the grid's lines, with the line each one is
on. Each fit is listed with its apex time, its velocity and its relative
permittivity (RDP). A single fit has no ± of its own. A fit can carry a flag:
**far from the other fits** when its velocity lies outside the range that 95 in
100 fits like the others would fall in, or **poorly constrained** when its
points leave its velocity uncertain. With few fits that range is wider: about
3.6 standard deviations from the others' average at five fits listed, falling
to about 2.2 at twenty. Five or more fits must be listed before any is flagged
far. Tick the fits you want and click **Use average**: the box takes their plain
mean, and each fit counts once. With three or more ticked, the average's ± and
the range of velocities come from how far the fits scatter from one another.
With four or more ticked, the dialog also checks for a change with depth. It
warns when velocity clearly rises or falls with apex time, which can mean the
ground is layered. It warns only when the rise or fall is larger than scatter
alone would give 95 times in 100, which takes a steeper change when there are
few fits. With two or three ticked it says there are too few fits to check.
You can also click one fit to use its velocity,
or type a number. **Apply** sets the grid's velocity, and the grid remembers
which fits it came from: the Survey panel shows, for example,
`v 0.090 (average of 6 fits)`. Slices and cuts on the grid use the grid's
velocity. Lines with their own override are starred, and **Apply** leaves their
overrides alone. A line's **Set velocity override…** has the same ticks and
**Use average** over that line's fits.
**Export CSV…** saves the table, one row per fit, for a spreadsheet: the line, the
fit, its apex time, trace and distance, v, RDP, rms, points and the flag.

In either dialog, selecting a fit shows it in the Profile panel, so you can
check a suspicious one against the data. Its line is shown, as a preview
(`PREVIEW:` in the panel's title) when it is not the line you have open, with
the fit's curve drawn bold. The view is framed on the fit: the whole record
down, as **Fit height** shows it, and across at 1:1 for the fit's own velocity,
centred on its apex. When you step through the rows with the arrow keys, the
panel waits until you stop for a quarter of a second before it switches line.
While the dialog is open you can pan and zoom the Profile panel: the mouse
wheel (with Ctrl or Shift for one direction), a middle-button drag, and **Fit**
and **1:1**. Nothing else on the profile responds until the dialog closes: no
picks, velocity points or trimming, and no other line opens. The map, the other
panels and the toolbars wait too, as for any dialog that needs an answer.
Closing the dialog puts back the line you had open, with its zoom and any
velocity points you had not yet saved.

**Antenna separation.** A radar's transmitter and receiver sit a short way
apart, so the pulse reaches a shallow reflector along two slanted paths. A
hyperbola fitted as if they were in one place then reads too fast. Both velocity
dialogs have an **Antenna separation (m)** field: type your antenna's
transmitter–receiver separation, from its manual, and click **Set** beside it.
**Set** saves it at once, on the line or on every line on the grid, without
waiting for **Apply**, and **Cancel** does not undo it. The fits listed are
measured again with it: a shallow fit reads slower, and a deep one hardly
changes. A velocity you have already applied is never changed for you; the
dialog says, for example, `applied 0.100; now measures 0.095` beside the fit
it came from. The note beside the field says where the value came from: the
file's header, set by you, or `0 m, not set`, which fits exactly as before. When
the grid's lines differ, its field shows `mixed` until you set one value on them
all. A site with a separation set is saved in a form that earlier versions of
nsgeo refuse to open, so they cannot drop it.

A DZT converted from pulseEKKO data names no antenna, but its header text keeps
the survey's frequency and antenna separation. The velocity dialogs and the Add
step dialog show the frequency (`Antenna: not specified, 500 MHz from the header
text`), and a line you import takes its separation from the header. Lines that
were already in a site keep 0 m, so no saved velocity moves; their dialog offers
the header's value instead (`0.230 m from the file's header — Set to use it`).
Lines in the other formats (DT1, MALÅ, SEG-Y) start unset: set their separation
in the dialog.

With a **Time zero** step, 0 ns is the direct wave, which crosses the
separation to the receiver a little after the pulse leaves. The fit adds that
time back, so its times count from the pulse leaving the antenna. Without a Time
zero step, 0 ns is the radar's own zero and nothing is added. Velocity mode in
the Profile panel, and the saved fits it draws, use the line's separation too;
the read-out then ends with, for example, `· separation 0.23 m`.

---

## 3. A first session

This walks through a whole session once: site, grid, lines, profile,
processing, a pick and slices.

### Before you start

- Make a new, empty folder for the site. Everything nsgeo writes goes into it.
- Grids use a projected coordinate reference system (CRS) in metres, such as your
  UTM zone, never latitude and longitude or feet. You do not have to choose one:
  the grid window picks a suitable one for you (see Step 2), starting from the
  project's CRS. To choose it yourself, pick it in the grid window's **CRS** box.
  (If the site already has grids, their CRS comes before the project's.)

### Step 1: New site

Click **New site…** and choose the empty folder. nsgeo writes `survey.nsgeo.json`
into it, and the site appears in **nsgeo Survey** under the folder's name.

Now copy your radar files into the site folder. A subfolder is fine. Keep each
DZT's DZX file beside it, so its marks are read too. Keep each DT1's HD file
beside it as well: the HD is the DT1's header, and nsgeo cannot read a DT1
without it. The same goes for a MALÅ line's RAD file, beside its RD3 or RD7, and its COR
file, which holds its GPS positions. A SEG-Y line is a
single file with nothing beside it. Keeping the radar files inside the site folder lets the whole site move as one folder (see
[Where your data lives](#4-where-your-data-lives)).

### Step 2: Place a grid

nsgeo imports lines into a grid, so have a grid ready. Click **Add grid…**
(or right-click the site in **nsgeo Survey**), or make one from Add data with
**New GPR grid…** (see Step 3). The **New grid** window opens. It
stays open while you work on the map, and the map shows what you have entered so
far (see [What the map shows](#what-the-map-shows)). A new grid given no
corners is centred on the middle of the map view, square to north. That is only
a stand-in: **Edit grid…** places it properly later, and its tape lines move
with it.

1. Type an **Id** for the grid.
2. Fill the **Corners** table. It has four rows, clockwise from the origin: **origin**,
   **+Y**, **+X+Y** and **+X**. Fill as many as you have, and any of these ways in any mix:
   - **Type** a corner's two coordinates. Choose the CRS they are in with
     **Corners in** first (it can be latitude and longitude, such as GPS
     readings). The **from** column says `typed`.
   - **Pick** a corner on the map. The window hides, and the message bar names the
     corner to click. Click the map, and the window comes back. The click snaps to
     a nearby point (such as a GPS point) or, failing that, to a vertex, and **from** names
     what it snapped to, for example `G4 · gps`, or `free click` when there was
     nothing close. Right-click or **Esc** cancels.
   - **Pick all** walks the four corners in that order. Right-click skips a corner and
     leaves its row as it was. **Esc** stops and keeps what you have picked.
   - **Fill** from a polygon. Choose a polygon in the layer list and the feature
     list (or click **Pick on map** and click the polygon), then click **Fill**. The polygon must
     have four corners. nsgeo gives them their roles so the grid is the right way
     round, with the origin at the corner whose +Y edge points closest to north.
     **from** shows each one as, for example, `v2 NE`.
   - **⟳ Rotate** moves the origin one corner clockwise, however the rows were filled,
     if the origin landed on the wrong corner. The two **Size** boxes swap as it
     turns. Four presses return to the start.
   - **Clear** empties the table.

   Picking and filling never fit the grid by themselves.
3. Click **Fit**. It needs at least two corners next to each other. The fit
   fixes rotation and position, never scale, and sets **Origin E, N** and
   **Azimuth**. It also fills **Size X, Y (m)** from the distances between your
   corners, unless you typed a size yourself. The status line gives the *rigid fit
   RMS*, which is 0 for exact corners. A large value means the corners are not quite
   square: look at **off by** to see which corner is furthest out. nsgeo refuses
   corners that run the wrong way round or, with three or more, have rows swapped, and
   corners that are only centimetres apart (usually degrees typed under a metric
   **Corners in**, or the wrong **Corners in**), and it says so. It also refuses
   while a row holds text that is not a number. A refused Fit changes nothing.
4. Check the numbers, and change any you like. **off by** in the table shows, for
   each corner, how far in metres it is from the matching corner of the grid as
   the form describes it now. It is blank until that grid can be drawn: the
   origin must not be (0, 0) (a grid opened over a map starts with one, in the
   middle of the view), both sizes must be above 0, and the CRS must be usable
   there.
5. **Size.** A size you type is kept, and the grid extends from the origin by
   that amount. If the corners measure something different, a note under the size
   says so, for example `the corners measure 20.41 × 19.87 m · your size is kept`.
   Click **Use these** to take the measured size instead. Check **Default spacing
   (m)** too. The azimuth is measured clockwise from north to the grid's +Y axis.
6. **Velocity (m/ns)** is optional. Left at **from line headers**, each line
   uses the dielectric in its own file header for depths. The note beside the
   box shows what the headers give, for example `header ε 14 ≈ 0.080 m/ns`.
   The header value is only the instrument's setting, not a measurement, so
   enter a velocity when you have a better one, for example from a fit. You can
   change it later with **Set velocity…** on the grid's right-click menu, or
   clear it there with **Clear grid velocity**.
7. Click **OK**. It stays greyed out until the Id, CRS and size are all usable.

**The grid's CRS picks itself.** The grid needs a projected CRS in metres. Until
you choose one yourself, nsgeo uses the first of these that suits the map's
location: the CRS of the site's earlier grids, the project CRS, or the UTM zone
under the map centre. When you click **Fit**, it decides again from your corners.
If it picked a UTM zone for you, the note under the CRS says so and why, for
example `picked for you: the project CRS (EPSG:4326) is in degrees`. So corners
in latitude and longitude, in a project set to latitude and longitude, give a
grid in the right UTM zone with no conversion by hand. If you choose a CRS
yourself, nsgeo keeps it, and converts the origin and azimuth into it. A note
under the CRS explains anything that stops a CRS being used.

#### What the map shows

While the window is open, even while it is hidden for a pick, the map shows:

- each filled corner as a magenta dot with a tag naming its role (`origin`, or
  `origin · v0 SW` for a polygon corner);
- the polygon you chose, outlined;
- the grid as the form describes it now, as a blue dashed outline with a magenta
  arrow from the origin along +Y. It follows the form as you type, with no Fit
  needed, and appears once the origin, sizes and CRS can be drawn.

Everything on the map goes away when the window closes. Nothing is added to the
project's layers.

The grid appears on the map in a layer group named **nsgeo ·** followed by the
site folder's name. The group goes in at the top of the Layers panel, above any
imagery already open, with picks over marks over lines over grid outlines. If
you move the group, it stays where you put it.

### Step 3: Import radar files

Click **Add data ▾**, then **GPR…** (or right-click the grid, then **Add GPR
data…**), and leave **Place lines by** on **Grid**. From the toolbar, the Grid
page opens on **—** (no grid), and the status reads "Choose a grid, or make one
with New GPR grid…". A grid's own **Add GPR data…** in **nsgeo Survey** still
opens on that grid. The dialog's title and its **Import** button name the grid
the lines will go into. When some of the files have a GPS log beside them, a
note beside the switch says how many. The page runs top to bottom like the GPS
page: the files, then the target grid, then the settings.

**New GPR grid…**, next to **Target grid**, opens the grid window sized from the
ticked files, with a "From the files: …" line saying where the numbers came
from. Corners you pick or fit win over that size. Click OK and the new grid
becomes the page's target, even with files already in the table. Add data steps
aside while the grid window is open and comes back when it closes, with its files
kept.

**Import and add another** imports the lines as **Import** does, then keeps the
dialog open for the next grid. The table empties and the target goes back to
**—**, while the settings stay. Use it to bring in a day's grids one after
another.

1. Click **Add files…** and choose the radar files: GSSI DZT files,
   Sensors & Software DT1 files (each with its HD beside it), or MALÅ RD3 or
   RD7 files (each with its RAD beside it), or SEG-Y files exported by
   RadExplorer (`.sgy` or `.segy`). The file list shows every kind at
   once, or one kind at a time. Each file gets a row, with nsgeo's guess at its
   offset and direction. A MALÅ instrument records each line twice, as an RD3
   and an RD7 holding the same traces; the RD7 keeps more detail. If you choose
   both, only the RD7 is ticked, and the RD3's row says why. Either one imports
   on its own. SEG-Y written by software other than RadExplorer is listed
   unticked, with the reason: its times and fields mean other things, and nsgeo
   does not guess.
2. Choose the **Target grid** (or click **New GPR grid…**, which sizes a grid from the files), and say which way **Lines run along** (the grid's
   Y or X axis).
3. Set **Spacing across** (the line spacing), **First line at** (the offset of
   the first line), **Start along** (where a line run in the + direction
   begins), and the **Direction**: **alternate (zigzag)**, **all +1** or
   **all -1**. **First line at** starts at half the spacing, so the first line
   sits in the middle of its strip like the others, and follows **Spacing
   across** until you type a value of your own. Tick **Stretch or compress each
   line to the grid's length** if your lines were walked edge to edge but the
   wheel read long or short; it greys out **Start along**, because a fitted line starts
   on the grid's edge. It is off by default, so lines run long or short on
   purpose stay as recorded.
4. Correct the table where the field day did not go to plan. Untick the box at
   the left of a row to leave out an abandoned line, and edit a row's **Label**,
   **Offset (m)** or **Dir**. Use **↑** and **↓** to fix the order. Leaving out
   a redone line moves the later files up into its place, unless you have edited
   them by hand. The **Note** column flags a file whose header dielectric is
   outside 1–81, which no soil has. Such a line still imports, but its depths
   need a grid or line velocity. A DT1's header has no dielectric at all, so
   every DT1 row says so. The column also passes on anything else the file's
   header says, such as a DT1 with no time zero in it. A MALÅ line always
   comes in without a time zero, because its header does not give one that
   matches the data: add a **Time zero** step before anything that measures
   depth. RadExplorer can shift each trace down by a static correction when it
   exports SEG-Y. nsgeo undoes that shift, so a SEG-Y line comes in as
   it was recorded, with time zero at the direct wave, and its row says so. If
   the survey wheel jumped partway along a SEG-Y line, the line is still placed
   with its traces evenly spaced, and its row says where the jump was. A CMP sounding (a DT1
   whose header calls it CMP or WARR) is listed but cannot be ticked: it
   measures velocity at one place, so it is not a line to place.
5. Click **Import**, or **Import and add another** to keep the dialog open for
   the next grid. The lines appear on the map and under the grid in **nsgeo
   Survey**. They are drawn as thin dashed lines in the grid's colour, and are
   hidden when you zoom out far enough that they would run together (beyond
   1:400 at 0.5 m spacing). Grid outlines and picks stay at every scale.

#### Fixing lines after import

If a line went in with the wrong start, offset, direction or grid, right-click
the grid and choose **Edit lines…**. A table opens with every line on the grid,
in survey order, and a tab bar above it with one tab for each job. The table keeps
its rows and your selection when you change tab; the tab chooses which columns it
shows and which controls sit under it. A tab with a change not yet applied has a
dot after its name. The dialog opens on **Alignment**.

- **Alignment** is for **Scale** and **Destagger (m)**. Neither is needed every time.
  Set **Scale** by typing a value and pressing Enter, or with **Fit to grid edges**.
  Set **Destagger** by typing a value, or with **Measure**. If a line needs both, set
  **Scale** first: a wheel that reads short looks like stagger, so measure after
  fitting.
- **Fix placement** is for a line that went in with the wrong place. You can change a
  line's **Label**, **Offset (m)**, **Dir**, **Line start (m)** and **Grid**. Under the
  table, **Where the lines sit · tape lines** has **Line start (m)** with **Snap to grid
  edge**, **Shift line(s) by (m)** with **Shift**, and **Flip** on its own row. Enter in
  the **Shift line(s) by** box presses **Shift**. **Grid and order · all lines**
  has **Move to grid** with **Move**, and **↑** and **↓**, which set the order the Survey
  panel shows. Closing a **Grid** list hands the keyboard back to the table, so scrolling
  the table never changes a line's grid. A **Grid** box takes the mouse wheel only when
  you reach it with **Tab**.
- **GPS lines** appears only when the grid holds a GPS line (see below).

The **Kind** column says whether a line is a tape line ("tape · y") or a GPS line.
Cells that do not apply to a line, such as a GPS line's **Scale**, show "—" in grey.

The panel under the table changes every selected line at once. Beside each control
a small chip says how many of the selected lines it will change, and why it leaves
the rest ("skips G1 and G2 (GPS)"); a control that reaches none of them is greyed.
A line of help under each control says what it is for. The chip on **Measure** also
says how many lines it will compare, leaving out lines it cannot read or that now
sit on another grid. On a magnetometer grid
there are no tabs: the table shows each traverse with its **Scale** and **Destagger (m)**,
and one **Alignment** box holds **Scale**, **Destagger** and **Measure**.

The **Note** column flags a line that starts off its edge, or that lies outside
the grid's width. Nothing changes until you click **Apply** or **OK**. **Apply**
writes your changes as one step, redraws the map and keeps the table open, showing
the lines as they now are. **OK** applies anything still pending and closes. A line
moved to another grid and back again keeps its tick in the grid's **Choose lines…**.
**Cancel** (or Escape, or the window's close button) after an Apply puts every line
and the survey order back as they were when Edit lines opened. If QGIS quits with the
table open, what you applied stays and the save prompt decides. Picks move with
their lines.

Changing a grid's length in **Edit grid…** moves its reversed lines with the far
edge. The message bar tells you how many moved.

A GPS line can be in the table too. It is placed by its track, so its **Offset**,
**Dir**, **Line start** and **Scale** read **—** and cannot change; only its **Label**,
**Destagger**, **Spacing**, **Grid** and, for a line placed without RTK, **Smooth (m)**
can. On a tape line the **Spacing** cell is
greyed and cannot be typed in. A change to a whole selection leaves GPS rows alone and
says so: "Left 3 GPS line(s) alone: Offset applies to tape lines only." **Measure** works
on GPS rows too (see [Step 3a](#step-3a-import-gps-lines)). The
**GPS lines** tab has **True distance** and **Even** buttons and a **Smooth (m)** box that
act on the selected GPS rows, leave the rest alone and say so. **Smooth (m)** reaches only
GPS lines placed without RTK.

When the cart is carried over an obstacle, the radar records nothing, so only a few traces
lie between the two GPS fixes either side of the carry. nsgeo places those traces by the
wheel from the first fix and leaves the rest of the carry empty, so it draws as one hatched
gap. Point at the gap and the read-out says "(gap)". A line placed without RTK has no
carries: its fixes scatter by metres, enough to outrun the wheel by chance, so its traces
stay on the fixes. The traces the crew spun the wheel for
afterwards are filler, not ground: **Trim traces** cuts them out. To see every trace one per
column, set the line's **Spacing** to **Even**: **True distance** draws each trace where
the GPS put it along the grid, with gaps where the cart was carried, and **Even** spreads
the traces evenly between the line's two ends, with no gaps.

A wheel on rough ground, or one that is slightly out of calibration, makes a
line read longer or shorter than the grid. **Scale** is the number that corrects
it: the grid metres for each metre the wheel recorded. Type a value in a row, or
select lines and press **Fit to grid edges** to put each line's first and last
trace on the grid's two edges. The recorded file is not touched, so setting
**Scale** back to 1 undoes the stretch (after **Fit to grid edges**, **Start**
has moved too, so reset that as well). A fitted line stays fitted when you
change the grid's length in **Edit grid…**. The **Note** column flags a scale
more than 20% from 1, so a deliberately short line caught in a selection stands
out before you click **OK**.

A saved velocity fit follows its line's **Scale**: it is measured again from the
traces you clicked at the line's new spacing, so its curve stays on its points
and its velocity changes with the scale. A velocity you have already applied is
never changed for you: the line's **Set velocity override…** dialog says so, for
example `applied 0.095; now measures 0.100` beside the fit it came from, and
you can click the fit and **Apply** to take the new value. Migration still uses
the trace spacing recorded in the file, not the fitted Scale. A site with
corrections opened in nsgeo 0.3.0 draws the lines uncorrected, and drops the
corrections if that version saves it.

Stagger shows as a feature that jumps back and forth between lines walked out
and back. **Destagger (m)** moves every trace of a line forward along that
line's own direction of travel. If features on lines walked one way sit behind
the same features on lines walked the other way, increase it. Set it on every
line first (select all, type an amount, press Enter), then adjust single
lines. Start is not changed: it stays where the line was recorded to begin.

Fit a grid's lines before you destagger them. Fitting removes the squeeze a
wheel that reads short or long puts on each line, and that squeeze looks like
stagger itself, so the destagger a grid needs can change sign once its lines
are fitted. On one real grid, unfitted lines looked best at +0.15 m and the
same lines fitted at −0.15 m.

**Measure** works the amount out from the data instead. Select the lines to fill
and press it. Whatever is selected, it compares every line on the grid with its
neighbours walked the other way, over the whole record: a line is judged against
the lines beside it, and the grid's value is steadier from all of them. The
selection only chooses which rows get filled. The first press reads every line,
about 10 seconds for 60 lines; the dialog keeps what it read, so pressing again is
quick. Each selected row gets the grid's value, or its own when it clearly differs
(a line that changes partway along, or matches nothing, gets the grid's value and is
named on the status line), and the status line gives the grid's value. Nothing is
written until you press **Apply** or **OK**, and the numbers are a starting point:
look at the lines, then adjust. Lines Measure cannot use are left as they were and
named in the status, with the reason. While it runs the button reads **Stop**, and
pressing it changes nothing.

### Step 3a: Import GPS lines

Some surveys were walked with a GPS on the cart. A GSSI radar then writes a
**DZG** file beside each DZT: a text log of the GPS sentences, each tied to the
trace being recorded when it arrived. A MALÅ radar writes a **COR** file beside
each RD3 or RD7, and RadExplorer keeps the positions inside each SEG-Y file. If
your lines have one of these, you can place them by where the cart really went
instead of by tapes and a grid.

Click **Add data ▾**, then **GPR…**, and switch **Place lines by** to **GPS**. It
needs an open site; it does not need a grid yet, because the lines can make
their own. Switching keeps the files you have added, so you do not add them
again.

1. Click **Add files…** and choose the radar files: DZT files with their DZG
   beside them, MALÅ RD7 or RD3 files with their COR beside them, or SEG-Y files
   exported by RadExplorer. A Sensors & Software DT1 file added here is refused
   with **no GPS log read for this format yet**; place it by Grid instead. If you
   choose both the RD3 and the RD7 of a MALÅ line, only the RD7 is placed. A row
   shows the number of traces, how many fixes were RTK fixed, and how long the
   track runs without one (**Without RTK**).
2. If the site has no coordinate system yet, nsgeo picks one from where the
   first line lies, and the dialog says which. Every later import goes into that
   system. A file that cannot be placed in it is refused, with the reason in its
   **Status** cell.
3. Choose the **Target grid**. GPS lines always go into a grid: pick one the site
   already has, or **New grid** and type a **Name** for it. From the toolbar the
   GPS mode opens on **New grid**; from a grid's **Add GPR data…** in **nsgeo
   Survey** it opens on that grid.
   * With an existing grid the lines go in as they are. An **Outside** column
     shows how many metres of each line lie outside the grid's rectangle (those
     metres are left out of its slices). A line that lies wholly outside is
     refused.
   * With **New grid**, nsgeo fits a rectangle around the tracks, turned to the
     direction the lines share. Its sides sit half a **Spacing** outside the outer
     lines, or further where a line wanders past that, and its ends at the
     furthest traces along the lines, so every trace is inside the grid. Its
     **+Y** points the way the first line in the list was walked, so that line is
     drawn forward and the lines walked back are mirrored (below). The
     spacing is measured from the tracks and shown so you can type over it; with
     one line, or lines that share no direction, there is nothing to measure and
     you type one. **Fitted** says the size and angle, and while the dialog is
     open the new grid is drawn dashed on the map. A refused file never
     stretches it: the grid is made from the ready rows only.
4. Set **Destagger (m)** if you already know it. It applies to every line in
   the import, and you can change it per line afterwards (below).
5. A line whose log never reached an RTK fix (every MALÅ and SEG-Y line so far,
   and any DZT whose GPS never fixed) goes one of two ways, shown in its
   **Place by** cell. A line with RTK fixes always says **GPS**.
   * In a survey without RTK, where no line in the import and no GPS line
     already in the target grid has an RTK fix, the line is placed on its GPS
     fixes as recorded (**GPS fixes**), and its **Status** says so: *ready · no
     RTK fix: placed on its 283 GPS fixes as recorded*. Ordinary GPS scatters
     by a metre or two, so such a line can zig-zag. **Smooth (m)** evens it
     out: each fix is averaged with the fixes within half that distance along
     the track. It applies to every line placed without RTK in the import, and
     you can change it per line afterwards in **Edit lines** (below). 0 leaves
     the fixes as recorded, and they are always kept, so smoothing can be
     changed or undone.
   * In a survey with RTK, a line without it has most likely lost its fix,
     and its ordinary GPS would put it a metre or two out among neighbours
     placed to a few centimetres. Its **Place by** is **Grid**: it is handed on
     to be placed by the tapes (below), and its **Status** says *no RTK fix,
     where other lines have one: handed on to Grid*.

   Choose the other one in **Place by** to change where a line goes: **Grid**
   in a survey without RTK, or **GPS fixes** when its own fixes are the best
   placement you will get. Your choice stays while you add files or change
   the target grid or **Smooth**, until the dialog closes.
6. A row also says when the GPS and the survey wheel disagree on how long the
   line is by more than a fifth, for example *its GPS track is 176 m but its
   wheel says 83 m: check which is right*. nsgeo does not choose: GPS placement
   uses the GPS, and Grid placement uses the wheel. Look at the line on the map
   against something you know.
7. Click **Import**. The button names what it will do, for example **Import 60
   line(s) into new grid North**, or **Import 59 line(s) into new grid North,
   hand on 1 to Grid** when a line goes on to be placed by the tapes. A new grid
   is made and the lines are added in one step; if adding the lines fails, the
   new grid is taken away again. Into a grid the site already has, Import goes
   ahead when every file is to be handed on (**Hand on 1 file(s) to Grid**); a
   new grid needs at least one line placed by GPS to be fitted around.

Files GPS cannot place (no GPS log, or fewer than two positions in it) and
lines without RTK set to **Grid** are not dropped. After the GPS lines go in,
the dialog stays open, switched to **Grid** on the same grid, holding only
those files. Each one's **Offset** and **Dir** are guessed from the GPS lines
either side of it in file order and shown in amber, with a note in the
**Note** column (for example *between FILE__003 and FILE__005*). A file the
import's own lines give no guess for, such as a line added on its own to a
grid that already holds the rest, is guessed from the lines already in the
grid instead, by file number: a line left out of the first import keeps its
number, so it lands between the lines numbered either side of it. A line
walked again later under a new number is guessed by that number, so check it
against your tapes. A GPS line in the grid placed without RTK is not used for
a guess: its scatter is no guide. **Direction** and **First line at** are
hidden while the guesses stand.
Check them against your tapes and change any that are wrong (changing a row's
**Offset** or **Dir** takes the amber and the note off both of that row's cells),
then click **Import** to place them by the tapes, or
**Cancel** to leave them out; the GPS lines stay either way. No guess is made
when the lines either side do not run along one of the grid's axes.

The lines are drawn along the walk, in their grid's colour, so the turns at
the line ends show. A line with RTK fixes is placed by those alone. Past the first and
last of them, the line carries on in a straight line by the wheel. If the log
loses its RTK fix part way, the traces in between are spread along the straight
stretch between the two good fixes, and that stretch is a **bridge**. The
message bar names each bridge, with the traces it spans and its length, and the
**rtk_gaps** layer draws it as a dotted line, so you can judge whether to trust
that part of the line. It also draws any run past a line's end that is longer
than 2 m.

**nsgeo Survey** shows a GPS line as its label, **GPS**, its walked length and
any **without RTK** length. Its profile draws each trace at its true distance,
so a stretch walked fast or slow is not stretched or squeezed. When the cart is
carried over an obstacle, the profile shows one hatched gap where it was carried;
pointing at it reads "(gap)".

A GPS line in a grid is drawn on the grid's ruler, as a tape line is. Each trace
sits at the metre where its position falls along the grid axis the line runs
along, which is where the slices put it. A line walked toward the low end is
mirrored, and the caption reads "m along grid · walked ←". So lines walked out
and back show the same ground at the same metres, and a zoom holds as you move
between them, tape and GPS lines alike. Where the GPS turns back for a moment,
the traces there are spread evenly so the profile never runs backwards. A pick's
**distance_m** is its metre on the ruler. A line more than 20° from both of the
grid's axes, one under 1 m from end to end, or one in no grid, has no ruler and
is drawn at its distance along the GPS track. Lengths and carries still come from
the distance walked.

On a GPS line, velocity fits, the box tracer and migration measure by the wheel:
one wheel step a trace, as on a tape line. The GPS can lag behind the cart for a
stretch, and measuring by it there would give a velocity that is too low. Each
carry is measured at its GPS length and is a break, since no ground was recorded
across it, so a fit's points and a traced box stay on one side of it. Click points
on both sides and the read-out says "These points cross a carry, where the cart was
lifted; a fit stays on one side of it."; drag a box across one and it says "This box
crosses a carry, where the cart was lifted; draw it on one side." The profile is
still drawn at true distance, so where the GPS lags, a hyperbola can look squeezed
while the velocity it gives is right. A line on **Even** is measured by the wheel
too, with no carries.

A fit saved before nsgeo measured GPS lines by the wheel is measured again from the
traces you clicked, so its velocity can change. One whose points cross a carry is
kept and listed with "crosses a carry, so it cannot be measured", and cannot be
applied. A velocity you have already applied is never changed for you: where a fit
it came from now gives another value, the velocity dialog says so, for example
`L12's fit at 18.0 ns now gives 0.091`, and you can apply it again. A GPS line
whose file has no traces per metre has no wheel to measure by, so it is measured by
its GPS, and while you fit, the Profile panel says "Measured by the GPS: this line
has no traces per metre."

To set the destagger later, right-click a GPS line (or select several) and
choose **Set destagger…**. The map, the marks and the picks move with it.

To measure it, right-click the grid, choose **Edit lines…**, select the rows and
press **Measure**, as for tape lines (see
[Fixing lines after import](#fixing-lines-after-import)). GPS lines are compared
with their GPS neighbours and tape lines with tape lines, so a grid that has both
gets a value for each, for example "Along y, tape lines: measured +0.150 m …" and
"Along y, GPS lines: measured +0.246 m …". A carry is a
break: the stretches either side of it are compared on their own, and 2 m at each
side of it is left out, as at a line's ends. A line on **Even** is measured by
where the GPS put its traces all the same. A line at an angle to the grid's axes,
or too short to place on its ruler, is left alone, and the status line says so.

To put lines that have no grid (or the wrong one) into a grid fitted around
them, select only GPS lines in **nsgeo Survey**, right-click, and choose **Fit
a grid to these tracks…** (or **Fit a grid to this track…** for one line). **Add
grid** opens with the fitted rectangle and spacing filled in and the **Id**
blank. Type an Id and click OK: the grid is added and the lines move into it,
their tracks unchanged. As with **New grid**, its **+Y** points the way the
first of those lines in the site was walked. With one line there is no spacing
to measure, so the dialog starts from its usual spacing.

A grid's frame is never turned for you once it exists, since that would move its
slices. On a grid fitted by an earlier nsgeo, the first line may run toward −Y,
so it is the one drawn mirrored.

**Move to grid** works for GPS lines too. It changes only the grid: the line
stays where its track put it, so a grid the track does not cross leaves it outside.
A grid in a different coordinate system than the track is refused, and the
message bar says so.

A line is placed either by tapes or by GPS, not both. To switch a tape-placed
line to its GPS track, remove it and import it again with **Place lines by:
GPS**. The **Grid** page keeps placing by the tapes, even when a DZG sits beside the
file.

### Step 4: Open a line and use the map

Click a line in **nsgeo Survey**, or select it on the map with QGIS's select tool
(**Select Features by Area or Single Click**). Its radargram opens in **nsgeo
Profile**.

- Move the pointer along that line on the map, and the profile cursor follows.
- Move the pointer over the profile, and an orange cross on the map shows where
  that trace was recorded. Drag across the profile to select a range of traces;
  the range is drawn on the map too.
- Hover a *different* line on the map, and the profile shows a preview of it. The
  panel title shows **PREVIEW:** before the line's name. A preview is for looking
  only. Processing and picks stay with the line you opened. To work on the
  previewed line, select it on the map or click it in **nsgeo Survey**.

The map link never takes over the map. Pan, zoom, identify and select keep
working as usual.

### Step 5: Process the profile

In **nsgeo Processing**, click **Add step** and choose a step. The menu lists
them in the usual processing order, in four groups:

- **Time:** Time zero, Time cutoff
- **Filters:** Dewow, Bandpass, Trace stack
- **Background:** Background removal (mean), Background removal (sliding),
  Remove leading components (SVD)
- **Gain:** Gain curve, Automatic gain control, Parametric gain

The panel names, at its top, the line its steps belong to, and the line a map
hover is previewing when that is another one.

A step whose name ends in **…** asks for values first. For example, **Bandpass…**
needs its cut-off frequencies. Hover over a step in the list to see its short
name (such as `gain_agc`), which is what the survey file stores.

A setting that cannot work (for example a window shorter than two samples on
this line) is refused with a message saying which setting to change. The reason
stays in a Warnings box under the step list, with the step marked ⛔, until you
fix the setting, remove the step, turn it off, or open another line. When you
open or hover over a line whose steps can't run, the Profile panel says so
instead of showing the previous line's picture. If a project you open holds a
setting nsgeo no longer accepts at all, such as an epsilon of 0 or a missing
value, that step is turned off, reset or removed, and the nsgeo log says what
changed.

- Select a step to see and change its settings below the list.
- Untick a step to switch it off without removing it. Use **↑** and **↓**, or
  drag, to change the order. **Remove** deletes the selected step.
- **View → Difference** shows what the selected step removed, rather than the result.
  **View → Spectrum** shows each trace's frequency content instead of its amplitude
  (see [The spectrum view](#the-spectrum-view)). The two can be on together, and
  **View** looks pressed while either is on.
- Select a **Gain curve** step, and a strip beside the profile lets you drag its
  control points. It works on its own, without **Automatic gain control** before it. The
  profile's brightness is measured as if the gain curve were switched off, so
  raising part of the curve brightens only that part, and pushing too far turns
  it solid black and white. Under the curve, the grey band shows how loud the
  loudest parts of the line are at each depth, and the black line is the trace
  under the cursor. The dotted lines are the limits of what the profile can
  show. Anything past them is drawn red, and is solid black or white on the
  profile. The strip stops at 120 dB either way. A point outside the record
  sits on the strip's edge, where you can drag it in or right-click it away.
  **Reset**, at the foot of the strip, puts back a flat 0 dB curve after asking.
- Select a **Time cutoff** step, or a **Time zero** step set to **sample**, and
  a line on the profile marks it. Drag the line or type the value, and the two
  always agree. While Time zero is selected the profile shows the processed
  record without Time zero, to its full depth (a time cutoff after it is left
  out too), with the rows it crops dimmed above the line, which reads 0 ns.
  Where a later step refuses that record (migration does), it shows the record
  Time zero receives instead.
  Switching its **Mode** to **sample** starts the row where the mode you left
  put 0 ns, to the nearest sample, so nothing moves until you drag.
- Time zero has three modes. **first_break**, the default, puts 0 ns where the
  line's mean amplitude first reaches the threshold. **zero_crossing** puts it
  at the zero crossing into the direct wave's first strong lobe, the same edge
  the hyperbola tracer marks on a reflection and the one you click; choose it
  so fitted velocities are read on a clock that starts where your fits do. It
  lands about 1 ns (four or five samples) later than first_break, and refuses
  a line whose direct wave is too weak or clipped, saying so. **sample** is
  the row you give. Changing a line's mode moves its 0 ns, as any change to its
  Time zero does.

Nothing runs unless you add it. Your DZT files are only ever read and never
changed, so any step can be undone.

When the steps look right:

- **Presets → Save current stack as…** saves them under a name. **Presets →**
  *name* applies a saved preset to the open line. You need a saved preset to build
  slices (Step 7).
- **Apply to grid…** copies the open line's steps onto every other line in the
  same grid. It asks first.
- Click **Save site** to keep the steps and presets.

### Step 6: Make a pick

Turn on **Pick** in the toolbar and click the profile, or Shift+click the profile
with **Pick** off. Each pick becomes a point in the **picks** layer on the map.
The point records the trace and the two-way time, plus the distance along the
line, the depth and the velocity.

- A pick is written to disk the moment you make it, so there is nothing to save.
- Picks go on the line you opened, never on a preview. Shift+clicking a preview
  tells you so.
- Select a pick on the map, and its line opens with the cursor on the pick's
  trace.
- The picks layer can be edited with QGIS's ordinary editing tools, to add a
  note or delete a pick. If a grid command has to rebuild the picks layer while
  it holds edits you have not saved, nsgeo saves them first.
- To delete a pick, right-click it on the profile with **Pick** on, or
  Shift+right-click it with **Pick** off. While the pointer is close enough to a
  pick to delete it, that pick is outlined in orange. The message bar names the
  pick that was deleted. There is no question to answer first, because nothing is
  lost: see the next point.
- Ctrl+Z (Cmd+Z on a Mac) on the profile undoes the last pick you made or deleted
  there. Undoing a pick removes it, and undoing a delete puts the pick back with
  its note and its surfaces. Press it again to go further back, as far as when you
  opened the site. Click the profile first, so the shortcut goes to it rather than
  to the map.
- Undo leaves a pick in place if it has changed since you made it: given a note,
  added to a surface, or edited on the map. The message bar says so. Right-click
  the pick to delete it instead.
- A pick with unsaved edits in the picks layer cannot be deleted from the profile.
  Save or discard the layer's edits first.
- A pick follows its line, so dragging it on the map does not move it: it goes
  back onto its line when you save the layer's edits. To move a pick along its
  line, delete it on the profile and pick again.

### Trimming traces

The radar records by the wheel. When the crew carries the cart over an obstacle,
nothing is recorded, and afterwards they spin the wheel on the spot for about the
distance they carried, so the wheel's count is right for the rest of the line. The
radar writes a trace for every turn, so the spin leaves a run of **spin filler**: the
same patch of ground recorded over and over. On a profile it shows as a flat,
unchanging band. **Trim traces** finds those runs, and lets you cut them out so they
are not shown as ground.

To trim, open a line and click **Trim traces** in the Profile panel's bar, after
**1:1**. It is greyed out while no line is open and while a cut is open. **Trim
traces**, **Pick** and **Velocity** are exclusive: turning one on turns the other
two off.

While **Trim traces** is on:

- A GPS line on **True distance** is laid out by the wheel: each trace one wheel step
  from the last, so a spin the GPS squeezed into a short distance spreads out and you
  can see the filler and where it starts and stops. Each carry stays a hatched gap at
  its real length, as with **Trim traces** off, so you can still see what lines up with
  what across it. The metres along the bottom are then the wheel's, plus the carries.
  On a line drawn on its grid's ruler, the wheel starts at the line's first metre there
  and runs the same way, so a mirrored line stays mirrored; it can end a metre or two
  short of or past where the GPS ends. Only the drawing changes. Processing still uses the line's **Spacing**, so the picture
  does not change when you turn **Trim traces** on or off. A tape line, and a GPS line
  on **Even**, are drawn one column per trace, as they always are.
- nsgeo's suggestions are dashed orange outlines over the profile, the full height of
  the record, each with a chip such as `spin? 355–421`. nsgeo looks for traces that
  barely change from one to the next, and moves an edge onto an operator mark
  (a mark pressed on the radar) when one is within three traces. On a GPS line, a
  stretch the GPS squeezed into a short distance is suggested too. A suggestion is at
  least half a metre of the wheel's traces long (30 traces at 60 traces a metre), the
  shortest carry nsgeo calls a gap, so a short pause is not offered. Suggestions do not
  depend on your processing steps. Nothing is trimmed until you say so.
- A strip over the bottom of the profile, titled **Traces to trim on this line**,
  lists the stretches, one row each, with its state, its trace numbers and its reason.
  It covers the bottom of the picture rather than shrinking it, so the profile keeps its
  size and scale when you turn **Trim traces** on or off. The header counts the rows
  still to decide (**2 to check**, or **all decided**): suggestions, and carry rows you
  have not marked **Real carry** or **Not a carry**. Click a row to select its
  outline; the profile scrolls to it.
- The states are **Suggested · Spin filler**, **Trimmed · Spin filler**,
  **Trimmed · Yours**, **Not filler · Spin filler**, **Carry · GPS**, **Real carry ·
  GPS** and **Not a carry · GPS**. A suggestion has two buttons.
  **Trim** cuts it out. **Not filler** says you looked and it is real data, and nsgeo
  does not suggest it again. A trimmed or **Not filler** row has **Undo**, which puts
  the row back as it was: a **Not filler** stretch is suggested again, and a trimmed
  one is data again.
- On a GPS line, every hatched gap is a row, **Carry · GPS**, with the GPS distance
  across it and the wheel's. Its traces are the fixes either side of the gap. It has
  two buttons. **Real carry** says the cart was carried here: nsgeo keeps the gap and
  stops asking, and the row reads **Real carry · GPS** with **Undo**. Nothing on the
  profile changes. **Not a carry** says the profile shows no break there. The traces
  are then placed by the GPS between the fixes, the gap closes on the profile, the
  map, slices, fits and Measure, and the row reads **Not a carry · GPS** with
  **Undo**. A tape line, a GPS line with no wheel, and a track without RTK have no
  carry rows.
- Select a carry row and the profile outlines its traces, fix to fix, in solid
  orange. The outline has no handles and cannot be dragged: a press inside it
  still starts a trim.
- To move an edge, click an outline, which turns solid with a handle on each side,
  and drag a handle. It snaps to whole traces, and stops at a neighbouring trimmed
  stretch. A trimmed stretch never overlaps another.
- To mark a stretch of your own, drag across the profile where there is no outline.
  Those traces are trimmed at once, as **Trimmed · Yours**, and the row has **Undo**.
- The read-out over a suggestion adds "suggested: spin filler".
- The Survey panel shows, beside every line with suggestions or carry rows still to
  decide, how many there are. A line with trims and nothing left to decide shows a grey "3
  trimmed". The map circles the suggestions on the open line.

With **Trim traces** off, nothing about suggestions shows anywhere. Trimmed traces
are still drawn, as the same hatch as no data, and the read-out over them says
"(trimmed: traces 355–421)", or "(trimmed: trace 355)" for one. On the map, every
line's trimmed stretches are drawn grey, in short dashes over the line (the survey
line's own dash is long), whichever line is open.

Trace numbers never change. A trimmed trace keeps its number, so picks, operator
marks and the numbers in the read-out mean what they did before.

**Where trimmed traces go.** A trimmed trace leaves everything nsgeo makes from the
line:

| Product | What happens |
|---|---|
| The profile | Drawn as the no-data hatch. Processing never sees the trimmed traces, so a step that averages across traces (background removal, the first break for Time zero, destagger, migration) does not mix them in. |
| Slices | Built without them. Trimming a stretch rebuilds that line's grid. |
| Cuts | A section is read from the slices' lines or volume, so it leaves them out too. |
| The 3D view, Export for ParaView and surfaces | Leave them out, with the picks on them. |
| Picks | Kept, but drawn grey. A click on a trimmed column makes no pick. **Undo** brings the pick back as it was. |
| Velocity fits | A saved fit point on a trimmed trace is drawn grey and left out of the fit. **Undo** brings it back. |

The trims are saved with the line in the site file when you press **Save site**. Your
DZT files are never changed. A site with trims saves in a newer format that nsgeo
0.4.0 cannot open, so it refuses rather than show the trimmed traces as data. If a
DZT file is later replaced by a shorter one, the trims are cut to fit it, and one
wholly past the new end is dropped, with a line in the nsgeo log.

If every trace of a line is trimmed, the profile says "Every trace on this line is
trimmed", and slices skip the line and name it.

**A tip for the field.** Wait about 15 seconds before you lift the cart and again
after you set it down, so the GPS has a fix at each end of the carry with little
data between them. Press an operator mark when you set the cart down and again when
the spin ends. Then the spin lies wholly after the landing fix, the carry is
drawn empty by itself, and the suggestion's edges land on your marks, to the trace.

### The spectrum view

**View → Spectrum**, in the Processing panel beside **Difference**, shows how strong
each frequency is in each trace. Distance along the line stays across, and frequency
runs down in MHz, from 0 at the top to the highest frequency the record can hold. Use
it to choose a bandpass, and to find radio interference: a noise source shows as a
band at one frequency, often brighter along the stretch of line nearest to it.

- The spectrum is taken from whatever the profile would show: the processed line,
  the Difference view, or the record with Time zero or Time cutoff left out while one
  of them is selected. With **Difference** on as well, it is the spectrum of what the
  selected step removed. To compare before and after a bandpass, tick and untick the
  Bandpass step. Spectrum does not need a step selected.
- Each trace is taken whole. Its average is removed first, and its ends are faded,
  so the cut at each end does not spread energy across every frequency.
- Strength is in dB against the strongest frequency on the line, so traces can be
  compared. The slider beside it sets how far below that the colours reach (20 to
  100 dB, 60 to start with); anything weaker is drawn in the bottom colour. The
  colour list offers the single-sided tables, the ones slices use.
- When Spectrum comes on, or a line is first shown with it on, the view opens from
  0 MHz down to where the line's average falls 60 dB below its peak. **Fit height**
  shows the whole range.
- Each Bandpass step that is ticked shows its **Low** and **High** as dashed green
  lines across the spectrum. Change the numbers in the Processing panel to move them.
- The read-out gives the frequency and the strength under the pointer.
- Picks, velocity fits, the slice band, the Time zero and Time cutoff line and the
  gain curve are hidden while Spectrum is on, and come back when you turn it off.
  **Pick** and **Velocity** are greyed out. The axis menus offer **Back to time
  view**, which turns Spectrum off, so you can leave it with the Processing panel
  closed.
- Spectrum stays on when you open another line or hover one on the map. It is
  greyed out while a cut is shown, and starts off each time QGIS starts.

### Step 7: Build slices

Open the **nsgeo Map** tab, next to **nsgeo Processing**, on its **GPR** page.

1. Under **Source**, choose the **Grid** and a **Preset**. The preset's steps are
   applied to every line before slicing. **Transform** starts on **Square of the
   amplitude**. Choose **Absolute value** or **Envelope** for other amplitude
   slices, or **None** for the signed mean. These transforms are only offered
   here, not in **Add step**. Preparing starts by itself, and the status line
   reads *prepared* when it is done.
   **Choose…** sets which of the grid's lines are included. With every line
   ticked, lines you import onto the grid later are included too.
2. Under **Position**, move the slider to step down through the record. The
   current slice is drawn on the map. The readout gives the window in
   nanoseconds, plus metres of depth from the grid's velocity. **Thickness** and
   **Step** set the window and how far each step moves it. You can also hold
   Shift and use the mouse wheel over the map to step through the slices.
3. **Resolution** sets the **Cell size**, the vertical spacing (**dz**), and the
   top and bottom of the volume (**z0**, **z1**). Hover over each control for an
   explanation. A grid starts at a 0.1 m cell, or half the line spacing if that
   is smaller. Each grid remembers the resolution you set for it, and saving the
   site saves it.
   **dz** can't go below the radar's own sample interval, and reads
   *(sample interval)* beside the number when it is there. In **Whole site** it
   can't go below the finest grid's interval, and it starts at the coarsest
   one's. The mouse wheel changes any box under the pointer. Once a section is
   set, fold it away from its header, so scrolling the panel can't change it:
   the **Resolution**, **Interpolation**, **Normalisation** and **Display**
   headers fold, and nsgeo remembers which are folded.
4. **Interpolation** decides what is drawn in the cells no line crossed, and
   whether the slice is smoothed. The same box appears for **Whole site**, with
   its own settings.
   - **Method** chooses how blank cells are filled from the cells around them.
     Pick **Kriging**, the default, for most data. Pick **Inverse distance
     (IDW)** for a fill that never goes beyond the values around it: nearer
     cells count more, and a filled cell always lies within the range of the
     cells it is filled from, where kriging can overshoot a little beside a
     strong contrast. Pick **Minimum curvature** for the smoothest surface
     through the lines, the method Surfer users often know. Past the outermost
     lines it carries on the trend of the data, out to the max distance. So a
     grid's edges, the sides of a skipped line, and the seams between grids in
     **Whole site** can show values higher or lower than any line recorded,
     even below zero on an amplitude slice. It can also overshoot a little
     beside a strong contrast between lines. It is solved for each slice, so it
     is slower.
     At a fine cell you see kriging while the depth moves, and minimum
     curvature replaces it a moment after the depth rests. A short note on the
     same line as the depth readout says which: **Kriging preview**,
     **Refining…**, or **Colour stretch…**. The colour stretch
     can shift once more when minimum curvature has measured it. An export
     always uses minimum curvature, shows its progress, and can be cancelled.
     Pick **None (binned only)** to see only the cells a line crossed.
   - **Max distance to data** is how far from a line a blank cell may be and
     still be filled. It is set in line spacings (for a grid its metres are
     shown beside the box; for the whole site, hover over the box). Cells
     farther from any line stay blank, so a missing line or the edge of the
     survey is never filled in. It starts at 0.75. Each line is drawn on the
     cells it crossed, and those can sit up to half a cell off the line itself,
     so half a spacing would leave thin blank stripes between lines that never
     strayed. Three quarters closes every gap between neighbouring lines, with
     room for a line that wandered a little. Lower it toward 0.5 to fill less,
     or raise it if a line strayed and left a blank stripe. It does nothing
     when the method is **None**.
   - **Smoothing X** and **Smoothing Y** blur the slice along the grid's X or Y
     axis, by a distance in metres. They start at 0, which is off. Smoothing is
     the only setting that changes the cells a line crossed.

   Each grid remembers its own settings, and so does the whole site. nsgeo
   prepares the fill again when you change the cell size, the method or the
   max distance; at a fine cell that can take a few seconds, and it shows a
   wait cursor while it does. Stepping through the slices, the smoothing and
   **dz**, **z0** and **z1** reuse the fill already prepared.

   Each picture blends the cells around every pixel, so it is drawn smooth when
   you zoom in. **Whole site** can cover more ground than a fine cell allows at
   full detail. Past a size it draws a preview at a coarser pixel and says so
   under **Warnings**, below **Position**, where refusals appear too. An
   export is not limited by the preview: it works out its own cells at the
   size you choose (see step 6).
5. **Display** sets how the slice is coloured. **Colours** offers two choices:
   - **nsgeo colours** uses the **Stretch** and **Palette** below it.
     **Stretch** starts on **this slice**: each slice uses the whole ramp,
     so a faint deep slice is as easy to read as a strong shallow one.
     **shared across the cube** (in Whole site, **shared across the site**)
     measures one stretch over every depth instead, so the colours compare
     from slice to slice; it is worked out in the background and the slice
     is recoloured when it is ready. When you change something that rescales
     the values (the thickness, the transform, the preset or lines, the
     normalisation, a gain, the interpolation or a grid's line spacing), the
     map keeps the slice it has, and the panel says **Working out the colour
     stretch…**, until the new shared stretch is measured. The new slice is
     then drawn once, in its shared colours. If the stretch cannot be worked
     out, the slice is drawn with its own stretch instead. A new cell keeps the shared stretch it has until the new
     one is ready. A saved cube remembers the stretch it was saved with.
   - **my own colours** keeps whatever you set on the slice layer's
     **Symbology** page in QGIS. The **Symbology…** button under the choice
     opens that page, where you can pick a colour ramp, type a min and max, or
     use a cumulative cut. Your colours start from what nsgeo was showing.
     Numbers you type stay the same at every depth. A computed range (Min /
     max, Cumulative cut, Mean ± standard deviation) is worked out again for
     each slice, so a dim deep slice still uses the whole ramp. **Stretch** is
     greyed out while your own colours are on.

     **Ramp…** opens QGIS's Select Color Ramp on the slice's colour ramp and
     leaves it open. As you drag a stop, add one or change its colour, the
     slice recolours on the map; there is no OK and Apply to click for each
     try. The title gives the amplitudes the two ends of the ramp stand for
     on this slice, for example *0 is -0.42, 1 is 0.42*.

     Above the stops is the slice's histogram: how many cells have each
     amplitude, on an axis that runs from the ramp's left end to its right,
     so each stop sits under the amplitude it colours. To pull out a
     reflection, find its bump in the histogram and drag a stop under it.
     Empty cells are not counted. The share of the slice that falls outside
     the range is written at each end, for example *8 % below* and *2 %
     above*. **Log counts** (on to start) draws the counts on a log scale, so
     the thin tails, where reflections usually are, show beside the tall peak
     near zero; untick it to see the peak's shape. Your choice is kept until
     you close QGIS.

     **Min** and **Max**, above the histogram, are the amplitudes at the two
     ends. Each change recolours the slice at once: the arrows and the mouse
     wheel step by 1 % of the range, and a typed number applies when you
     press Enter or leave the box. Changing either one makes the range typed
     numbers, the same at every depth, just as typing them on the Symbology
     page does. The line under them says what the range does now. If the
     range was computed when you opened Ramp…, **Reset range**
     puts that rule back and works it out for the slice on screen.

     You can move the depth slider while Ramp… is open: a computed range is
     worked out again for each slice, the histogram is counted again, and
     your stops keep their places along the ramp. **OK** keeps everything.
     **Cancel** puts back the ramp, the range and its rule as they were when
     you opened Ramp…; a computed range is worked out for the depth on
     screen. A ramp of
     hundreds of stops (QGIS's Turbo has 255, its two ends included) is too
     many to drag. **Fewer stops** redraws the ramp with the number of stops
     in the box beside it (7 to start), ends included, as close to the
     original as that many allow. Six or seven keep Turbo's look. Ramp… does
     this by itself when it opens on a ramp of more than 20 stops, and a note
     beside the button says so; **Cancel** puts the full ramp back. A discrete
     ramp, or one with any transparency, opens as it is, since fewer stops
     would change its classes or drop the transparency: click **Fewer stops**
     yourself if you want it.
     Ramp… needs a **Singleband pseudocolor** style with a gradient ramp,
     which is what your colours start as. It closes, keeping your changes, if you switch back to
     nsgeo colours, tick **Show coverage** or change scope.

   This grid and Whole site each keep their own colours, and the site remembers
   them; a saved cube keeps them too. **Palette** still colours cuts and the
   coverage view.

   **Show coverage** shows how many traces fell in each cell, rather than the
   amplitude, always in nsgeo's colours: turn it off and your own colours come
   back. The number in a cell
   is how many traces fell in it. A blank cell had no line through it. What counts
   as a low number depends on the cell size: at a fine cell, one or two traces a
   cell is normal, because a cell holds only a few traces along the line. Compare a
   cell with its neighbours, or with the line spacing and the cell size, and
   look for the cells that stand out as low. In a **Whole site** preview each
   pixel shows the largest count among the cells under it, so lines look wider
   than they are.
   Use it to spot gaps and thin coverage between lines before you trust a slice
   in that spot. With **Show coverage** ticked, an export also writes the
   counts as a second file beside it, named like the export with
   `_coverage` added (`name_coverage.tif`), and adds it to the map.
6. **Save cube…** keeps the prepared volume in the site folder (click **Save
   site** afterwards so the site remembers it). **Export GeoTIFF…** writes every
   slice as one multi-band GeoTIFF and adds it to the map. It works for **This
   grid** and for **Whole site**, and opens a dialog first:
   - **Save to** is the file. **…** lets you browse for it.
   - **Export cell** is how finely nsgeo works out each grid for the file. It
     starts at the cell you are viewing and can go no finer than every grid
     allows. A finer cell gives more detail, and more memory and time.
   - **Export pixel** is how finely the file is written. It starts at the cell
     and can be finer, never coarser. A finer pixel makes a smoother picture
     when you zoom in, in any GIS, without working out the grids again.
   - **What will be written** lists the bands, the picture size, the grids, how
     the slices are made, the normalisation, the memory the export needs (and
     the most it is allowed) and the file size.
   - **Export** is greyed out, with the reason shown in the box, when the
     export would need more memory than it is allowed, or more free disk space
     than there is. The message says which cell or pixel would fit.
   - If the file, or its style or coverage file, is already open in the project,
     the dialog asks whether to **Replace** it. The old layer comes off the
     map while the export runs. If you cancel the export, or it fails, the old
     layer is put back from the file, which is untouched, with its time
     slider setting where the file records it (files from older versions do
     not, and nsgeo says so). If the picture was written but its coverage file
     could not be, nsgeo says so, adds the new layer and puts back only the
     coverage layer.

   The export runs in the background. Its progress, the band and the grid it is
   on, shows in QGIS's task list at the bottom right, and you can keep working
   meanwhile. Cancel it from the task list. A cancelled or failed export leaves
   any file already there as it was. Only one export runs at a time, and closing
   the site cancels the one running.

   At a finer cell, normalisation is measured again on the export's own data,
   so its factors can differ slightly from the ones on screen. Manual
   multipliers carry over as you typed them.

   **Stepping through depths.** With nsgeo installed and enabled, an exported
   file steps one band at a time in QGIS's Temporal Controller, however it gets
   into the project: straight after an export, when you reopen a saved project,
   or when you add it yourself with **Layer → Add Layer → Add Raster Layer**.
   Layers already in the project when you enable nsgeo are set up too. nsgeo
   reads the band times from the file and sets the controller to match. Open it
   with **View → Panels → Temporal Controller**, or its clock button, then press
   play or drag the slider. Adding one of these files replaces whatever the
   controller was set to.

   If you point a layer at its file again after opening a project (**Handle
   Unavailable Layers**, or **Change Data Source**), it picks its band times up
   the next time you open the project, or when you remove it and add it again.

   The times it shows are nanoseconds written as seconds after midnight on
   1 January 1970, so 00:00:05 is 5 ns. Times before 0 ns show as the last
   seconds of 31 December 1969, so -1.8 ns is 23:59:58.

   Where nsgeo is not installed and enabled, the file carries no time setting
   for QGIS. A project saved with nsgeo and opened without it keeps QGIS's own
   band times, rounded to whole seconds, so the controller there skips some
   bands and repeats others. In both cases step through the bands with the band
   choice in the layer's **Symbology**, or with another GIS's band list.

   Beside the GeoTIFF nsgeo writes a style file with the same name and a `.qml`
   ending. Any QGIS project that opens the file draws it with the same colours,
   stretch and smooth drawing when zoomed in. Other GIS software, ArcGIS and
   the rest, reads the values but chooses its own colours. With **my own
   colours** on, the style file holds your colours as they were on screen when
   the export started. The file keeps one range for every depth: the export
   does not work a computed range out again band by band.

### Step 8: Draw a cut

A line you recorded shows what the radar saw along that one path. A **cut** is
a line you draw yourself, anywhere on a grid. The profile then shows the
vertical section beneath it. Use it to follow a feature across the lines you
recorded, or to see a slice's reflection from the side.

The profile's toolbar has a **Section from** choice while a cut is open. It
applies to every cut, and nsgeo remembers it:

- **Lines**, the first choice, reads the section from the lines the cut
  crosses. Where the cut crosses a line, that line gives one column: the average
  of its traces within 5 cm of the cut. A cut that crosses a line at a shallow
  angle averages a longer stretch of it, up to half the line spacing. Each line
  runs the slice preset's steps except **Automatic gain control** and the
  amplitude transforms (absolute value, square, envelope), and the panel's
  **Transform** is ignored, so the section keeps its sign: you can follow a
  reflector from line to line and read its polarity. One gain is shared by every
  line in the grid's slice source: at each time, the section is divided by the
  RMS amplitude over all of their traces, smoothed over 4 ns. A strong reflector
  therefore stays stronger than a weak one, between lines and along them. The
  columns are blended only for drawing, and the outermost lines reach half a
  line spacing past their crossings. The section is drawn like a line, with the
  profile's own colour table and **Display gain**. The title reads *lines,
  n crossed*. A cut that crosses none of the lines (one along them, or one past
  their ends) says so: choose **Slice** to see it.
- **Slice** reads the section from the same volume as the slices, with the
  panel's **Interpolation** settings and **Palette**, so it looks like the
  slice, cut another way.

1. Show the grid in the **nsgeo Map** panel first (Step 7). Both choices read
   the panel's source for the grid: its preset, its lines and its depth range.
   Until the grid is shown the profile tells you which grid to show. The first
   time a **Lines** cut is opened on a grid, its lines are read, about a second
   for two dozen lines. Until then, hovering a cut asks you to select it.
2. Turn on **Cut** in the toolbar. Click inside a grid to start, click to add
   points, and right-click or press Enter to finish. Backspace removes the last
   point, and Esc cancels. The cut goes on the grid you first clicked in. It
   appears in the **cuts** layer on the map, and under its grid in **nsgeo
   Survey**, where a right-click renames or deletes it.
3. The profile opens it. Its title reads **nsgeo Profile · cut:**, followed by
   the name, the grid and the length. The distance along the cut runs left to
   right from where you started. The depth axis is the grid's. The pale blue
   band shows the slice you are looking at in **nsgeo Map**, so you can see
   which reflection a slice is made from. Blank stretches are places the cut
   passes outside the grid, or, with **Slice**, farther than the **Max distance
   to data** from any line. With **Lines**, nothing is drawn farther than half a
   line spacing before the first line crossed or after the last.

If the grid is being prepared again, the profile says so and redraws the cut
when it is ready. With **Slice**, a grid whose volume is too large to hold in
memory cannot be cut: use a coarser cell or a shorter depth range in **nsgeo
Map**.

With **Slice** and **Minimum curvature** chosen, a cut shows the **Kriging** fill at first,
and the title says so: *Kriging preview · minimum curvature n of N depths*,
where N is how many depths the section has and n how many are finished so far.
The finished section replaces it a depth at a time, starting at the slice you
are looking at, and the title then reads *Minimum curvature*. It can take up to
a minute or two for a long cut at a fine cell, and longer when **Max distance
to data** is more than half the line spacing, because each depth
is then solved over the whole grid. Move the slice window and the work turns to
the new depth once the window has rested. Change a setting while it works and
it starts again; changing the palette or renaming the cut does not. Only the
cut you have opened is finished: hovering another one shows its kriging
preview.

The map works on cuts while the **cuts** layer is the current layer, and on
lines otherwise. With **cuts** current, moving the pointer along a cut moves the
profile cursor, and hovering a cut previews it. Selecting a cut with QGIS's
Select tool opens it, and so does clicking its name in **nsgeo Survey**. Choose
another layer, and the map goes back to following your recorded lines.

**Pick** works on a cut as it does on a line: click the profile, and the pick
lands on the cut's path on the map. A pick on a cut records its distance along
the cut and its time, with a note of how the section was made: **Lines** or
**Slice**, and for **Lines** the steps that ran and the steps left out. A pick
keeps its time when you switch between them, because both are on the same
clock. If you pick while the section is still the kriging preview, the pick says
so. Picks on a cut use
the grid's velocity, or its first line's if the grid has none, and a cut is not
processed: the steps in **nsgeo Processing** belong to recorded lines.

A cut's times are on the clock of the volume it was cut from. If you turn the
preset's **Time zero** step on or off after making picks on a cut, those picks
no longer fit the new section, so the profile leaves them out and its title
counts them (*1 picks on another clock*). They stay on the map and in the picks
table, and they come back when you turn the setting back.

### Step 9: Export for ParaView

ParaView is a free program for looking at 3-D data. **Export for ParaView…**, in
the **3D Analysis ▾** drop-down on the nsgeo toolbar, writes one grid's volume for
it: a block you can slice, and an isosurface that draws each strong reflection as
a surface. It is on whenever a site is open, in either scope of the Map panel,
and it needs no prepared slice source. Exporting never changes what the Map
panel shows.

On a line recorded with more than one channel, the 3-D work reads the first channel,
whichever channel the Profile panel shows: the slices, surfaces, the 3D view and this
export.

1. Click **3D Analysis ▾**, then **Export for ParaView…**. The dialog opens on
   the Map panel's grid.
   - **3-D resolution** is this grid's own **Cell** and **Depth step**, kept
     apart from the Map panel's, which the hint beside each box shows. Cells
     finer than the panel's make a bigger, sharper block. A cell so fine the
     grid would pass four million cells is refused, with the finest that works.
     **Down to** sets how deep the export goes, in ns; the first time it starts
     from the Map panel's z1, and after that browsing slices never changes it.
   - **The volume** sets how the block is made. **Transform** is the amplitude
     transform, as in Step 7. **Depth stretch** makes the block taller than it
     is deep; a legend in ParaView still shows true depth in metres. **Wave
     period** is how smooth each reflection becomes: one smooth body per
     reflection. **Sideways blur** smooths across the grid. **Depth balance** is
     the stretch of ground, in metres of depth, that the volume averages to
     decide what is typical at each depth. Each value is divided by that, so a
     deep reflection is not lost beside a strong shallow one.
   - **What will be written** says, before anything runs, which folder it will
     fill (and that it replaces the last export), the size of the block, which
     fill method it uses (the grid's own, from Step 7), and how many picks and
     lines go with it. **Size** gives the export's size and the fill it keeps for
     quick re-exports. **Disk** gives the free space. When the free space is less
     than the export and its fill plus half a gigabyte to spare, the line turns
     red and says how much is needed, and **Export** stays on, so you decide.
     When the fill and the export would not fit at all (the fill needs its size
     plus half a gigabyte or a tenth, whichever is more, free), the line says so
     and both **Export** buttons are off: a disk that fills while the fill is
     written can close QGIS.
   - **ParaView** is the program, if you want nsgeo to start it. Use **Browse…**.
     nsgeo remembers it for next time.
2. Click **Export** to write the folder, or **Export and open** to write it and
   start ParaView on it. With no ParaView set, only **Export** is offered.
   If the lines are not already prepared in the Map panel, nsgeo prepares them
   first and shows **Preparing lines…**; that step cannot be cancelled. After it,
   the progress can be. A cancelled export leaves the grid's previous export as it
   was.

The folder is `paraview/<grid>/` in the site folder. It holds:

| File | What it is |
|---|---|
| `cube.vti` | The block: strength, amplitude and true depth. |
| `picks.vtp` | Your picks, in 3-D. |
| `lines.vtp` | The recorded lines at ground level, and the grid's outline. |
| `export.json` | Every number the scene needs. |
| `open_scene.py`, `open.sh`, `open.bat`, `README.md` | The scene, its launchers, and notes. |

To open an export later, run `open.sh` (macOS and Linux) or `open.bat`
(Windows) in the folder, or use **Export and open** again. They start ParaView
with the scene set up. The fill, which is the slow part, is kept in
`paraview/.cache/`, so exporting again with a different stretch, wave period, blur or
balance takes a fraction of the time. Changing the cell, depth step, Down to, transform, preset or
fill changes the fill, and so it is made again.
On Windows, close ParaView before exporting the same grid again: it holds the
folder, and nsgeo says so rather than replace it.

**Where the volume starts.** It starts from the grid's own preset: its whole
processing stack, gain steps included, and the transform you chose. The depth
balance comes after the gain. A gain curve that already evens out the fade
leaves the balance little to do. With automatic gain (AGC) a strong isolated
reflection can be squeezed twice, once by the gain and once by the balance.
To calibrate, export once with your usual preset and once with a lighter-gain
preset, and compare the two at the isosurface value 2.5.

### Making a surface from picks

A surface follows one reflection across a grid. You mark where the reflection is
with picks, and nsgeo draws a surface through them that stays on the reflection
and leaves holes where the radar saw nothing. A surface shows on the map coloured
by depth, goes into the next ParaView export (Step 9), and stays listed in the
**nsgeo Surfaces** panel.

**Pick only where the reflection is clear, and the same part of the wave each
time.** A surface is only as good as its picks: pick the same peak or trough on
every line, and leave a line out where you cannot tell. Picks on one grid only.
Picks on cuts join surfaces like picks on lines, as long as they were made
on the clock the grid's preset uses now.

1. Make the **picks** layer current in QGIS and select picks with QGIS's own
   Select tool: a box, a polygon, or by expression. At least three, not all in a
   straight line, and saved (an unsaved pick is refused until you save the picks
   layer's edits).
2. Click **3D Analysis ▾**, then **Surface from picks…**. Name the surface.
   **Settings** are folded away and show their values; open them only to change
   how the surface is drawn between your picks, how far it may follow the
   reflection from a pick (the window), or the strength test that decides which
   cells are holes.
   A pick can belong to several surfaces, so picks already in another surface join
   this one and stay in the other; the dialog says which.
3. Click **Create and build**. It builds at the grid's 3-D resolution, the one its
   ParaView export uses. If the grid was exported at those settings the build
   takes seconds; otherwise the first one fills the grid, which takes longer.
   Cancelling keeps the previous build.
4. **Read the fit.** Select the surface in the **nsgeo Surfaces** panel. **Fit,
   last build** says how many picks lie within 2 cm of the surface, how many are on
   holes, and where your picks sit against the strongest swing of the wave. The
   list under it names the picks the surface doesn't follow: a pick on a hole, one
   held at the edge of the window (the reflection lies beyond it), and one more than
   the window from the surface.
   Click one to select it on the map and open its line in the Profile panel, at
   that pick: you can see whether it sits on the wrong reflection.
5. **Rebuild after changes.** Changing a surface's picks, its settings, or the
   grid's processing, lines, 3-D cell or velocity makes it **stale**: the map and
   the next export keep showing the last build, and the panel says what changed.
   Deleting a cut, or drawing it again, does the same to the surfaces holding its
   picks (the panel says "its picks changed"), and a rebuild reports those picks.
   Nothing rebuilds by itself, so a scene never changes in the middle of showing it.
   Select the surface (or several) and click **Rebuild**. Browsing slices never
   makes a surface stale.

**Select its picks**, **Add selected picks** and **Remove selected picks** change
which picks a surface holds. **Rename…** and **Delete…** are beside the list;
deleting a surface never deletes a pick.

### The 3D view

Click **3D Analysis ▾**, then **3D view**, to open QGIS's own 3-D view of one
grid: its saved picks as spheres at their depths, and its surfaces. Nothing in it
is saved, and opening or closing it never marks the site changed.

- **Which grid.** The grid the Map panel shows. In **This grid** the view follows
  the panel's grid combo. In **Whole site** it keeps the last grid it showed.
- **The stretch.** Depth is stretched so thin soil is easier to read. Set it in the
  Surfaces panel (**3D view depth stretch**, one per grid, ×3 by default): choose a
  grid in the panel's grid list and the box turns on (the list holds the grids that have a
  surface; a grid with picks but no surface yet shows at its saved stretch, or ×3). It is saved
  with the site. The
  ParaView export has its own stretch in its dialog, and the two do not follow each
  other. Each title states its own ("depth stretched ×3").
- **It follows your work.** A new pick appears, and a rebuilt surface is replaced in
  place. A **stale** surface is labelled in the Layers panel, and the title counts
  the stale surfaces on the grid.
- **Which picks.** The grid's picks on its lines, and its picks on cuts as long as they
  were made on the clock the grid's preset uses now. Picks on lines you left out of the
  grid's slices (**Choose lines…**) are not shown.
- **What it leaves out.** It shows no slices. ParaView does those better
  (see [Step 9](#step-9-export-for-paraview)).
- **QGIS's own controls.** Rotating, zooming and **Save as image** are QGIS's, not
  nsgeo's.
- **The picks layer is temporary.** "Picks at depth (3D view)" is made for the view and
  goes when the view closes, or when the site closes. Closing the site closes the view.

### Step 10: Save, and next time

Click **Save site** before you close QGIS. nsgeo also asks before **New site…**
or **Open site…** would discard unsaved changes. Next time, click **Open site…**
and choose the site's `survey.nsgeo.json`.

### Step 11: Magnetometer grids

nsgeo also maps Bartington Grad601 grid files. Each file goes on its own
magnetometer grid.

1. **Make a magnetometer grid.** Click **Add grid…** and set **Instrument** to
   **Magnetometer**, or click **New mag grid…** in the import dialog. A new mag
   grid starts at 30 × 30 m. A grid keeps its instrument once it exists.
2. **Click Add data ▾, then Magnetometer…** (or right-click the grid, then
   **Add magnetometer data…**), then **Add files…**. **Import** stays greyed
   out until the list has a file. You can add several files at once. Each takes
   the next magnetometer grid that has no file; change it in the **Grid**
   column. The **Fits** column says whether the file's length and width match
   its grid. If a file does not fit, Import asks first. Readings past the grid's
   edge are left off the map until you make the grid bigger, and nothing is
   stretched.
3. **Check the setup.** It describes how you walked: which way the traverses
   run, the corner the first one starts at, the spacing, the sensors and
   whether you walked a zigzag. The picture beside it shows the first eight
   traverses and which way each was walked, so you can see whether it matches
   your survey. nsgeo remembers the setup for this site and offers it again at
   the next import.
4. **Click Import.** For each file, nsgeo says how many readings are missing
   data and on which traverses, in one message on the message bar that stays
   until you close it. Missing data are runs of zeros that the download
   writes where a sensor logged nothing. They are left out of the map.
   Readings the instrument did not log are left blank: interpolation never
   fills them.

The **nsgeo Map** panel opens on its **Magnetometer** page, on the grid you
imported. **This grid** maps that grid and **Whole site** maps every
magnetometer grid that holds a file. Choose the **Cell** size, the
**Interpolation**, and the **Colours** and **Palette**. Clicking a magnetometer
grid in **nsgeo Survey** shows it in the panel too; if the panel is open behind
another tab, it changes grid and the tab you are on stays in front, and if you
have closed the panel, it stays closed. In **Whole site** the panel has no
**Source** box: the map is every grid, and **nsgeo Survey** shows each file, its
missing readings and **Change setup…**.

To destagger or stretch the traverses, right-click the grid (or its file) and
choose **Edit lines…**. Each row is one traverse. Type a **Destagger** (m) or a
**Scale**, or select rows, type in the boxes under the table and press Enter, then click **Apply** or **OK**. A
destagger moves a traverse along the way it was walked, so the traverses walked
one way and the other move opposite ways: if features on neighbouring traverses
are offset, try a quarter of a metre, one sign or the other. Only Scale and
Destagger can be changed here. The map redraws with the new values.

If the setup was wrong, for example the wrong start corner, change it after the
import: click **Change setup…** beside the file in the **nsgeo Map** panel's
Magnetometer page (in **This grid**), or right-click the file row in **nsgeo
Survey**. The form is the one
the import used, with the file's own setup in it. The status under it shows how
many readings would be missing and whether the file still fits its grid. Each
traverse keeps the destagger and scale you typed. Tick **Use this setup for
every magnetometer file on the site** to change every file at once, each keeping
its own corrections. The setup also becomes the one the next import starts from.
Click **Apply**. Nothing in the `.dat` file is changed.

To keep the map, click **Export GeoTIFF…** under Display on the **nsgeo Map**
panel's Magnetometer page. It writes what the panel shows, **This grid** or **Whole site**, at the panel's
cell, as one band in nT with nothing where there is no data. The suggested file
is `mag-<grid>.tif`, or `mag-site.tif`, in the site folder. A `.qml` style file
beside it gives the same colours as the panel, or your own colours if they are
on, so QGIS draws it as you saw it. The layer is added just under the live **Mag
(live preview)** layer, so the panel's changes stay visible; hide the Mag layer
to see the export. Your GPR slice exports go directly above it. If the file you
choose is already a layer in the project, nsgeo asks before replacing it and its
layer. A map too large to export at the cell is refused: choose a coarser cell.

**Clean up a grid.** A magnetometer grid has three cleanup steps, shown in the
**nsgeo Processing** panel while a magnetometer grid is the one you chose last
(in **nsgeo Survey**, or in **This grid** in **nsgeo Map**); choosing a line
shows the line's steps again, and so does clicking a GPR grid in **nsgeo
Survey**, which shows the steps of the line open in **nsgeo Profile**. **Zero
the grid** is on: it subtracts the median, so the grid's readings centre on
zero. **Destripe** is off: by default it evens out the stripes left by each
sensor and walking direction. Its **Balance** choice sets either those
sensor-and-direction groups (the default) or each traverse; each traverse also
erases features that run along the traverses. **Despike** is off: it replaces
single-reading spikes. Tick a step to turn it on, select it to change its
values, and **Add step**, **Remove**, **↑** and **↓** work as they do for a line
(you can repeat a step). **View → Difference** shows on the **nsgeo Map** panel's
Magnetometer page what the selected step removed. Each step that ran says what
it did beside its name, and the map in **nsgeo Map** redraws. **Presets** saves
the grid's steps under a name, applies a saved one or deletes it; magnetometer
and GPR presets are kept apart. **Apply to mag grids…** replaces the steps on
every other magnetometer grid that holds a file with this grid's steps, after
one confirmation. Nothing in the `.dat` file is changed.

**Measure the destagger.** Measure works on a magnetometer grid as on a GPR
grid: in **Edit lines…**, select the traverses to fill and press **Measure**. It
compares each traverse with its neighbours walked the other way, using the
file's own readings. The grid's steps and any destagger already typed are
ignored, so pressing it twice gives the same value, and nothing is compared
across missing readings. Each selected traverse gets the grid's value or, where
it is clearly off on its own, its own; the **Destagger** box is left as it is. The
summary under the table gives the grid's value and names the traverses that get
their own value, change partway along or have no clear match. **Stop** stops it,
and nothing changes until **Apply** or **OK**.

---

## 4. Where your data lives

Everything for a site lives in its site folder:

| In the site folder | What it holds |
|---|---|
| `survey.nsgeo.json` | The site itself: its grids, its lines and where their DZT files are, each line's processing steps, your cuts, the presets, and the saved cubes. **Save site** writes it. |
| `site.nsgeo.gpkg` | A GeoPackage with the map layers: **grids**, **lines**, **cuts**, **marks**, **picks** and (with GPS lines) **rtk_gaps**, and the list of your surfaces. |
| `surfaces` | One folder per grid with each surface's last build: a mesh, its depths and a fit report. Regenerable: **Rebuild** writes them again. |
| `slices` | Saved cubes (`.npz`), and exported GeoTIFFs unless you save them elsewhere (mag exports default to the site folder). |
| `paraview` | One folder per grid for ParaView (Step 9), and a `.cache` of the fill that makes a second export quick. Safe to delete; **Export for ParaView…** writes it again. |
| your DZT files | Read by nsgeo, never changed. |
| your magnetometer `.dat` files | Read where they are, never changed or rewritten. The site stores each one's path relative to the survey file, as it does for DZT files. |

**Picks are different from everything else.** nsgeo redraws the grids, lines,
cuts and marks layers from `survey.nsgeo.json` and your DZT and DZX files
whenever it needs to, so those layers are read-only. The **picks** layer is your own work,
and its only copy is in `site.nsgeo.gpkg`. It cannot be regenerated, so back up
the site folder.

**Surfaces are saved as you go**, like picks: each surface's name, settings and
picks are written to `site.nsgeo.gpkg` the moment you change them, with no need to
**Save site**. The built surfaces and the exports are regenerable files in the site folder
(`surfaces` and `paraview`), so deleting them loses nothing, with one exception. One
thing is saved with **Save site** after all: a build remembers the grid's 3-D
settings in `survey.nsgeo.json`. If you close without saving, the grid reopens on
the 3-D settings you last saved. If it had none saved, it takes them from its newest
built surface, so that surface reopens fresh; that surface is then the only copy of
those settings, so deleting the `surfaces` folder loses them. A surface built after
your last save at other settings reopens stale; **Rebuild** clears it.

A few things to know:

- **Keep DZT files inside the site folder.** If they are elsewhere, **Save site**
  asks whether to record them by their full path, and the site will then open
  only on a computer where that path exists.
- **A site that uses something new in 0.5.0 saves in a newer survey-file
  version,** and nsgeo 0.4.0 and earlier cannot open it: magnetometer data, GPS
  lines, trimmed traces, a velocity worked out from saved fits, or an antenna
  separation (see [Upgrading](#upgrading)). A site that uses none of these
  saves as before.
- **A pick follows its line.** Editing a grid or a line moves its picks too, and
  dragging a pick on the map does not move it.
- **A cut follows its grid.** Move or turn a grid and its cuts move with it, and
  so do the picks on them. If you make a grid smaller, a cut that runs past its
  edge stays, and shows blank where it is outside.
- **A pick on a deleted cut stays on the map.** Deleting a cut never deletes its
  picks, so they remain in the **picks** layer, where you can see them and
  remove them yourself. The pick's note still says which cut it was made on.
  Removing a grid deletes its cuts too, and asks first.
- **A site with cuts does not open in nsgeo 0.3.0 or earlier.** Those versions
  would drop the cuts the next time you saved, so they refuse to open it. They
  say the site's file declares schema version 2, but that they read version 1.
  A site with no cuts still opens in them. Update nsgeo on every computer that
  opens the site.
- **Move, copy or back up the whole site folder, with QGIS closed.** Never move
  `site.nsgeo.gpkg` on its own
  ([#23](https://github.com/JamesZDonline/nsgeo/issues/23)). While QGIS has a
  site open, the most recent changes to the GeoPackage can sit in companion
  files beside it, ending in `-wal` and `-shm`. Those files belong to the
  GeoPackage's current name and place: move or rename the `.gpkg` alone, and
  the changes they hold are lost, and the GeoPackage may not open at all.
  Closing QGIS writes those changes back into the GeoPackage itself. A
  cloud-synced folder copies files one at a time while you work, so either keep
  active sites outside one, or let it sync only while QGIS is closed. Renaming
  the site folder is fine, because nsgeo finds its files inside it by their
  fixed names.

### Moving a site and its data

**Data inside the site folder moves with it.** nsgeo records a file inside the
site folder by its place in that folder, so you can move, copy or rename the
whole site folder and it opens as before.

**Data outside the site folder is recorded by its full path.** Say your DZT
and `.dat` files were on an external drive at `/media/drive/Survey` when you
saved, and you have since copied them to `~/Data/Survey`, or the drive now
mounts somewhere else. **Open site…** then shows **Find moved data files**
instead of refusing to open the site:

- It lists every file that is not where it was, under the folder it was in.
- Select one and click **Locate…**, then choose that file in its new place.
  nsgeo works out how the folder moved (here, `/media/drive/Survey` became
  `~/Data/Survey`) and finds every other missing file from that folder the
  same way. Files from a second folder, say a share at `/mnt/share/Mag`, stay
  listed until you locate one of them too.
- **Search a folder…** looks in a folder, and the folders inside it, for every
  file still missing, by its name. When a name is in more than one place, it
  asks which one is the site's.
- When several of the site's files share a name (GSSI writes
  `FILE____001.DZT` in every project folder), nsgeo tells them apart by the
  folders they were in, and asks when it can't. One file is never used for
  two.
- nsgeo checks that a file could be the same data before it takes it: the
  same kind of radar file, readable, with the same number of traces and of
  samples per trace as the line the site was saved with, or a Grad601 file
  with the same number of traverses and readings. A file that fails is not
  used, and the dialog says why, and a wrong file you locate does not bring
  the rest of its folder with it. The check can't tell two files of the same
  kind and size apart, so point at the right folder. (A site last saved
  before 0.5.0 did not record these sizes; for it, nsgeo asks only
  for every trace the site uses, in its trims, fits and GPS, and every
  traverse its corrections name, so a line with none of those takes any
  readable file of its name. Save the site once with 0.5.0, before
  you move its data, to have the sizes checked.)
- **Open** turns on once every file is found. **Cancel** changes nothing: the
  site file is not touched, and the site you had open stays open.

The site then opens with the new places, marked as having unsaved changes.
Opening never writes `survey.nsgeo.json`; **Save site** records the new
places. Picks on the moved lines show on them straight away; the picks
layer files them under the new places only when you save, so if you close
without saving, the site and its picks are exactly as they were.

Built surfaces on the moved lines show as stale until you save: the
Surfaces panel says "Stale: its picks changed and the grid's processing,
lines or placement changed since it was built." The save
carries each surface that was up to date before the move to the new places,
so it shows as current again without a rebuild; a surface that was already
stale stays stale. The grid's 3-D fill is remembered by its lines' old
places, so the first **3-D export** or surface rebuild on a moved grid fills
the grid again, which takes about as long as its first build did.

**To make a site portable, move its data into the site folder.** Move (not
copy) the data folder into the site folder, for example to `my site/Survey`,
so it is no longer at its old place. Open the site, locate one file in its
new place, and save. Every file inside the site folder is then
saved by its place in the folder, so from then on you can move the whole site
folder anywhere. A file still outside the site folder makes **Save site** ask
again whether to record it by its full path.

---

## 5. Known issues in 0.5.0

These two are slow rather than wrong, and each has a way around it.

The three known issues of 0.4.0 are gone. Before a grid command rebuilds the
picks layer, nsgeo now saves your unsaved edits in it rather than throwing them
away ([#22](https://github.com/JamesZDonline/nsgeo/issues/22)).
A step refuses a window too narrow to work, and names the shortest one that
does ([#40](https://github.com/JamesZDonline/nsgeo/issues/40)). Moving the
GeoPackage on its own is still unsafe, and is now a rule in
[Where your data lives](#4-where-your-data-lives)
([#23](https://github.com/JamesZDonline/nsgeo/issues/23)).

### A cut under minimum curvature is slow to finish (#169)

[Issue #169](https://github.com/JamesZDonline/nsgeo/issues/169). With
**Section from** set to **Slice** and **Minimum curvature** chosen under
**Interpolation**, a cut on a fine cell takes a while to finish: about 100 s for
a 12 m cut at a 0.05 m cell, and longer when **Max distance to data** is more
than half the line spacing. The kriging preview shows at once, and the solved
section replaces it a depth at a time, starting at the slice you are looking at
(see [Step 8](#step-8-draw-a-cut)). The first time a cut is shown, the profile
can also pause for about a second.

**Workaround:** keep **Section from** on **Lines**, the first choice, which reads
the lines the cut crosses and solves nothing. If you want the section to look
like the slice, choose **Slice** with **Kriging** or **Inverse distance (IDW)**,
and keep **Minimum curvature** for the cut you settle on.

### The Whole site depth slider can lag (#73)

[Issue #73](https://github.com/JamesZDonline/nsgeo/issues/73). On a large site,
dragging the depth slider in **Whole site** can fall behind the pointer, and the
map catches up after you stop. It is worst when the grids are laid at a bearing
other than north: on a ten-grid site laid at a bearing, the slider keeps up only
if you drag it slowly.

**Workaround:** drag the slider slowly, or hold Shift and use the mouse wheel
over the map to step one slice at a time. A coarser **Cell size** for Whole site
also makes each step quicker.

---

## 6. Reporting a problem

1. Choose **Plugins → nsgeo → About nsgeo**. A line like `plugin 0.5.0 · core
   0.5.0 · build` followed by a 12-character code appears on the message bar
   above the map. If it says `development checkout` instead of a build code,
   the copy you are running did not come from a release zip.
2. The message bar clears itself after a few seconds. To copy the text, open
   **View → Panels → Log Messages** and choose its **nsgeo** tab. The About line
   is there, together with any error messages from nsgeo.
3. Write down:
   - the About line;
   - your QGIS version (**Help → About**) and whether you use Windows, macOS or
     Linux;
   - what you did, what you expected, and what happened instead;
   - any error text from the **nsgeo** tab of Log Messages.
4. Open a new issue at
   [github.com/JamesZDonline/nsgeo/issues](https://github.com/JamesZDonline/nsgeo/issues)
   (you need a free GitHub account), or email it to the person who gave you the
   plugin.

GitHub issues are public. Do not attach DZT files, coordinates, or screenshots of
the map that would show where a site is. Error text often includes the names of
your files and folders. Before you post it, replace any name that would identify
a site with a made-up one such as `SITE`, or email the report instead.
