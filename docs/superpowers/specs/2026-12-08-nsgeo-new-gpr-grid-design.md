# New GPR grid… on Add data's tape page: files first, grid second

Status: designed with the owner, 2026-12-08. A small change: a follow-up to M17b's Add data, not numbered.

## Why

To import tape lines today, the grid has to exist first: Add grid…, then Add data ▸ GPR into it. Two things go wrong with that order:

- Lines go into the wrong grid. The toolbar's Add data starts on whichever grid the Survey panel has selected (#61), and that is easy to miss.
- With a dataset someone else collected, the owner often doesn't know how big the grid was until they have seen the files.

The owner wants the tape workflow to match GPS lines and the magnetometer: add the files, look at them in the table, then make the grid from a button on the same page, as **New mag grid…** does. The owner lays grids in standard sizes (20 × 20, 30 × 30 m). A size worked out from the files isn't the truth (wheel calibration, short lines, overruns), but it shows the scale and flags a non-standard grid. The same flow serves a quick first look in the field, where the point is to check the data and not to locate the grid.

## What it does (the owner's answers)

1. **The tape page gets a "New GPR grid…" button** next to Add files…. It opens the normal grid dialog with Instrument set to GPR. When you click OK, the new grid becomes the page's target, even if the page already has files.
2. **The grid dialog is filled in with the size the files suggest.** The size boxes are filled in rounded up to whole metres, so every line fits. The exact numbers are shown beside them, for example "longest line 29.6 m; 21 lines × 0.5 m = 10.5 m across", so an odd size stands out. Default spacing is the page's Spacing across.
3. **From the toolbar, the page starts with no grid selected.** This applies even when the site has grids. Import stays disabled until a grid is chosen or made. From a grid's own **Add GPR data…** in the Survey panel, the page starts on that grid, as today.
4. **A grid you don't locate goes in the middle of the map view, square to north.** This is the quick-look case: you click OK without picking corners or typing an origin. Today such a grid lands at (0, 0) of its UTM zone, on the equator. **Edit grid…** locates it later, and the tape lines move with it because they are stored relative to the grid.
5. **One grid per import**, as today. The table has no per-row grid column, unlike the magnetometer's.
6. **The toolbar's Add grid… stays.** Grids are still laid out before fieldwork.
7. **The GPS page is unchanged.** Its New grid entry already fits a grid to the tracks.

## Approaches

**Where an unlocated grid goes:**

- **Chosen: centred on the map view.** In the field the map usually shows the site, so the grid lands roughly in the right place. It needs no change to the project file.
- Leave it at (0, 0): no work, but the grid is off at the equator and the map is no use.
- A "not located yet" kind of grid that the map doesn't draw: the most honest option, but it changes the project file and overlaps with the profile-only surveys item in the backlog. Too big for this change.

**How the grid gets made:** the owner asked for the magnetometer's pattern, a button that opens the grid dialog. An in-page New grid, as on the GPS page, was not taken up. The GPS page needs it because it fits the grid from the tracks; tape files have no position to fit to.

## Non-goals

- Splitting one batch of files across several grids.
- Lines with no grid at all (profile-only surveys are still to be discussed).
- Any change to the project file, the session, or how lines are stored.

## Calls made for the owner (correct any)

- **Size from the files.**
  - Along is the farthest end of any included line: Start along + its length, on the "Lines run along" axis.
  - Across is the last included line's offset + the first one's (the smallest included offset), which gives equal margins either side. With First line at at half the spacing, as by default, that is lines × spacing.
  - A file with no length (time-triggered, unreadable) is never placeable, so it is never included and never counts; its own Note already says why. With no included file there is no suggestion, and the dialog opens at its usual 10 × 10 m. (Settled while planning.)
- **The page without a grid.**
  - Spacing across starts at the grid dialog's default spacing (0.5 m), not at the spin box's 0.01 m minimum.
  - Offsets and directions are shown, since they don't depend on the grid.
  - Start is "—" for reversed lines, because it needs the grid's length.
  - The status line reads "Choose a grid, or make one with New GPR grid…" (replacing NO_GRID's "Add one with Add grid…").
  - Only a grid made from the page's own button is selected automatically. A grid added any other way while the dialog is open (Add grid…, the GPS page's import) joins the list but isn't selected. (Settled while planning.)
