# M19 follow-ups (#306): design of the two choices left to the builder

Issue #306 gathers what M19a (#267) and M19b Plan A (#302) left behind. Most of
it is settled by the issue itself. Two items leave a choice of how to build:
the speed work in item 4 and the module boundary in item 8. This note records
both. The UI-visible "Decisions to make" in #306 are the owner's and are not
decided here.

## Item 4: speed

### Intent

A cell or interpolation change, a moved grid or a traverse correction must not
re-run every grid's steps. **Apply to mag grids…** must redraw the map once, not
once per grid. A step change on a grid the Mag panel does not draw must not
redraw it. The map and the export must give exactly the readings they give
today. Missing readings are never filled or moved, and the `.dat` files are
never changed (M19a Q13, M19b).

### Approaches for the cleaned-readings cache

1. **A second LRU in `MagEngine`, keyed by what the steps read** (chosen). The
   key is the file's path, size and modification time on disk, its `MagSetup`,
   the canonical JSON of its steps and the difference index. The value is the
   read-only array the steps gave. `grid_map` looks it up before running a
   stack. The steps read nothing else: not the grid, not the traverse scales
   and shifts, not the cell or finish. So a moved grid or an Edit lines change
   reuses the cleaned readings, and a new key is made whenever anything the
   steps read changes.
2. **Reuse the session's live stack** (`mag_stack_for`). It already holds every
   intermediate. But the engine is Qt-free and session-free by design (its
   module docstring), the live stack is shared and mutable, and Difference
   needs `difference(i)` on the same stack. Rejected: it couples the engine to
   the session for little gain.
3. **Key by the `MagFile` object.** Simple, but a traverse correction or a
   setup change makes a new object, and the first would re-run the steps for
   nothing. Rejected.

### Approaches for the redraws

1. **Compare with what was drawn** (chosen). The panel already records, for
   each grid it drew, the grid key, the file and the steps (`_drawn`), and
   compares them while it is closed. A step change now redraws only when the
   changed grid is one the scope draws and its steps differ from those last
   drawn (or it was not drawn: refused, or nothing drawn yet). Apply to mag
   grids writes every target before it emits, so the first signal's redraw
   already reads every new stack and the rest find nothing changed. It stays
   synchronous, which the existing tests and the Difference view rely on.
2. **Defer to a zero-length timer.** Coalesces any burst, but every redraw
   after a step change becomes asynchronous, and the page and the map stop
   agreeing for one event-loop turn. Rejected.
3. **A new batch signal from the session.** More signals to pin, and every
   listener must learn it. Rejected.

## Item 8: the module boundary

### Approaches

1. **A mixin in `nsgeo_qgis/session_mag.py`** (chosen): `MagSessionMixin` holds
   the magnetometer part of `SiteSession`: the Processing panel's mag target
   (`current_mag_grid`, `open_mag_grid`), the grids-and-files API
   (`mag_grids` … `set_mag_view`, `edit_traverses`, `change_mag_setup`) and the
   mag-step API (`mag_steps` … `delete_mag_preset`). `SiteSession` inherits it,
   so every public call stays where callers use it. Signals stay declared on
   `SiteSession` (a `pyqtSignal` must live on the `QObject` subclass), and so do
   `__init__`'s fields. It is one commit, a pure move, readable with
   `git diff --color-moved`.
2. **A helper object** (`session.mag.steps(...)`). A cleaner seam, but it
   changes every caller in the plugin and the tests, which is not a pure move.
   Rejected for this PR.
3. **Move only the step API** (about 110 lines). The smallest change, but it
   leaves the grids-and-files half in `session.py`, so the boundary would be
   "mag steps" rather than "magnetometer". Rejected.

## Left to the builder

The wording of new status text follows the existing CRS sentence ("Left out of
the whole site, being in another CRS: …"). Anything else visible that #306 does
not settle goes to firstmate as a question.
