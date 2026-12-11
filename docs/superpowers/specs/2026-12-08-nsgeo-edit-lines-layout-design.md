# Edit lines: a tab per job, Apply that keeps the dialog open, and controls that say what they touch

Status: designed with the owner, 2026-12-08 (brainstorm).
Issue: #299. Branch and worktree: `nsgeo-edit-lines-299`, `.worktrees/nsgeo-edit-lines-299`.
Mockup the owner picked from: `.lavish/edit-lines-layouts.html` in the worktree (gitignored),
layout **A**.

## 1. Why

The Edit lines dialog (Survey panel, right-click a grid, **Edit lines…**) grew one feature at a
time. It has a 14-column table and a "Change the N selected lines" panel of six rows of actions.
Some controls act on tape lines only, some on GPS lines only, some on both, and a magnetometer grid
uses the same dialog with a smaller set. The dialog does not say which is which before a button is
pressed, and Scale, Destagger, Measure and Spacing are explained only in hover tooltips.

What the owner comes to the dialog for, in their words:

- *"Mostly I want to do scale and destagger. Occasionally I want to do the start change or shift
  offset or flip, but those are kind of clustered in my mind."*
- Destagger: Measure *"figures out one number for the whole grid, and I've been using that, and
  it's generally pretty good. I could see myself potentially using [destagger] to change 1 or 2
  lines at a time."*
- Scale: *"I do have to occasionally do different [values] for different lines, because if you
  have a series of lines that maybe only went halfway on the grid, you don't want to stretch
  those."*

Two pain points the owner named:

1. **OK closes the dialog.** Nothing changes until OK, so finding a Scale or Destagger means OK,
   look at the map, reopen, change, OK, *"back and forth until you get what you're looking for"*.
2. **The Set trap.** *"I find myself constantly setting a destagger or setting a scale where the
   numbers are, and then forgetting to click Set before I click OK, and then it doesn't do
   anything."* A value typed into a panel box does nothing until its **Set** is pressed, and OK
   ignores it.

Where the controls live was discussed and settled:

- Moving Destagger to the Processing panel was considered and dropped. A slice reads a saved
  preset, so a step changed in Processing would not show on a slice until saved as a preset; and
  a mag-only move would split one job across two panels, against the panels redesign's rule (#244,
  M22: one panel per job, never one per instrument).
- The owner: *"Let's look at leaving them all in the edit lines dialog for now. It kind of makes
  sense to have them there."*

## 2. Goals, non-goals, anti-goals

**Goals**

1. The dialog opens on the main job, Scale and Destagger, with only the columns that job needs.
2. The result can be seen on the map and slices without closing the dialog (**Apply**), and all of
   it can be backed out (**Cancel**).
3. A value typed into a panel box is never silently lost: there is no Set button to forget.
4. Before anything is pressed, each control says which of the selected lines it will change and
   why it will leave the others.
5. Each control says on screen what it does and when to use it.

**Non-goals**

- Changing what Scale, Fit to grid edges, Destagger, Measure, Start, Snap, Shift, Flip, Move,
  Spacing or Smooth compute. The owner is *"happy enough with the way destagger and stretch work
  currently."* Two ideas raised and set aside as *"a rabbit hole we don't really need to run down
  right now"*: Fit giving lines that stopped short the grid's usual stretch, and describing a tape
  line by where it started and ended on the tape instead of by Start and Scale.
- Moving any control out of Edit lines (see §1).
- Marking gaps or squeezes on GPS lines. That belongs on the profile (owner, 2026-12-01).
- Redrawing the map on every keystroke. Apply is the way to see a change.
- An undo history for line edits. Cancel puts back the state the dialog opened with, and that is
  all.
- Measure on a magnetometer grid. That is M19b Plan B; this design leaves it a place (§4.2).

**Anti-goals** (failures even if everything technically works)

