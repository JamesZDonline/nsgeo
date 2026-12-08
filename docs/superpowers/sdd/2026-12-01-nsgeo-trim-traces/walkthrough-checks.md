# Walkthrough checks: Trim traces (M17c Plan C, #241)

For the author, on the real surveys. "Survey 1" is the sixty-line GPS survey; "survey 2" is the second GPS survey (grid2); "the tape lines" are the ten campus lines. Line names are the file names; every number below is a trace number (0-based) or a count. Where a check says "suggested", turn **Trim traces** on first.

## The main line, FILE__016 (survey 1)

**T1. A carry is drawn empty by itself.** Open FILE__016 with Trim traces off, True distance. Expect one hatched gap where the cart was carried, with no red squeezed band. Point at the gap: the read-out says "(gap)" and nothing about traces left out.

**T2. The spin is suggested.** Turn Trim traces on. Expect the line to draw one column per trace, one dashed orange outline with the chip `spin? 355–421`, and one strip row "Suggested · Spin filler", traces 355–421, reason "67 near-identical traces; operator marks at 354 and 421". The strip header says "1 to check". Turn it off and on again: the outline goes and comes back; the picture of the data does not shift.

**T3. Look at a slice before trimming.** With Trim traces off, build a slice across the stretch and note how it looks at the spin (a flat band where the spin lies).

**T4. Trim it.** Press Trim on the row. Expect the row to read "Trimmed · Spin filler" with Undo, the strip header "all decided", the columns 355–421 hatched, and the Survey panel's badge for FILE__016 to turn grey "1 trimmed". On the map, that stretch of the line is dashed.

**T5. The slice after.** Rebuild or refresh the slice across the same ground. Expect the flat band gone and the stretch empty, not filled with data.

**T6. Read-out.** Turn Trim traces off. Point at traces inside 355–421: the read-out says "(trimmed: traces 355–421)". Point at a trace outside: no note.

**T7. Undo.** Turn Trim traces on, press Undo on the row. Expect the suggestion to come back (dashed outline, "Suggested"), the hatch to go, and the badge to read 1 again. Rebuild the slice: the band is back.

**T8. Keep.** Press Keep on the suggestion. Expect "Kept · Spin filler" with Undo, "all decided", and no outline. Switch to another line and back, and turn Trim traces off and on: it is not suggested again. Press Undo: it is suggested again.

**T9. Drag an edge.** Click the outline, so it turns solid with a handle on each side. Drag the right handle by a few traces. Expect it to snap to whole traces, the strip row's numbers to follow, and the chip to follow. Drag it onto a neighbouring trimmed stretch (make one first, see T13): it stops there.

## FILE__028 (survey 1)

**T10. Both carries.** Open FILE__028 with Trim traces off. Expect gaps drawn empty at both carries (steps at 841 and 855, then 1269, 1270 and 1275 in the last one), no red band, no "left out" in any read-out.

**T11. The first spin.** Trim traces on. Expect a suggestion at 842–921 (it starts at 842, not 843, because the operator mark at 841 starts it). Check the edge is right and drag it if not.

**T12. The second spin is patchy.** Expect nothing found by content in 1283–1352; what shows there is the GPS squeeze, about 1282–1353, with the reason "squeezed by the GPS". Trim it, or drag your own stretch over the spin and see it listed as "Trimmed · Yours".

**T13. Your own stretch.** With Trim traces on, drag across clean profile (no outline). Expect the traces to be trimmed at once, a row "Trimmed · Yours" with Undo, and no Trim/Keep buttons. Dragging over part of an existing trimmed stretch: the new row loses the overlap, the old one is unchanged.

**T14. FILE__028's window between traces 842 and 856 counts as a carry.** With Trim traces off, look at traces 842 to 856: the GPS moved 1.17 m while the wheel turned for 14 traces, so this window is now one long step, and trace 855 to 856 is a gap step (0.96 m). Expect a short hatched gap there. Say whether it looks right next to the spin at 842–921 (the spin lies after the carry, so it should).

