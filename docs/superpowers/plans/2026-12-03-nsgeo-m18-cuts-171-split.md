# M18, #171 batch B: split `cut_sections.py` (a move, nothing else)

Refs #171, section 5, first bullet. Batch A (PR #255) did the rest of
sections 1 to 7 except the Survey panel items and the `solve_section_level`
canvas. Those stay open.

## The rule

A pure move. No logic, naming or behaviour change. Tests change only where
they name a module: an import, or a `monkeypatch.setattr` target that has to
follow its name to the module that now looks it up.

## The split

`cut_sections.py` was about 1050 lines doing five jobs: source resolution, the
cache, the waiting list, the solve state machine and holding cubes. The issue
asks for `_CutSolve` and the holding helpers to be extracted.

| Module | What moved there |
| --- | --- |
| `cut_section_data.py` | `CutSource`, `CutSection`, `_solved_provenance`, `_Entry` |
| `cut_cubes.py` | `_Failure` and the `_CubeHolding` mixin: `_too_big`, `_failure_for`, `_unhold_other`, `_hold`, `_drop_cube_of`, `_release_cubes` |
| `cut_solve.py` | `CUT_SOLVE_REST_MS`, `CUT_REDRAW_MS`, `CUT_THREAD_NAME_PREFIX`, `_SolveInputs`, `CutLevelJob` and the `_CutSolve` mixin: `_sync_count` and the whole "minimum curvature, behind the kriging" group (`_arm` to `_publish`) |
| `cut_sections.py` | the module docstring, the message texts, `SCOPE_LABELS` and `CutSections`: source, sections, `_preparing`, `_drop`, `_relabel`, picks and columns, `_cut`, building, redraws, `dispose` |

**Mixins, not a composed object.** `CutSections(_CubeHolding, _CutSolve,
QObject)`. A composed `_CutSolve` would need its own copy of the state, or a
back-reference with every `self._working` rewritten as `self._solve.working`.
That is a renaming and a change of ownership, not a move. As mixins the method
bodies move byte for byte, and the state stays on the one instance, made in
`CutSections.__init__` as before. Each mixin declares the attributes and host
methods it uses under `TYPE_CHECKING`, so the contract is written down without
adding anything at run time.

**Re-exports.** `cut_sections` still offers every name that code or tests
import from it: the texts, the three constants, `CutLevelJob`, `CutSection`,
`CutSource` and `CutSections` (`__all__`).

**Monkeypatch targets.** Module globals are looked up in the module that
defines the function using them, so three test targets follow their names:
- `DEFAULT_BUDGET_BYTES` is patched on `cut_cubes`, where `_too_big` reads it.
- `CUT_SOLVE_REST_MS` is patched on `cut_solve`, where `_arm` and `_on_window_changed` read it.
- `solve_section_level` and `solve_section_level_whole` are patched on `cut_solve`, where `CutLevelJob.run` calls them.

## How the move is shown faithful

- Every non-blank line of the old file appears in the four new files, compared
  as a multiset. The only lines lost are import lines, regrouped, and the
  `class CutSections(QObject):` line, which gains its two mixins. The only
  lines added are imports, module docstrings, the two mixin headers with their
  type-only declarations, a docstring paragraph naming the modules, and
  `__all__`.
- `ruff check` and `ruff format --check` are clean.
- The QGIS tier's cut, profile and map-link tests run unchanged apart from the
  module targets above. CI runs the whole tier on 3.44 and 4.2.
