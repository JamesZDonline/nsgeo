# Panels: one Map panel for Slices and Mag, panels that open as tabs, Survey sections per instrument

Status: designed with the owner, 2026-12-08 (brainstorm; builder check done, its two questions
answered by the owner).
Issue: #244. Milestone: M22 (proposed; no branch or issue uses M22).
Builds on #84 (the Panels menu and its layouts), M19a (the Mag panel) and #302 (the Processing
panel's page for a mag grid's steps, open at the time of writing).

## 1. Why

nsgeo opens one dock panel per job: Survey (left), Profile (bottom), and Processing, Slices,
Surfaces and Mag on the right. More instruments are coming (resistivity, conductivity, magnetic
susceptibility). The owner's pain points, in their words:

- **Placement.** *"When I add surfaces or mag panels, they dock in the right side under processing
  and slices, rather than as new tabs in them. This is a minor annoyance, I just move them around
  every time but I'd like to stop that."*
- **Too many tabs.** *"If I want to have surfaces, processing, slices, and mag panels at the same
  time that's 4 separate tabs to keep track of, switch between, and deal with. I might close one to
  make space, and then realize I need to reopen it. It is just becoming cumbersome."* The room is
  usually wanted for profile work. Large screens and multi-monitor setups work well; on a laptop it
  gets tight, which the owner sees as *"something we have to live with"*.
- **The concept.** *"I see the slices and mag panels as fulfilling similar roles (just for separate
  instruments), so why do we need separate panels for them (and presumably we'd get another for
  each instrument type we add)."*

## 2. Goals, non-goals, anti-goals

**Goals**

1. **One panel per job, never one per instrument.** Slices and Mag become one **Map** panel. A
   new instrument adds a page to Processing and to Map and a section in Survey, never a new panel.
2. The right side holds three tabs, Processing, Map and Surfaces, and stays at three as
   instruments arrive.
3. nsgeo's right-side panels sit together as tabs, and the owner stops moving them by hand.
4. **GPR and mag stay on the map canvas at the same time.** The owner: *"Will this permit me to
   continue showing both GPR and Mag on the map at the same time though? I think that is
   something I'm likely to want to do."*
5. The Survey panel groups grids by instrument (M19a walkthrough check G6).

**Non-goals**

- A workspace system beyond the Panels menu's layouts. The laptop squeeze is lived with; fewer
  tabs and the existing **Profile work** layout are the answer to it.
- Rebuilding Slices and Mag around shared sections (§3, approach 2).
- Any change to what Slices or Mag compute, draw or export.
- Any change to the survey file. No schema bump.
- The Profile and Processing panels' contents, and the Edit lines dialog (#299 is its own issue).

**Anti-goals (failures even if the feature works)**

- The GPR page listing mag grids, or the Magnetometer page listing GPR grids (M19 spec anti-goal,
  kept).
- Switching the instrument hiding, clearing or freezing the other instrument's layer.
- A GPR-only site whose Map panel looks or behaves differently from today's Slices panel, beyond
  its name.
- A regression in slicing. The Slices panel is the most used; breaking it to merge it is a
  failure even if the merge works.
- nsgeo moving panels the user placed on purpose, without being asked.

## 3. Approaches

**How the Map panel is built**

1. **Chosen: one panel holding two pages.** A new Map dock with the instrument switch at the top
   and a stack beneath it: today's Slices contents as the GPR page, today's Mag contents as the
   Magnetometer page. The pattern #302 uses for the Processing panel. Each page keeps its own code,
   so what works today keeps working; the two already share the Interpolation group
   (`ui/finish_panel.py`), and Mag was laid out after Slices, so they look alike. A new instrument
   is a new page. Sections are shared later, when a third instrument actually needs one.
2. Rejected: **one panel rebuilt with shared sections** (scope buttons, Resolution, Interpolation,
   Display, Export built once; each instrument supplying only its own section). The most
   consistent result, but it means taking apart `ui/slices_dock.py` (4,400 lines) whose Whole site
   flow (`ui/site_scope.py`, 1,700 lines) is wired into its widgets: large work and real risk to
   slicing, for a gain the owner mostly cannot see.

**How the panel decides which instrument it shows**

