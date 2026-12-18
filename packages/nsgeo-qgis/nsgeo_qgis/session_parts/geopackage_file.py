"""Which file is an open site's GeoPackage.

`resolve_package` decides it, once, each time `SiteSession._install` opens
or creates a site: normally `GPKG_FILE`, and a package named before I5 is
adopted when that is safe. `sqlite_journals` names the SQLite journals
that make renaming a package unsafe. The answer is the session's
`gpkg_path`; open layers.py's `SiteLayers` next, which creates the
package's tables and writes into it.
"""

from __future__ import annotations

from pathlib import Path

from qgis.core import Qgis

from nsgeo_qgis.log import log as _log

# Fixed, not derived from the folder name. Final review, I5: the survey
# JSON is deliberately portable -- save_site()'s docstring says the
# project directory can be moved intact -- and naming the package after
# the directory broke that for the one table the JSON is not the source
# of truth for. Renaming Site1/ to Kavusan2026/ once the fieldwork had a
# name left every authored pick in Site1.nsgeo.gpkg, unreachable and
# unmentioned. See resolve_package() for the packages already
# written under the old rule.
GPKG_FILE = "site.nsgeo.gpkg"
_GPKG_SUFFIX = ".nsgeo.gpkg"
# SQLite finds these by the database's *current* filename, so renaming the
# database alone orphans them. See resolve_package(). `-shm` is not even
# movable in principle -- it is shared memory backing a live `-wal`,
# meaningless once detached from it.
_SQLITE_JOURNALS = ("-wal", "-shm", "-journal")


def sqlite_journals(package: Path) -> list[Path]:
    """Journal files SQLite would resolve from `package`'s current name.

    A GeoPackage is a SQLite database, and SQLite derives `-wal`,
    `-shm` and `-journal` from whatever the database file is called
    *now*. That is the whole reason the package cannot simply be
    renamed: the journals do not follow it, and everything committed
    since the last checkpoint lives in them.

    The check for any code that copies, moves, renames, backs up or
    syncs the package as a file (#23): call this first and refuse, or
    move every journal with it. `resolve_package` is the one such
    place today. Table operations inside the database
    (`SiteLayers._rebuild_picks`' renames and drops) are not file
    operations and need no check: SQLite replays a hot journal on
    open, as it does for every read.
    """
    found = []
    for suffix in _SQLITE_JOURNALS:
        journal = package.with_name(package.name + suffix)
        if journal.exists():
            found.append(journal)
    return found