- **Unlocated grids.**
  - Every new grid gets this, not only one made from the tape page: the toolbar's Add grid… and New mag grid… too. A grid at the equator is never wanted.
  - When the dialog opens for a new grid, Origin is filled in so the grid is centred on the map view. It follows size changes until the user types an origin or fits corners, and the map preview shows it there.
  - With no map extent to centre on, nothing changes from today.
- **Another grid dialog already open.** If New GPR grid… is clicked while another grid dialog is open, it refuses with "Close the open grid dialog first.", as Fit to these tracks does. Otherwise OK on the other dialog could retarget the import.

## Left to the builder

- How the requested size reaches the grid dialog: a size-only proposal. Today's `proposed` fills in a whole grid, location included.
- How the plugin knows a newly added grid came from the tape page's button, so that only that grid retargets the page past its "never move a half-built import" guard (`GridImportPage.retarget`, `AddDataDialog.retarget`).
- The placeholder entry in the target combo and its interplay with `_lost` and `_chosen`.
- Test updates: the toolbar's opening state in `test_plugin_add_data_dialog.py`, and the NO_GRID references.

## After the walk (2026-12-08)

All 15 walk checks passed. The owner asked for three changes, and all three go on this branch. The owner first proposed dropping the size filled in from the files (A3), then decided to keep it, so it stays as it is.

### 1. The Grid page in the GPS page's order

The page today runs: settings, then the buttons, then the table. It should run like the GPS page (Add files… above the table, settings below it), so Add files… stays in the same place when the user switches between Grid and GPS:

1. the hand-on banner, as now;
2. Add files…, Remove selected, ↑, ↓;
3. the files table;
4. **Target grid**, with **New GPR grid…** beside the combo on the same row;
5. the other settings in their current order (Lines run along, Spacing across, First line at, Start along, Line length, Direction, Label from, Processing preset);
6. the status line.

Nothing else on the page changes.

### 2. Import and add another

This replaces "several grids in one Add data". It goes on the Grid page only.

- **Import and add another** sits in the dialog's button row, left of Import. It is hidden on the GPS page and enabled whenever Import is.
- It imports exactly as Import does: the same checks, the same messages on the message bar, and the remembered mode saved the same way.
- The dialog then stays open, ready for the next grid:
  - the table is emptied;
  - the target goes back to —;
  - a hand-on ends;
  - the settings stay as they are: axis, spacing, First line at, Start along, Stretch, Direction, Label from and preset. The next grid from the same day usually uses the same settings. The preset box does what it does whenever the target changes, which starts it on the site's last choice, which is the one just used.
- The status line reads "Imported {n} line(s) into {gid}. Choose a grid, or make one with New GPR grid…".
- A failed import changes nothing and leaves its reason on the status line, as Import does.

### 3. Clockwise corners

The grid dialog's corners table reads origin, +Y, +X+Y, +X, clockwise from the origin, which is how the owner was trained. Pick all walks the corners in that order, and **⟳ Rotate** moves the origin one corner clockwise: the +Y corner becomes the origin, and the sizes swap as now. This applies to every grid dialog (Add grid…, Edit grid…, New GPR grid…, New mag grid…).

### Calls made for the owner (correct any)

- **Only the order on screen changes.** The table shows its rows in the new order, and Pick all takes them in that order. The corner roles' internal numbering (`CORNER_ROLES`), the fit, Fill from a polygon and the "out of order" and "mirrored" checks are untouched.
- **Rotate turns clockwise**, matching the table.
- **Import and add another is not added to the GPS page.** It would cost about the same there, if wanted later.
- **Import and add another follows the platform's button order.** It is a Qt action button, so it sits left of Import on Linux, KDE and macOS, and right of it on Windows, as other dialogs' extra buttons do.

### Non-goals

- Any change to how the size is suggested, or to the Magnetometer dialog.