- A: a switch at the top only. B: follow the Survey selection only, as Processing does in #302
  (no control; but Whole site has no single grid to follow, and clicking in Survey would keep
  flipping the map). **Chosen: C, both.** The switch is the owner's: two buttons when there are two
  instruments, a dropdown when there are more.

## 4. Design

### 4.1 Panels that open as tabs (part 1)

**What was found** (2026-12-08, by restoring each QGIS profile's saved window layout off-screen
against docks of the same object names and reading `tabifiedDockWidgets`):

| Profile | Processing + Slices | Surfaces | Mag |
|---|---|---|---|
| `ns_geo` (the base) | tabbed | **open, on its own below them** | hidden, on its own |
| `ns_geo_m19b` | tabbed | hidden, on its own | tabbed with them (moved by hand) |
| `ns_geo_m17_notcarry` | tabbed | hidden, on its own | hidden, on its own |

Walkthrough profiles are made by copying `ns_geo`. Each copy starts with `ns_geo`'s layout and with
nsgeo's one-shot settings `nsgeo/slicesDockTabified` and `nsgeo/surfacesDockTabified` already
true, so `_tabify_slices_dock` never tabs anything in it. Mag has no one-shot tab at all
(`plugin.py:599-603`). That is the owner's "every time". Whether Surfaces was never tabbed in
`ns_geo` or was moved out of the tabs is not known.

**Design**

1. **Mag's case goes away with 4.2:** there is no Mag panel.
2. **The Map panel keeps the Slices panel's object name, `nsgeoSlicesDock`,** so every saved
   layout puts it where Slices was: in Processing's tabs.
3. **A Default layout entry in the Panels menu** (§4.3): Survey docked on the left, Profile at the
   bottom, and Processing, Map and Surfaces as one tab group on the right with Processing in
   front. Floating nsgeo panels are docked back. It leaves which panels are open alone: a closed
   panel stays closed, and opens into its default place when next opened. It acts only when asked,
   so it never overrules a layout someone chose (anti-goal). One click fixes any profile, a copy of
   `ns_geo` included.
4. **The first-start tab stays** for a fresh profile (`_tabify_slices_dock`, Slices then Surfaces),
   now tabbing the Map panel and Surfaces onto Processing. Its settings keys stay as they are, so a
   profile that already ran it is not tabbed again.
5. **For the owner, once:** open `ns_geo`, choose Default layout (or tab the panels by hand), and
   quit QGIS normally; profiles copied after that start tidy.

Before writing the fix, the builder reproduces the placement in a real QGIS on a fresh copy of
`ns_geo`, to confirm the table above rather than rely on the off-screen reading.

### 4.2 The Map panel (part 2)

**The panel**

- Title **nsgeo Map**; **Map** in the Panels menu. Object name `nsgeoSlicesDock` (4.1). Docks on
  the left or right, as Slices does.
- At the top, the **instrument switch**, listing only the instruments the open site has grids or
  lines for:
  - none or one: no switch is shown, and the panel shows that instrument's page (GPR when the site
    is empty). A GPR-only site sees today's Slices panel, renamed;
  - two: two checkable buttons, **GPR** and **Magnetometer**, styled like the This grid / Whole
    site pair;
  - three or more: a dropdown with the same names.
  The switch must be written so a third instrument adds an entry, not a code path; with only two
  instruments today, the dropdown form is exercised by a test only.
- Beneath the switch, the page:
  - **GPR:** today's Slices panel contents, unchanged.
  - **Magnetometer:** today's Mag panel contents, unchanged (with #302's changes, if merged first).
  Each page keeps its own This grid / Whole site choice and every other setting.

**What the switch changes, and what it does not**

- It changes which page shows. It does not change what is on the map. The GPR slice layer and the
  mag layer are separate QGIS layers today (`plugin.py:611-621`) and stay so; the user hides either
  with its tick in QGIS's Layers panel, as now.