def resolve_package(root: Path) -> Path:
    """Which file is this site's GeoPackage, adopting a legacy one when safe.

    Packages already written carry whatever the folder was called when
    they were created, and once that folder has been renamed no rule
    can re-derive the name -- which is the I5 defect itself. So this
    globs for `*.nsgeo.gpkg` rather than guessing, and renames a single
    find into place. It never copies and never deletes: the worst it
    does is leave a package where it is and use it there.

    The outcomes, in the order they are decided:

    * No legacy package: `GPKG_FILE`, created on demand by
      `SiteLayers.ensure_tables()`.
    * `GPKG_FILE` already exists: use it. Adopting would have to
      overwrite the site's own package, so nothing is touched -- but
      the stray is named at Warning, because it may hold picks and
      nothing else in the UI would ever mention it.
    * More than one legacy package: do not guess, and say so at
      Critical. The adopted one is the file the site then writes into,
      so choosing wrong is worse than choosing none.
    * Either name has a SQLite journal beside it: **use the legacy
      package where it is**, under its old name, without renaming
      anything. See below.
    * Otherwise: adopt it, by renaming it to `GPKG_FILE`.

    The journal case is the subtle one, and the first version of it was
    wrong in a way worth recording. It *declined* -- resolved to
    `GPKG_FILE` and told the user to clear the journal by hand. But
    `site_opened` reaches `SiteLayers.ensure_tables()` in the same
    open, which creates an empty `GPKG_FILE`; from then on the
    "already exists" branch above fires forever and the legacy package
    could never be adopted, even by a user who did exactly what the
    message said. The branch written to protect the picks made losing
    them permanent, and printed advice that could not work.

    Using the package where it is fixes that at the root, because no
    competing file is ever created. It is also simply more correct:
    *opening* a database with a hot journal is what SQLite recovery is
    for, and only *renaming* it was ever unsafe. The user's picks are
    on screen on the first open, the ordinary clean close checkpoints
    the journal away, and the next open adopts with nothing asked of
    anyone. Rejected alongside it: suppressing the on-demand creation
    for that open (the site comes up with no layers at all, which is a
    worse answer to "your package is fine, we just cannot rename it");
    and treating an empty `GPKG_FILE` as adoptable (it needs a second
    handle on the package to decide what "empty" means, and then a
    two-step rename that can half-complete).

    Both names are checked, not just the legacy one: renaming *onto* a
    name that already has a journal beside it hands the rescued
    package a foreign one, which SQLite then replays over it --
    observed as an adopted package that logged success and then would
    not open, showing only the unrelated journal's tables. Nothing in
    the plugin can create that state on its own, but the bug fixed
    just above is exactly what pushed users into renaming by hand, and
    `mv` touches no sidecars.

    The alternative to a fixed basename, considered and rejected, was
    recording the package filename in the survey JSON. That is
    `nsgeo.project`'s format -- portable, human-readable, and shared
    with anything else that ever reads a site -- so it would push a
    QGIS-plugin-private detail into the core's contract, and leave a
    recorded name that can itself go stale when the file is renamed by
    hand. A fixed basename cannot.

    Runs for `new_site()` too. One behaviour rather than two:
    `new_site()` refuses a folder that already holds a survey file, so
    a legacy package there belongs to a project whose JSON is gone, and
    adopting it hands those picks back instead of stranding them beside
    a fresh empty package.
    """
    target = root / GPKG_FILE
    try:
        legacy = sorted(
            p for p in root.glob(f"*{_GPKG_SUFFIX}") if p.name != GPKG_FILE and p.is_file()
        )
    except OSError as exc:
        # Opening a site must not fail because its directory could not
        # be listed; the package itself is created on demand later.
        _log(f"could not check {root} for an older site package: {exc}")
        return target
    if not legacy:
        return target
    names = ", ".join(p.name for p in legacy)
    if target.exists():
        _log(
            f"{root} also holds {names}, which this site does not use; "
            f"its data is only reachable by renaming it to {GPKG_FILE} by hand"
        )
        return target
    if len(legacy) > 1:
        _log(
            f"{root} holds more than one older site package ({names}) and none "
            f"named {GPKG_FILE}; not guessing which one belongs to this site -- "
            f"rename the right one to {GPKG_FILE} by hand",
            Qgis.MessageLevel.Critical,
        )
        return target
    found = legacy[0]
    journals = sqlite_journals(found) + sqlite_journals(target)
    if journals:
        _log(
            f"{', '.join(j.name for j in journals)} is present, so a SQLite database "
            f"here was not closed cleanly; renaming one away from its journal discards "
            f"everything committed since the last checkpoint. Using {found.name} where "
            f"it is for now -- your picks are all there. It will be renamed to "
            f"{GPKG_FILE} automatically the next time this site is opened after a "
            f"clean close."
        )
        return found
    try:
        found.rename(target)
    except OSError as exc:
        # Still readable where it is, so use it there rather than
        # resolving to a name that does not exist and coming up empty.
        _log(
            f"could not rename {found.name} to {GPKG_FILE}: {exc}; using it where it is instead",
            Qgis.MessageLevel.Critical,
        )
        return found
    _log(
        f"adopted {found.name} as {GPKG_FILE}: a site package is no longer "
        "named after its folder, so a renamed folder no longer orphans its picks",
        Qgis.MessageLevel.Info,
    )
    return target
