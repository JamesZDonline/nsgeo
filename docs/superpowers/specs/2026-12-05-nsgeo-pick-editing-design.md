# Deleting and undoing picks on the profile (#36): design

## Intent

Picking is a fast, repeated gesture. You click along a reflector, and some of those clicks will be misjudged. Today the only way to correct one is a five-step detour through the map's editing tools (M8 acceptance walkthrough, step 13). This change lets you fix a pick without leaving the profile.

## Decisions (the owner's, 2026-12-05; all as recommended in the questions file)

1. **Gesture.** In Pick mode, a right-click within 10 px of a pick marker deletes the nearest pick. With Pick off, or in Velocity mode, Shift+right-click does the same. A plain right-click in Velocity mode still discards velocity fit points. While a right-click would delete a pick, the marker under the pointer is outlined.
2. **Delete only.** Moving a pick is left for a later issue, after #35.
3. **Undo.** Ctrl+Z (the platform's Undo key) on the profile undoes this session's pick actions made from the profile, newest first. Undoing a pick you made deletes it. Undoing a delete puts the row back exactly as it was: every attribute, including the note, the surfaces (`feature_id`) and `created`. There is no redo. The history is cleared when the site closes. After a delete, the message bar names the deleted pick and says that Ctrl+Z puts it back.
4. **No confirmation dialog.**
5. **Map editing.** The profile refuses to delete a pick that has unsaved edits in the `picks` layer's edit buffer, and it uses the same `unsaved_among` check that surfaces use. Every other pick can be deleted even while the layer is in editing mode. Deletes and restores go through the data provider, as adds already do, and announce themselves with `picks_changed`.

## Calls of mine (stated in the questions, not objected to)

- The same gesture and the same undo work on an open cut. A cut pick drawn on another clock is not drawn, so it cannot be hit.
- Deleting on a preview is refused with a message, as picking on a preview is.
- Undo skips an action it can no longer honour, and says why on the message bar. This covers a pick removed on the map, and a pick that since gained a note or a surface or has unsaved map edits. Undoing such a pick would delete authored data that undo cannot then give back. The skipped entry is dropped, so a following Ctrl+Z goes on to the next action.
- The undo history covers every line and cut in the session, not only the one on screen. Its message names the line or cut it acted on.
- A restored pick is placed on the map from its line's current geometry, as a new pick would be. Its attributes come back verbatim. This applies to all of the table's columns, including any column the user added in QGIS.
- Ctrl+Z works while the radargram has keyboard focus, which it takes when clicked. The radargram claims the shortcut before QGIS's own Undo action, so the map's Ctrl+Z is untouched whenever the profile does not have focus.

## Approaches considered

- Gesture: a right-click menu (one extra click on every correction), or Alt+click (unreliable on Linux, where window managers take Alt+drag). Both were rejected in favour of a direct right-click, which matches the profile's existing right-click discard in Velocity mode.
- Safety: a confirmation dialog on every delete, or only for picks in a surface or with a note. Both were rejected because undo restores everything.
- Map interplay: refuse whenever the layer is in editing mode, or delete through the edit buffer. Both were rejected. The first blocks the profile for no reason, and the second contradicts "a pick is on disk the moment it is made".

## Non-goals

Moving a pick. Editing a pick's note from the profile. Multi-select or box-delete. Horizon editing (spec §8). Redo. An undo history that outlives the site session.
