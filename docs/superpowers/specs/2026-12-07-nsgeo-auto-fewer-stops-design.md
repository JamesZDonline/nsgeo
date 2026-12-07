# Ramp… runs Fewer stops by itself on a dense ramp

Status: designed with the owner, 2026-12-07 (questions answered "go with recommendations").
Issue: #294. Builds on #183 (the live ramp, Fewer stops) and #283 (#239/#240, histogram and Min/Max).

## Why

Ramp… opens QGIS's Select Color Ramp dialog live on the slice. On a ramp such as QGIS's Turbo,
with about 250 stops, the stop strip is too dense to use until the user clicks **Fewer stops**.
At the #283 walkthrough the owner asked for that click to happen by itself.

## What it does (the owner's answers)

1. **When:** only as Ramp… opens. It never runs again while the dialog is open.
2. **Threshold:** more than 20 stops, the two ends included (the Fewer stops box's own
   counting; 20 is that box's top value). QGIS's `stops()` holds only the inner stops, so the
   test is `len(stops()) + 2 > 20`.
3. **How many:** the Fewer stops box's value as the dialog opens: 7. The box is not
   remembered between openings.
4. **Which ramps:** only continuous ramps whose ends and stops are all fully opaque. A dense
   discrete or partly transparent ramp opens as it is: Fewer stops drops transparency and, on a
   discrete ramp, changes the number of classes. The button still works on them.
5. **Cancel:** puts back the dense ramp the dialog opened with, as for any other change; the
   original is copied before the automatic run.
6. **Telling the user:** a one-line note beside the Fewer stops row, shown only when the
   automatic run happened: "The ramp's N stops were redrawn as 7. Cancel puts them back."

## Approaches

- **Chosen: run the Fewer stops slot from `LiveRamp.open()`** after the rows are built, with
  a predicate in `own_colours` deciding whether the ramp qualifies. One code path with the
  button; the `changed` signal puts the ramp on the slice as a click does.
- Reduce the ramp before handing it to the dialog: the dialog's own original would then be the
  reduced ramp and Cancel would need its own special case. Rejected.
- Reduce it on the layer when the user switches to their own colours: changes the slice
  without Ramp… ever opening, outside the issue. Rejected.

## Builder's calls

- The predicate is `own_colours.wants_fewer_stops(ramp, most)` so the QGIS-tier tests can
  check the counting and the ramp kinds directly.
- `_MOST_STOPS = 20` in `live_ramp.py` sets both the box's top and the threshold.