- A control that changes lines it did not say it would change.
- A pending change the user cannot see before Apply or OK writes it.
- Cancel after Apply leaving the applied changes in place (owner's decision, §4.8).

## 3. Approaches

Three layouts were mocked as the real QGIS dialog, with the same controls and the same shared
fixes (§4.4–4.8) in each. They differ only in how the controls are grouped.

- **A. Tabs, one per job.** "Line up the grid", "Fix placement", "GPS lines". One table under all
  three; each tab shows its own columns and its own panel. A mag grid shows no tabs.
  Narrowest; matches how the owner described the work; cheapest (one table, columns shown per
  tab). Cost: the placement columns are out of sight while lining up, and pending changes on a
  tab you are not on are easy to forget.
- **B. One table and a side panel that follows the selection.** The panel opens with a summary of
  the selection ("7 lines selected · 6 tape, 1 GPS"); each job is a fold-out section, and opening
  one adds its columns to the table. Several jobs can be open at once. Cost: widest of the three
  (tight on a laptop), columns that come and go, the most new code.
- **C. Today's layout, tidied.** Table on top with every column grouped under bands; the panel
  below split into three labelled boxes, Line up first. Least change and least code. Cost: still 14
  columns and every control on screen, and the occasional jobs take as much room as the main one.

**The owner picked A.**

## 4. The design

### 4.1 Tabs on a GPR grid

The dialog keeps one table of the grid's lines, as today. A tab bar sits above it. Switching tab
changes which columns the table shows and which panel sits under it; the rows, the selection and
every pending edit are shared, so a selection made on one tab is still there on the next.

| Tab | Table columns | Panel |
|---|---|---|
| **Line up the grid** (opens first) | Label, Kind, Dir, Length (m), Scale, Destagger (m), Note | The order hint, then two boxes side by side: **① Scale** (value box, **Fit to grid edges**) and **② Destagger** (value box, **Measure**) |
| **Fix placement** | Label, Kind, Offset (m), Dir, Start (m), Grid, Traces, Length (m), Picks, Note | Box **"Where the lines sit · tape lines"**: Start (value box, **Snap to grid edge**), Shift offsets (amount box, **Shift**), Direction (**Flip**). Box **"Grid and order · all lines"**: Move to grid (grid list, **Move**), Order (**↑**, **↓**) |
| **GPS lines** | Label, Kind, Spacing, Smooth (m), Traces, Length (m), Note | Spacing (**True distance**, **Even**), Smooth (m) (value box) |

- The order hint on Line up the grid reads: *"Scale first, then Destagger: a wheel that reads
  short looks like stagger, so measure after fitting."* (The user guide's own advice: on one real
  grid the destagger went from +0.15 m unfitted to −0.15 m fitted.)
- Label is editable on every tab. Every other editable cell is editable on whichever tab shows it,
  with today's rules (a GPS row's Offset, Dir, Start and Scale read "—"; Smooth only on a line
  placed without RTK; and so on).
- **Note is on every tab**, with exactly today's content: a tape line that starts off its edge or
  lies outside the grid's width, a scale more than 20% from 1, a grid that no longer exists. This
  is what keeps a placement problem visible while on Line up the grid. *My call:* Note gains
  nothing new. The mockup's "Measure: its own value", "ends 9.5 m short of the far edge" and
  "1 carry" were illustration only; Measure's per-line remarks stay on the status line, and a
  short line is flagged by Fit's chip (§4.5).
- A tab whose columns hold a change not yet applied shows a dot after its name.
- The header line above the table ("North · 20.00 m along y × 20.00 m across · 8 lines") stays.
- *My call:* the **GPS lines** tab appears only when the grid holds at least one GPS line. **Fix
  placement** is always there on a GPR grid, since Move to grid and Order act on GPS lines too.
- *My call:* the dialog always opens on **Line up the grid**, including when opened from a line's
  **Edit line…**. When the dialog for a grid is already open and is asked for again (today's
  behaviour: it is raised and the lines asked for are selected), it stays on the tab it is on.

### 4.2 A magnetometer grid

Only Scale and Destagger apply to a traverse, so a mag grid shows **no tab bar**: one view with
the Line up content.

- Columns: Label, Dir (read-only, the way the traverse was walked), Length (m), Scale,
  Destagger (m), Note.
- Panel: one box, "Line up the grid", with Scale (value box, no Fit: a return traverse's start
  sits at the far end, as today) and Destagger (value box). No order hint (there is no Fit).
- The help lines use today's mag tooltips (§4.7).
- *My call:* **Measure is not shown** on a mag grid until M19b Plan B adds it. It then goes beside
  the Destagger box, exactly as on a GPR grid.

### 4.3 The Kind column

**Kind** replaces today's **Along** column. A tape row reads "tape" with its axis (today's Along
value, e.g. "tape · y"); a GPS row reads "GPS". It is read-only. Exact wording and any styling are
the builder's.

