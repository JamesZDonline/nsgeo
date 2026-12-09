# M17d: a line that lost its RTK fix is handed on to Grid

**Status:** design, 2026-12-09. Short design: a small change to Add data's GPS page and its
hand-on to the Grid page. Branch `nsgeo-m17d-place-by-gps`, off main `f373e03a`. Part of #134.

## Why

The author's case, in their words: "a GPS grid where we lost fix for a few lines so the GPS quality
is not sufficient to accurately place those lines amongst their neighbors." The fix was lost for
the whole line. The neighbours are placed by RTK to a few centimetres; the line without RTK is
placed on ordinary GPS, which scatters by a metre or two, so it lands in the wrong place among them.
Placed by the tapes, between its neighbours, it would sit where it was walked.

nsgeo did this until M21. Before it, a DZT with no RTK-fixed position was refused in GPS mode and
handed on to the Grid page, with its Offset and Dir guessed from the GPS lines either side of it
in file order (M17b, decision 15; `gps_import.guess_tape_rows`). M21d (`7e0c34c0`, merged in #303
on 2026-12-08) started placing every log without RTK on its fixes, so MALÅ and SEG-Y lines, which
never have RTK, could be placed at all. That took DZTs whose GPS never fixed along with them.

The author drew the distinction that matters: "The Mala and segy lines were not gridded and didn't
have rtk. We're talking about where we have rtk but it drops out (or we lose a file or something)."
In a survey that never had RTK the fixes are the best placement there is, and there are no
accurate neighbours to guess from. In an RTK survey, a line without RTK is the odd one out.

## Goals

- In an RTK survey, a line without RTK is handed on to the Grid page with its guess, as before M21.
- In a survey with no RTK at all, every line is placed on its fixes, as since M21.
- The author can overrule the rule on any line without RTK, either way, before Import.
- A replacement line added on its own to a grid that already holds RTK lines is handed on too.

## Non-goals

- **The spec's Place by GPS** (GPS lines spec, C9: a tape line moved onto its GPS track in place).
  Calling this work "Place by GPS" was a misreading: the author's case runs the other way. It is
  dropped from M17d; it can come back as its own item if a need turns up.
- **Grid outlines with holes** (GPS lines spec §5.4, C13): set aside by the author on 2026-12-08;
  they wait with #130 in the roadmap's wishlist.
- **A line that loses its fix part way.** It has two or more RTK fixes, is placed by those and
  bridged straight across the gap, before M21 and since; nothing here changes it.
- **Lines already in a site.** No right-click "Place by tape" on an imported GPS line; the author
  needs the hand-on at import only.
- **Saving the choice.** It is made at import and leaves nothing new in the site file: a line
  handed on goes in as an ordinary tape line on the grid, as hand-on lines do today. No schema change.

Anti-goals, which would make this a failure even if it worked:
- a survey with no RTK (every MALÅ and SEG-Y import so far) importing any differently from today;
- a line with RTK ever handed on;
- any change to a site's existing lines.

## Approaches

1. **Decide from the other lines, with a per-row override** (chosen). A line without RTK is handed
   on when any line in the import, or any GPS line already on the target grid, is placed by RTK.
   The author asked for "a mechanism to tell it to hand it back", which is the override.
2. **One switch on the GPS page** for lines without RTK: place on their fixes or hand on, starting
   from approach 1's answer. Explicit, but a dialog-wide control on a busy page for a case the
   rule gets right, and it cannot treat two lines of one import differently.
3. **By file type**: DZTs handed on, MALÅ and SEG-Y placed on their fixes. Simple, but the wrong
   reason: a DZT survey with plain GPS would be handed on with no neighbours to guess from, and a
   future MALÅ survey with RTK would be wrong the other way.

## Design

1. **What counts as a line without RTK.** A row whose log has fewer than two RTK-fixed positions:
   `anchor_rule(log) == ANCHOR_ALL`, which is also what the row's "no RTK fix: placed on its n GPS
   fixes as recorded" status says today. A line with two or more RTK fixes is an RTK line however
   long its bridges are.
2. **The rule.** The import is an RTK survey when any row in it is an RTK line (a refused row
   counts, for example one already in the site), or, when the target is an existing grid, any GPS
   line on that grid has `anchor_on == ANCHOR_RTK`. In an RTK survey every row without RTK starts on
   **Grid**; otherwise every one starts on **GPS fixes**. A tape-only grid has no GPS lines, so it
   contributes nothing.
