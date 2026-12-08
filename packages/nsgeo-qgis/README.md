# nsgeo QGIS plugin

GPL-2.0-or-later. Consumes the MIT `nsgeo` core from `../nsgeo-core`; contains no
signal processing (a test enforces it).

## Features

The [getting-started guide](../../docs/guide/getting-started.md) describes
everything the plugin does: sites and grids, import, processing, picks, and time
and depth slices, and lines placed along an RTK GPS track (**Add data ▾ ▸ GPR…**, placed by GPS).
The two sections below record how the map link and picking behave in more detail.

### The map ↔ profile link

Hovering a line on the map canvas previews its radargram in the profile
dock, and the profile's trace cursor and selected range draw back onto the
map. Hovering is ambient — it does not take over the canvas, so pan,
identify and select all keep working while it is on.

A preview is **not** the line you are working on. It drives the view and
nothing else: the processing dock, the gain strip and every operation that
edits a stack stay pointed at the working line, and the profile says so
while a preview is showing. To work on a previewed line, select it with
QGIS's Select tool.

### Picking

Turn **Pick** on in the nsgeo toolbar and click the radargram, or Shift+click
with it off. A pick records the trace and the two-way time — the time is the
truth; the distance along the line, the depth and the velocity are recorded
alongside it as conveniences that can be recomputed.

Picks are authored data. They live in the site GeoPackage's `picks` table,
which is the one table `survey.nsgeo.json` cannot regenerate, and they are
written the moment you make them — there is nothing to save. The table is
editable in QGIS like any other layer, so a pick can be given a note or other
attributes, or deleted, with the ordinary tools.

A pick is a trace and a time on its line, and it follows the line. Editing the
grid or the line, or moving the line to another grid, moves its picks too, and
its depth and velocity follow the line's current velocity. A pick dragged on
the map goes back onto its line when the layer's edits are saved. To move a
pick along its line, delete it and pick again.

A pick can be deleted on the profile: right-click it with **Pick** on, or
Shift+right-click it with **Pick** off. The pick that would be deleted is
outlined first. Ctrl+Z on the profile undoes the picks made and deleted there
since the site was opened, newest first. A deleted pick comes back with all its
attributes, including its note and its surfaces. A pick with unsaved edits in the
picks layer has to be saved or discarded on the map before it can be deleted
from the profile.

Picks go on the **working line** — the one the processing dock is bound to —
never on a line you are only previewing by hovering the map. Shift+clicking a
preview says so rather than doing nothing. Select the line on the map first if
you meant to pick on it.

Selecting a pick or a DZX mark on the map opens its line and moves the profile
cursor to its trace. Marks are derived from the DZX sidecar and stay read-only;
picks are yours.

## Development install

```bash
python packages/nsgeo-qgis/scripts/dev_link.py      # symlink into the QGIS profile
```

For QGIS 4, whose profiles live under `QGIS4/`, add `--qgis-major 4`:

```bash
python packages/nsgeo-qgis/scripts/dev_link.py --qgis-major 4
```

Then enable **nsgeo** in QGIS's plugin manager. The plugin finds the core source
through the symlink's real path; no `pip install` into QGIS's Python is needed.
Use the Plugin Reloader plugin after edits.

## Tests

Two tiers. `tests/pure` needs no QGIS and runs in the normal `.venv`. `tests/qgis`
needs the QGIS Python bindings and an offscreen display:

```bash
python3 -m venv --system-site-packages .venv-qgis     # from the interpreter QGIS uses
.venv-qgis/bin/pip install pytest
QT_QPA_PLATFORM=offscreen .venv-qgis/bin/python -m pytest packages/nsgeo-qgis/tests -q
```

The `qgis/` directory skips itself when `qgis` is not importable.

### What to run locally, and what CI runs

CI runs every tier on every push: the core and `tests/pure` on Linux, macOS and
Windows, and `tests/qgis` whole in QGIS 3.44 and 4.2. What CI cannot run is
anything that needs the real surveys, because they are gitignored. So before
pushing:

```bash
# the core and tests/pure, whole: a few minutes, real-data tests included
.venv/bin/python -m pytest packages/nsgeo-core/tests packages/nsgeo-qgis/tests/pure -q
# the QGIS-tier files you changed, plus every real-data test in that tier (~1 min)
packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_x.py
packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis -m real_data
```

Then check the branch's CI run, which covers the rest of the QGIS tier on both
versions. A whole local run of `tests/qgis` takes about 25 minutes on a 4-core
machine, and several at once take longer each than running them in turn. When
one is needed, `qgis_tests.sh full` waits for any other `full` run on the
machine to finish first.

`-m real_data` selects every QGIS-tier test that carries a skipif naming
`tests/data/local`, as `needs_real_data` does, plus any marked
`@pytest.mark.real_data` by hand. A test that skips for want of the data
without the mark fails, so CI, which has no data, catches one the selection
would miss.

A passing run deletes its `tmp_path` folders when it ends; a failing run keeps
them, under pytest's usual `/tmp/pytest-of-<user>/`.

To test against either QGIS major without installing it, run the suite in the
official image with `scripts/in_qgis_docker.sh`. It copies the worktree to a
throwaway `/work`, installs pytest, and makes the real-data symlinks resolve:

```bash
packages/nsgeo-qgis/scripts/in_qgis_docker.sh qgis/qgis:4.2 \
    python3 -m pytest packages/nsgeo-qgis/tests -q -p no:cacheprovider
packages/nsgeo-qgis/scripts/in_qgis_docker.sh qgis/qgis:3.44 \
    python3 -m pytest packages/nsgeo-qgis/tests -q -p no:cacheprovider
```

CI runs the same two images. The Slices panel's width is pinned to the Processing
panel's minimum by `test_plugin_slices_width.py`.

## Building the release zip

```bash
python packages/nsgeo-qgis/scripts/build_zip.py      # writes dist/nsgeo_qgis-<version>.zip
```

The zip holds one folder, `nsgeo_qgis/`, with the core vendored at
`nsgeo_qgis/_vendor/nsgeo/`. `_vendor/VERSION` records the commit, which About
shows as `build <12 hex>`; a development checkout shows `development checkout`
instead. The zip is built from tracked files only. The build refuses a dirty
tree unless given `--allow-dirty`, and refuses any file type outside its
allowlist. A build with uncommitted changes records `<sha>+dirty`, which About
shows as `build <12 hex>+dirty`, and `--tag` refuses `--allow-dirty`.

Releases are built on Linux CI. The build copies files from the working tree as
they are, so a hand build on Windows with git's `core.autocrlf` on can ship
files with CRLF line endings, which a CI build would not.

To check a zip in real QGIS, install it into a fresh profile and start QGIS under
xvfb with the smoke probe:

```bash
packages/nsgeo-qgis/scripts/in_qgis_docker.sh qgis/qgis:4.2 \
    bash packages/nsgeo-qgis/scripts/smoke_install.sh dist/nsgeo_qgis-<version>.zip
```

## Releasing

The plugin and core versions move together. `metadata.txt`, `nsgeo/__init__.py`
and the core's `pyproject.toml` must agree, and a test checks that they do. To
release:

1. Add `docs/releases/<version>.md`. It becomes the GitHub release's text, so use
   absolute links.
2. Merge to `main` and wait for CI to go green.
3. Push the tag `v<version>`.

CI then builds the zip with `--tag`, which refuses a tag that does not match the
version or has no release notes. It smoke-tests the zip in QGIS 3.40, 3.44 and
4.2, and publishes a GitHub release with the zip attached.