Read-only cells look read-only, and cells that do not apply to a row (a GPS row's Offset, Dir,
Start and Scale; a tape row's Spacing and Smooth; Smooth on an RTK line) are greyed, with today's
tooltip saying why.

### 4.4 Value boxes instead of Set buttons

There are no **Set** buttons. Each panel box for an absolute value (Scale, Destagger, Start,
Smooth) **is the selected lines' value**:

- It shows the value when every selected line the control applies to has the same value.
- When they differ it is empty, with the range shown in grey: *"1.000 – 1.034 (mixed)"*. Start
  shows *"mixed"*, since a forward and a reversed line naturally start at opposite edges.
- Typing a value and finishing the edit (Enter, Tab, or the box losing focus) sets it on every
  selected line the control applies to. Rows do not change mid-typing (so typing −0.15 never
  passes through −0.1).
- **Typing a value and then pressing Apply or OK straight away applies the typed value.** This is
  the exact trap the owner hit, and it must be tested.
- The boxes refresh when the selection changes, after an action button, and after a cell is edited
  in the table.
- When none of the selected lines can take the value, the control is greyed (§4.5 says why).

Controls that are actions, not values, keep their buttons: **Fit to grid edges**, **Measure**,
**Snap to grid edge**, **Shift** (its box is an amount to move by, applied only when Shift is
pressed; it keeps today's 0.5 m default), **Flip**, **Move**, **↑**, **↓**, and the Spacing
buttons **True distance** and **Even**.

*My call:* **Measure no longer writes the grid's value into the Destagger box.** The box now shows
the selected lines' values like every other box. The grid's value is already on the status line
after a measure ("Measured −0.150 m from 6 tape lines (±0.020 m) …"), and it stays there. The user
guide's advice "select all, type an amount, press Set" becomes "select all, type an amount, press
Enter".

### 4.5 Which lines a control will change

Next to every control, a short chip says, for the current selection, how many of the selected lines
it will change and why it will leave the rest. It is worked out before anything is pressed and
updated whenever the selection changes.

| Selection | Example chips |
|---|---|
| 6 tape lines and FILE__025 (GPS) | Scale: *6 of 7 · skips FILE__025 (GPS)* · Destagger: *7 of 7* · Measure: *fills 7 of 7 · compares all 8 lines* · Flip: *6 of 7 · skips FILE__025* · Move to grid: *7 of 7* · Spacing: *1 of 7 · tape lines skipped* · Smooth: *0 of 7 · FILE__025 has RTK* (greyed) |
| 4 tape lines | Most: *4 of 4* · Spacing and Smooth: *0 of 4 · no GPS lines selected* (greyed) |
| A mag grid, all 8 traverses | Scale and Destagger: *8 of 8 traverses* |

- The reasons are today's skip rules, said up front: GPS lines for the tape-only controls
  (Scale, Fit, Start, Snap, Shift, Flip); tape lines for Spacing; RTK lines for Smooth; for
  Measure, GPS lines at an angle to the grid's axes or too short to place on its ruler (today's
  "Left N GPS line(s) alone" notes); for Fit, a line with no recorded length.
- Name the skipped lines when there are one or two, and give a count beyond that.
- **Fit to grid edges** also says when a selected tape line would be stretched more than 20% (the
  Note column's existing threshold), naming it: *"6 of 7 · L05 would stretch ×1.91"*. This is the
  owner's short-line case, flagged before pressing; what Fit does is unchanged.
- The status line's after-the-fact notes ("Left 2 GPS line(s) alone: …") stay.
- Colours: one look for "all of them", one for "some skipped", greyed for "none". The builder's
  choice of styling.

### 4.6 Measure's place

Measure stays beside the Destagger box on **Line up the grid** and works as today: it compares
every line on the grid with its neighbours walked the other way, whatever is selected, and fills
the selected rows (most get the grid's value; a line that clearly differs gets its own, and the
status line names it). Its help line says so (§4.7). While it runs, the button reads **Stop**, as
today.

### 4.7 Help on screen

Under each control, one short line (two at most) of grey help text says what it does and when to
use it. The column-header tooltips stay. The texts, from the mockup:

| Control | Help |
|---|---|
| Scale | Grid metres per metre the wheel recorded. For a wheel that reads long or short. 1 = as recorded. |
| Fit to grid edges | Sets Scale and Start so the first and last traces sit on the grid's edges. Leave out lines that stopped short. |
| Destagger | Moves every trace forward along the way the line was walked. For features that jump back and forth between lines walked out and back. |
| Measure | Works it out from the data. Most lines get the grid's value; a line that clearly differs gets its own. |
| Start | Where the line began on its tape. Change it only when that was recorded wrong. |
| Snap to grid edge | Puts Start on the edge the line was walked from. |
| Shift offsets | Moves the lines across the grid by this much, e.g. when they were laid from the wrong tape mark. |
| Flip | Reverses the direction walked; the line keeps its inset from its edge. |
| Move to grid | Puts the lines on another grid. A GPS line stays where its track put it. |
| Order | The order the Survey panel lists them in. |
| Spacing | True distance draws each trace where the GPS put it, with gaps where the cart was carried. Even spreads the traces one per column. |
| Smooth | Lines without an RTK fix only: averages each fix with those within half this distance. 0 = as recorded. |
| Scale (mag) | Grid metres per metre walked. Type a stretch when the walk was shorter or longer than the grid. |
| Destagger (mag) | Moves each traverse along the way it was walked, so out and return traverses move opposite ways. |

The builder may tighten the wording to fit; the content (what, and when to use it) must stay.

### 4.8 Apply, OK and Cancel

The buttons are **Apply**, **Cancel**, **OK**.

**Apply** writes every pending change as one step, exactly as OK does today
(`SiteSession.edit_lines` with the table's order, or `edit_traverses` on a mag grid, with every
line re-checked and skipped lines named). The map, slices and every other view update as they do
after OK today. Then the dialog **stays open**:

- After Apply the table **re-reads every row from the site**, and that becomes its new starting
  point: rows Apply wrote, rows it skipped, and rows changed elsewhere in the meantime (Set
  destagger…, Move to grid). A skipped row's pending edit is dropped and the row is named on the
  status line, so the changed-cell highlight and the tab dots all clear, and the next Apply
  re-checks against what the site now holds. *(My call.)*
- The status line reports the outcome (what the message bar says after OK today, skipped lines
  included). After the first Apply it adds: *"Cancel puts back the values from when you opened
  Edit lines."*
- The table keeps the rows it opened with, in their order. A row that Apply moved to another grid
  stays, showing its new grid, so it can be moved back. *(My call.)*
- Apply is greyed when nothing is pending.

**OK** applies anything still pending, as Apply does, and closes. The message bar reports as
today, covering everything the dialog changed since it opened.

**Cancel** (also the window's close button and Escape):

- If Apply was never pressed: closes, changing nothing, as today.
- If Apply was pressed: **puts every line the dialog changed through Apply back to the placement
  it had when the dialog opened** (label, offset, direction, start, scale, destagger, spacing,
  smooth, grid), the grid's survey order back as it was, and **the grid's remembered slice lines**
  back as they were, as one step, then closes. The last is needed because moving a line off a grid
  takes it out of that grid's remembered slice lines (`SiteSession.edit_lines`), and moving it back
  does not add it again; without it, Cancel would leave the slices quietly without that line. It
  needs session support, since every change goes through the session. Picks move back with their
  lines, as they move on any line edit. The message bar says what was put back, for example
  *"Edit lines · North: put 7 lines back as they were when Edit lines opened."*
- Only lines the dialog itself changed through Apply are put back, and always to their placement
  from when the dialog opened. A line changed somewhere else since the dialog last read it
  (today's re-check) is not put back; it is named on the message bar. *(My call.)*
- **Only the user's own Cancel puts things back**: the Cancel button, the window's close button,
  Escape. When the dialog is closed for the user, it closes **keeping** what was applied, as for
  any other change to the site, and the usual save prompt decides what reaches the file. That
  covers QGIS quitting and the plugin unloading: `plugin.py`'s `unload()` today calls `reject()` on
  every open Edit lines dialog before `save_with_prompt`, so this needs a "close and keep" path
  separate from Cancel. *(My call: quitting is not a "never mind", and putting things back just
  before a save prompt would offer to save the undone state.)* Closing the site or opening another
  one leaves the dialog open, as today; its Cancel then falls under the next point.
- *My call:* if the site the dialog opened against is no longer open, Cancel just closes: there is
  nothing to put back into.

This is the owner's decision: *"Put everything back."* It departs from QGIS's usual Apply/Cancel
(where Cancel keeps what was applied), which is why the status line says so after the first Apply.

### 4.9 Unchanged

- The Survey panel's entries: **Edit lines…** on a grid; **Edit line…** on a tape line (opens the
  dialog with that row selected, on Line up the grid); **Set destagger…** and the **Move to grid**
  submenu on lines.
- Modeless, one dialog per grid, raised and re-selected when asked for again; replaced when another
  site is opened (today's rules).
- What every control computes (§2, non-goals).
- Measure's background run, its cache of read lines, and **Stop**.

### 4.10 The user guide

`docs/guide/getting-started.md` describes the dialog in "Fixing lines after import", in the GPS
lines section (Spacing, Measure, Move to grid) and in the magnetometer section ("To destagger or
stretch the traverses …"). Those passages change with this work: the tabs, the value boxes in place
of Set, the chips, and Apply/Cancel.

## 5. Constraints

- All edits go through `SiteSession.edit_lines` / `edit_traverses`, one dirty mark and one
  `lines_changed` per Apply, OK or Cancel-revert (the core's no-mutation rule).
- Every slot stays guarded so nothing escapes a Qt signal (the dialog's module docstring).
- The dialog still opens no taller than 90% of the screen, and must be usable on a laptop.
- The Grid and Spacing combos keep the wheel guard (#176).
- The existing tests in `packages/nsgeo-qgis/tests/qgis/test_plugin_edit_lines_*.py` drive the
  panel's widgets by name (`set_start_button`, `set_scale_button`, …); they change with the panel.
- `plugin.py`'s `unload()` closes open Edit lines dialogs with `reject()` today; under §4.8 it must
  use the "close and keep" path instead. (`_open_edit_lines_dialog` also rejects a dialog left
  over from a previous site; that one's site is gone, so its Cancel only closes, as §4.8 says.)

## 6. Decided by the owner

- All controls stay in Edit lines; none move to Processing or elsewhere (for now).
- Layout A: a tab per job.
- The shared fixes: Apply, value boxes instead of Set, the "which lines" chips, help on screen,
  the Kind column.
- Cancel after Apply puts everything back as it was when the dialog opened.
- What Scale, Fit, Destagger and Measure compute stays as it is.

## 7. My calls (marked above, for the owner to check)

1. The GPS lines tab appears only when the grid has a GPS line (§4.1).
2. The dialog always opens on Line up the grid; a re-request keeps the current tab (§4.1).
3. Measure is not shown on a mag grid until M19b Plan B (§4.2).
4. A value box applies on Enter, Tab or losing focus, not per keystroke (§4.4).
5. Measure no longer writes the grid's value into the Destagger box; the status line carries it
   (§4.4).
6. Fit's chip warns about a stretch over 20% (§4.5).
7. A row Apply moved to another grid stays in the table (§4.8).
8. Cancel with the dialog's site no longer open just closes (§4.8).
9. Note keeps exactly today's content; the mockup's extra notes were illustration (§4.1).
10. After Apply the table re-reads every row from the site; a skipped row's pending edit is
    dropped and named (§4.8).
11. Cancel puts back only lines the dialog changed through Apply, to their placement from when it
    opened, and also the grid's remembered slice lines (§4.8).
12. Only the user's own Cancel puts things back. QGIS quitting or the plugin unloading closes the
    dialog keeping what was applied (§4.8).

## 8. Left to the builder

- Widget choices: how a value box shows "mixed" with a range (a spin box's special text, a line
  edit with a validator, …); how the tabs are built (one `QTableWidget` with columns hidden per tab
  is expected to be simplest); the chip styling; the tab dot.
- How Apply refreshes the table's starting point and how Cancel builds the edits that put things
  back (the dialog already holds each row's placement from when it opened, as `seen`).
- Exact wording of chips, help lines and status messages, within §4.5 and §4.7.
- Tests, and a walk-through page with real data for the owner, as for earlier milestones.

## Changes from the walk (2026-12-10)

The owner walked the branch and asked for these. They replace what is written above where the two differ.

- The first tab is named **Alignment**, not "Line up the grid". A mag grid's one box has the same name.
- The **① Scale** and **② Destagger** boxes are now just **Scale** and **Destagger**, because the numbers made both steps look mandatory. The hint above them reads: *"If a line needs both, set Scale before Destagger: a wheel that reads short looks like stagger."*
- **Start (m)** is now **Line start (m)**, both as the box label and as the column header. **Shift offsets by (m)** is now **Shift line(s) by (m)**. Their help lines are shorter, since the names now say most of it.
- **Flip** sits on its own row. Before, it shared a row with Shift, which made it look related. Shift and Flip each span the box's full width, so their help lines don't wrap. At 690 px every tab still shows 8 or more rows.
- Only cells that don't apply to a row are grey. Read-only cells (Kind, Length, Traces, Picks, Note) keep plain text, so a GPS row no longer looks switched off.
- Q1: a Label change marks only **Fix placement** with the dot, as built.
- Q2: a line that this dialog moves off the grid and back keeps its tick in the grid's remembered slice lines. A line that wasn't ticked when the dialog opened stays unticked.
- Q3: Enter in the Shift amount presses **Shift**, not OK.
- Measure on a magnetometer grid (M19b Plan B, #310) merged in after the walk. It sits under Destagger in the magnetometer **Alignment** box, with its own chip ("fills N of N · compares all M traverses") and help line. As on a GPR grid, it fills the Destagger column and leaves the box alone.