## FILE__011 (survey 1)

**T15. The pause at the start.** Trim traces on. Expect a suggestion 31–41. Expect nothing at the gap near trace 652: it is drawn empty with Trim traces off, and needs no trim.

## A tape line

**T16. A tape line with a spin.** I ran the spin finder over the ten tape lines (FILE__001 to FILE__010). Nine give nothing, and only FILE__008 gives one: traces 39–49 (11 near-identical traces, no operator mark), near the start of the line. It is probably a pause at the start, not a carry and spin. FILE__007 has one operator mark, at trace 634. No tape line has a clear carry-and-spin, so a real one is not available. Open FILE__008, turn Trim traces on, and judge whether 39–49 is a pause or filler. If you accept it, trim it and check the profile draws it hatched with the drawing one column per trace as before. If not, press Keep.

## Picks, velocity, Undo

**T17. A pick on a trimmed stretch.** On FILE__016, make a pick inside 355–421 before trimming, and another outside it. Trim 355–421. Expect the pick inside to turn grey, and not to be deleted. Click a trimmed column in Pick mode: no pick is made. Build a surface or open the 3D view or the ParaView export with both picks: the grey pick is left out.

**T18. Undo brings the pick back.** Press Undo on the row. Expect the pick red again, exactly where it was, and back in the surface, 3D view and ParaView picks.

**T19. A velocity fit point on a trimmed stretch.** Save a velocity fit with a point inside the stretch, then trim the stretch. Expect the point greyed and the fit not to use it; Undo brings it back.

**T20. The modes are exclusive.** Turn Trim traces on, then Pick: Trim traces goes off. Turn on Velocity: Pick goes off. Turn Trim traces on: Velocity goes off. With a cut open, Trim traces is greyed out.

**T21. Save and reopen.** Trim two stretches, keep one, press Save site, close the site and reopen it. Expect the trims, the kept row and its reason text back. Suggestions that were undecided are suggested again, not saved. The DZT files are unchanged.

**T22. The Survey panel badges.** With Trim traces on, expect a number on each line of the grid with undecided suggestions (they fill in while it works in the background), and a grey "n trimmed" on a line with only decided stretches. With Trim traces off, no badges.

**T23. Circles on the map.** With Trim traces on, expect the open line's suggestions circled on the map. Turn it off: they go. Trimmed stretches stay dashed.

## Things earlier tasks flagged

**T24. Survey 2 has more carry gaps.** The second survey now shows a gap on 7 lines instead of 3. Open the four new ones and check each: the gap should lie where the cart was carried, and the traces after it should look sensible, not stretched. Say if any gap looks wrong.

**T25. Trimmed dashes and RTK-gap dots.** On the map, the dashes over trimmed stretches sit near the dots that mark stretches without an RTK fix. Check they can be told apart, and that the map is not busy. This is the easiest thing to drop if it is (C7).

**T26. The Profile bar at 900 px.** Dock the Profile panel at 900 px wide. Expect every button in the bar, including Trim traces, to fit without cutting. Expect the colormap box, the Fit button and the gain slider to be a little narrower. Pick **Fit height** there: the buttons after it may nudge by a few pixels. Widen the panel and they are back to full size.

**T27. A stretch all trimmed.** Trim every trace of a line (drag across the whole profile). Expect the profile to say "Every trace on this line is trimmed", slices to skip the line and name it, and nothing to raise. Undo restores the line.

**T28. Processing is untouched by the toggle.** On a GPS line set to True distance with a processing stack, turn Trim traces on and off: the processed picture (apart from the outlines and one column per trace) is the same; Spacing is unchanged.

**T29. An edit after a trim.** Trim a stretch, then change the line's placement (Edit lines travel shift, Move to grid or Spacing). Expect the trims to stay, and the slices to prepare again without the trimmed traces.

**T30. A site made with trims opens in 0.4.0?** It should not: it should refuse the site (a site with trims saves in a newer format). Try only if 0.4.0 is at hand.