3. **The Place by column.** A new column on the GPS page, after **Without RTK**:
   - an RTK line: `GPS`, plain text;
   - a line without RTK: a drop-down, **GPS fixes** or **Grid**, starting from the rule;
   - a file with no GPS log or fewer than two positions (handed on today): `Grid`, plain text;
   - any other refusal (already in the site, outside the grid, outside what the CRS can place,
     unreadable, the lesser file of a MALÅ pair): empty.

   ```
   File       Traces  RTK fixes  Without RTK  Place by        Status
   FILE__011    812      61         0 m       GPS             ready
   FILE__012    790       0        31 m       [Grid      ▾]   no RTK fix, where other lines have one: handed on to Grid
   FILE__013    805      58         0 m       GPS             ready
   FILE__014    798       —          —        Grid            no DZG beside it
   ```
4. **A row on Grid** is not ready: it is not counted in the Import button, does not stretch a new
   grid, and is not smoothed. After Import it is handed on with the files GPS cannot place, in file
   order, with its guess. Its Status reads *no RTK fix, where other lines have one: handed on to
   Grid*. Set to **GPS fixes**, it is ready and reads as today (*ready · no RTK fix: placed on its
   283 GPS fixes as recorded*), and **Smooth (m)** applies to it.
5. **A choice the author made sticks.** Re-planning the rows (a new target grid, files added or
   removed, a new Smooth value) re-applies the rule only to rows the author has not changed.
6. **The Import button** names both parts when there is a hand-on, for example *Import 59 line(s)
   into North, hand on 1 to Grid*.
7. **Import with nothing for GPS.** Into an existing grid, Import is enabled when no row is ready but
   at least one would be handed on, and goes straight to the Grid page with those files and their
   guesses. Into a new grid it still needs a ready row, since the grid is fitted around the GPS
   tracks. This also lets a lone file with no DZG be added to an existing GPS grid this way, which
   today greys Import out.
8. **Guesses lean on the grid's lines too.** The neighbours `guess_tape_rows` interpolates between
   include the GPS lines already on the target grid, not only this import's, so a replacement line
   added on its own is guessed between the lines walked either side of it.
9. **The guide** (Add data's GPS steps, step 5 and the hand-on paragraph) and the README roadmap say
   what happens to a line without RTK in each kind of survey, and how to change it.

## Left to the builder

- Where the rule and the per-row choice live. The rule and the leftovers stay Qt-free in
  `gps_import.py`, where `test_pure_gps_import.py` can reach them; the column, drop-down and button
  live in `ui/gps_import_dialog.py`; the hand-on in `ui/add_data_dialog.py`.
- How the grid's existing lines join the file order for guessing. By file name is the obvious
  merge: GSSI names (`FILE__012`) sort in walking order.
- The exact Status and button wording, kept in the page's existing voice.

## Testing

- **Qt-free**, with the synthetic DZGs from `tests/dzg_data.py` (`write_dzg`), fixes rewritten to
  float for the lines without RTK:
  - an import of RTK lines and one line without RTK: that row starts on Grid and is a leftover;
  - an import with no RTK at all: every row starts on GPS fixes, nothing is handed on, and the
    lines are placed as today;
  - an existing grid holding RTK lines, and one file without RTK: Grid;
  - a tape-only grid and a file without RTK: GPS fixes;
  - an overruled row, both ways, and a re-plan that keeps it;
  - a guess for a lone replacement line, between two of the grid's existing lines.
- **QGIS** (`test_plugin_add_data_dialog.py`, run on its own): the column's three kinds of cell, the
  drop-down changing the button and the Status, Import with no ready row into an existing grid going
  to the Grid page, and into a new grid still greyed out.
- **Walkthrough**, on a local copy of the with-dzg lines with one line's DZG rewritten so every fix
  is float (as GPS lines spec §10 does for dropouts), never committed: the line handed on between
  its neighbours; switched to GPS fixes and placed on its scatter; a MALÅ or SEG-Y import unchanged;
  one replacement line added on its own to the grid, guessed between its neighbours.
- **Privacy.** No real coordinate or site name in any committed file, test, doc or message.