- **Both pages draw whether or not they are showing.**
  - GPR: Slices does not depend on being visible; it keeps following the session as now.
  - Magnetometer: M19a's rule that the mag map draws only while its panel shows (plan call P14,
    the `isVisible()` checks in `ui/mag_dock.py`'s `refresh` and its callers) is retired. The
    page draws when the site opens (owner, 2026-12-08: a GPR-over-mag site opens with both maps on
    the canvas, without visiting the Magnetometer page) and whenever what it shows changes, showing
    or not: its grid (a Survey click, §below), a file, a setup or a cleanup step. The redraw-or-clear
    paths that exist today for a closed panel (`_on_sources_changed`, #302's `_on_steps_changed`)
    become the only path. *(Drawing on every change while hidden is Claude's call, following from
    the owner's answer and goal 4.)* The cost is one mag draw, under the busy cursor, as a mixed
    site opens.
- Shift + scroll on the canvas steps the GPR depth whichever page shows (unchanged). *(Claude's
  call: the GPR layer is still on the map.)*

**Which page shows**

- When a site opens: GPR if the site has GPR grids or lines, otherwise Magnetometer. Not saved in
  the survey (no schema change) and not remembered between sessions. *(Claude's call.)*
- **Picking in the Survey panel** (a plain click; a Ctrl- or Shift-click that builds a selection
  switches nothing, as it opens nothing today):
  - a mag grid or its file: the rule #302 settles for the Mag panel (commit e3564b70, from the
    M19b walkthrough's S2: `_mag_grid_clicked`), aimed at the Map panel. A **closed** Map panel
    opens in front on the Magnetometer page and that grid. An **open** one, even behind another
    tab, switches to the Magnetometer page and takes the grid without coming in front, so
    Processing stays in front showing the grid's steps. Either way the mag map is drawn for that
    grid.
  - a GPR grid, line or cut: the Map panel switches to the GPR page **if it is open**; it is not
    opened or brought in front, since a line click is about the Profile panel. The GPR page's
    chosen grid is left alone, because changing it rebuilds the slice source (about a second) on
    every click. *(Claude's call; the owner may prefer the grid to follow.)*
- **Importing mag data** opens the Map panel on the Magnetometer page and that grid, in front, as
  it opens the Mag panel today.
- The Map panel no longer starts hidden (M19a plan call P14 is retired with the Mag panel); after a
  restart it is where QGIS's saved layout puts it, open or closed.

**Text**

- Every user-visible string, tooltip, help page, README passage and the getting-started guide that
  names "the Slices panel" or "the Mag panel" names the Map panel instead (for GPR text, "the Map
  panel's GPR page" or simply "the Map panel" where the context is GPR). Code comments and
  docstrings may keep the old names where they describe the page's own code.

### 4.3 The Panels menu (part 3, built with part 2)

- Entries: **Survey, Profile, Processing, Map, Surfaces**. Slices and Mag are gone.
- Layouts: **Profile work** (Survey and Profile; unchanged), **Map work** (Survey and Map; was
  Slices work), **Show all**, and **Default layout** (4.1).
- Ticking Map opens it in front on the page it last showed, as ticking a panel does today
  (`_set_panel_open`).

### 4.4 Survey sections per instrument (part 4)

- When the site has a grid of any instrument other than GPR, the site row's children are
  **section rows**, one per instrument that has something to show, GPR first, then the others in
  the order nsgeo added them: today **GPR**, then **Magnetometer**.
  - The GPR section holds the GPR grids (with their cuts and lines, as now), then any lines on no
    grid.
  - The Magnetometer section holds the mag grids, each with its file beneath it, as now; the rows
    drop their trailing `· magnetometer`.
- A GPR-only site, which is every site made before M19, shows no section rows: its tree is as
  today. *(Claude's call: the sections exist to tell instruments apart.)*
- Section rows start expanded and keep the user's expanded state across rebuilds, as grid rows do
  (#133). A section row is not something to open, select for removal or act on: a click, Delete or
  the context menu on it does nothing.
- Selection, follow-current, badges, removal and the status line keep working across sections.
  The builder checks each place that walks the tree (`_restore_selection`, `item_for_key`,
  `_follow_current`, the known-grids map, `_selected_targets`) for any assumption that grids are the
  site row's direct children.

## 5. Constraints

- The plugin's slot rule: every slot guards its own body and reports, never raises
  (`plugin.py` module docstring).
- QGIS 3.40 to 3.44 and 4.x, through `qtcompat` as elsewhere.
- No survey-file change: this work adds nothing to what a site saves.
- About 30 test files reference `SlicesDock`, `MagDock`, `slices_dock` or `mag_dock`. Keep the
  page classes' public surface so those tests need as few edits as possible; the existing Slices
  and Mag suites must pass.
- Open pull requests touch the same files: #302 (`ui/mag_dock.py`, `ui/processing_dock.py`,
  `plugin.py`; its branch now includes e3564b70, the mag-click rule above, and hides the Mag
  panel's Source box in Whole site), #304 and #301. Part 2 is built after #302 merges, or on top
  of it.

## 6. Tests the builder should include

- **Switch:** absent for a GPR-only, a mag-only and an empty site; two buttons for GPR plus mag; a
  dropdown when given three instruments; lists only instruments the site has; follows a grid being
  added or removed (a site gaining its first mag grid gains the switch).
- **Both on the map:** opening a site with GPR and mag grids draws the mag layer while the GPR
  page shows; with a mag map drawn, switching to GPR leaves the mag layer present, unchanged and
  visible; a mag step or file change while the GPR page shows redraws the mag layer; closing the
  site clears both.
- **Survey picks:** a mag grid click with the Map panel closed opens it in front on the
  Magnetometer page and that grid; with it open behind Processing, it switches page and grid,
  Processing stays in front, and the mag layer shows that grid; a GPR line click with the panel
  open switches to GPR and leaves the GPR grid as it was; with the panel closed it stays closed; a
  Ctrl-click switches nothing.
- **Saved layout:** the Map dock's object name is `nsgeoSlicesDock`.
- **Panels menu:** the five entries in order; Map work opens Survey and Map and closes the rest;
  Default layout docks each panel in its place, tabs Processing, Map and Surfaces with Processing in
  front, docks a floating one back, and leaves a closed panel closed.
- **Survey sections:** a GPR-only site's tree is unchanged; a mixed site has GPR and Magnetometer
  sections with the right children; lines on no grid sit in the GPR section; mag rows have no
  `· magnetometer` inside a section; selection, removal (Delete, context menu) and follow-current
  work across sections; a section row ignores click, Delete and the context menu; expanded state
  survives a rebuild.

## 7. Walkthrough

- **Part 1:** on a fresh copy of `ns_geo`: Surfaces opens below Processing (reproduced); Default
  layout tabs it; after quitting and restarting QGIS it is still tabbed.
- **Parts 2 and 3:** on a GPR-over-mag site (the M19b stand-in, `~/nsgeo-m19b-walk/site`, or
  `~/nsgeo-CAA` with the Seagate drive mounted): three tabs on the right; the switch; a slice and
  the mag map on the canvas together, each kept when switching; Survey clicks; an import; the
  Panels menu; the 3-D view and Export still find the GPR grid. On a GPR-only site (Sunnyside):
  the Map panel is today's Slices panel under a new name.
- **Part 4:** the Survey tree on the same two sites.

## 8. Left to the builder

- Class and attribute names (`MapDock`; whether `slices_dock` and `mag_dock` stay as attribute
  names for the pages), and how the pages are hosted.
- The exact wording of strings that name the panels.
- The sizes Default layout gives the docks.
- Pull requests: part 1 can ship alone first; parts 2 and 3 together; part 4 alone, before or after.

## 9. Calls made by Claude (check these)

1. **Default layout** as a Panels menu entry is how part 1 is fixed, rather than nsgeo re-tabbing
   panels by itself on every start, which would overrule layouts chosen on purpose.
2. The Map panel takes the Slices panel's object name so saved layouts carry over.
3. No switch when the site has one instrument or none.
4. A GPR click in Survey switches the page only when the Map panel is open, and leaves the chosen
   GPR grid alone.
5. The page shown when a site opens is GPR if there is any GPR, and is not remembered. (The mag
   map is drawn either way, per the owner's answer.)
6. The mag page draws on every change while hidden, not only at site open.
7. Shift + scroll steps the GPR depth whichever page shows.
8. Survey sections appear only when the site has a non-GPR grid; a GPR-only site's tree is as today.
9. The name **Map** for the panel, and **Map work** for the layout.
