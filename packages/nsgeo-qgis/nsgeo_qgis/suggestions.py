"""Spin-filler suggestions for the trim strip, found off the GUI thread (#241).

`SuggestionService.request(keys)` measures each line's raw record on the
`Refiner` worker (the runner the slices dock and the cut sections use: one
ordered list at a time, results landed on the GUI thread). A job captures only
what it needs when it is made on the GUI thread (the line, which is frozen) and
touches no Qt object. The service never writes to the site: it keeps a cache and
`suggestions(key)` filters it by the line's own trims and kept rows.

The cache key is the file's `(path, size, mtime_ns)`, so a replaced file is
measured again and an unchanged one never is, however often it is asked for. A
GPS line's key also carries its placement, because its squeezed stretches
depend on it; a tape line's does not. The finder's other inputs come from the
file itself (the samples, the DZX marks, and the header's traces per metre,
which sets the shortest suggestion), so the file's signature covers them.

One line is measured at a time, in the order asked for with the newest request
first, so the open line never waits behind its grid. Asking again never cancels
the job that is running (`find_repeats` cannot be stopped). A line that cannot
be read is logged and cached as having no suggestions; the others still run.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from nsgeo.geometry import TrackPlacement, squeezed
from nsgeo.io import DzxError, read_dzx
from nsgeo.model import Line, mostly_covered, raw_record
from nsgeo.suggest import Suggestion, find_repeats, skip_rows_for
from qgis.PyQt.QtCore import QObject, pyqtSignal

from nsgeo_qgis.log import log
from nsgeo_qgis.refine import Refiner

FileSignature = tuple[str, int, int, str]


def file_signature(line: Line) -> FileSignature | None:
    """`(path, size, mtime_ns, placement)` of the line's file, or None if it cannot
    be read. The placement is only part of a GPS line's key."""
    try:
        st = line.path.stat()
    except OSError:
        return None
    placement = repr(line.placement) if isinstance(line.placement, TrackPlacement) else ""
    return (str(line.path), st.st_size, st.st_mtime_ns, placement)


class SuggestionJob:
    """Measure one line. `run` is on the worker; `result` is read on landing."""

    def __init__(self, key: str, line: Line, signature: FileSignature) -> None:
        self.key = key
        self.signature = signature
        self._line = line
        self.result: list[Suggestion] = []
        self.error: str | None = None

    def run(self, should_stop: Callable[[], bool]) -> None:
        try:
            self._measure(should_stop)
        except Exception as exc:  # noqa: BLE001 -- one bad file must not end the others
            self.result = []
            self.error = f"{type(exc).__name__}: {exc}"

    def _measure(self, should_stop: Callable[[], bool]) -> None:
        line = self._line
        data = raw_record(line)
        try:
            info = read_dzx(line.path)
        except DzxError:
            info = None  # a sidecar that will not parse is no marks, not no suggestions
        marks = [m.scan for m in info.marks] if info is not None else []
        squeezes = []
        if isinstance(line.placement, TrackPlacement):
            squeezes = squeezed(line.distance_along())
        if should_stop():
            return
        self.result = find_repeats(
            data,
            skip_rows=skip_rows_for(data),
            marks=marks,
            squeezed=squeezes,
            traces_per_metre=line.header.traces_per_metre,
        )


class SuggestionService(QObject):
    ready = pyqtSignal(str)  # a line's suggestions are computed; carries its key

    def __init__(self, session, parent: QObject | None = None) -> None:
        super().__init__(parent or session)
        self._session = session
        self._cache: dict[FileSignature, list[Suggestion]] = {}
        #: Keys still to measure, next first.
        self._order: list[str] = []
        self._running: SuggestionJob | None = None
        self._refiner = Refiner(self, thread_name_prefix="nsgeo-suggest")

    def request(self, keys: Sequence[str]) -> None:
        """Measure the lines under `keys` in the background, `keys` first in the
        order given, ahead of anything still waiting from earlier. A line already
        measured is answered at once with `ready`. The running job is never
        cancelled."""
        fresh = []
        for key in dict.fromkeys(keys):
            try:
                line = self._session.line_for_key(key)
            except KeyError:
                continue
            sig = file_signature(line)
            if sig is None:
                continue
            if sig in self._cache:
                self.ready.emit(key)
            elif self._running is None or self._running.key != key:
                fresh.append(key)
        self._order = [*fresh, *(k for k in self._order if k not in fresh)]
        self._pump()

    def _pump(self) -> None:
        """Start the next waiting line, if nothing is running."""
        while self._running is None and self._order:
            key = self._order.pop(0)
            try:
                line = self._session.line_for_key(key)
            except KeyError:
                continue
            sig = file_signature(line)
            if sig is None:
                continue
            if sig in self._cache:
                self.ready.emit(key)
                continue
            self._running = SuggestionJob(key, line, sig)
            self._refiner.start([self._running], self._landed, self._failed)

    def settle(self, timeout_s: float) -> bool:
        """Wait up to `timeout_s` for the running measure to land (see `Refiner.settle`)."""
        return self._refiner.settle(timeout_s)

    def _landed(self, job: SuggestionJob) -> None:
        self._running = None
        if job.error is not None:
            log(f"trim suggestions: {job.key} could not be measured ({job.error})")
        self._cache[job.signature] = job.result
        # Every waiting line on the same file shares the answer.
        for key in [k for k in self._order if self._signature_of(k) == job.signature]:
            self._order.remove(key)
            self.ready.emit(key)
        self.ready.emit(job.key)
        self._pump()

    def _failed(self, message: str) -> None:
        log(f"trim suggestions failed: {message}")
        self._running = None
        self._pump()

    def _signature_of(self, key: str) -> FileSignature | None:
        try:
            return file_signature(self._session.line_for_key(key))
        except KeyError:
            return None

    def suggestions(self, key: str) -> list[Suggestion] | None:
        """The line's suggestions, or None when not computed yet. Ranges mostly
        covered by a trim or by a kept row are left out, and so is any range that
        overlaps a spin trim at all: only spin trims come from suggestions, so one
        there means it was decided, perhaps after its edges were narrowed. Offered
        again, its Trim would cut the traces the user left out."""
        try:
            line = self._session.line_for_key(key)
        except KeyError:
            return None
        sig = file_signature(line)
        found = self._cache.get(sig) if sig is not None else None
        if found is None:
            return None
        return [
            s
            for s in found
            if not mostly_covered(s.first, s.last, line.trims)
            and not mostly_covered(s.first, s.last, line.kept)
            and not any(
                t.kind == "spin" and t.first <= s.last and s.first <= t.last for t in line.trims
            )
        ]

    def close(self) -> None:
        self._refiner.shutdown()
