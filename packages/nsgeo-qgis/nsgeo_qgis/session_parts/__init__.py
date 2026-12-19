"""The pieces `SiteSession` is built from, one job each.

session.py keeps what every panel reads: the signals, the open site, its
lines, grids and cuts, the processing stacks and the working line. A job
that needs only the session's public names lives here instead, in a file
named for that job. Start in session.py: `SiteSession.__init__` builds
each part after the session's own fields and keeps it as a public
attribute named for its job, and a caller reaches the part's methods
through that attribute; session.py's module docstring lists the parts
and the job each holds. A module here that keeps no state of its own is
plain functions the session calls: `geopackage_file.py` is which file is
the site's GeoPackage, which `SiteSession._install` asks once per open.

Three conventions every part follows:

- A part is a plain Python object, not a QObject: no parent, no thread
  and no signals of its own. Like the session, it is main-thread only.
- The signals stay on `SiteSession`. A part emits the session's own
  (`self._session.<signal>.emit(...)`), in the order the code always did,
  so every panel still connects to `session.<signal>`.
- A part is given the session, for its public names and its signals, and
  keeps it as `self._session`; it never reads the session's private
  attributes. Where the session lends it a private method, the session
  passes it in by keyword, named without the underscore (`require_site`,
  `mark_dirty`), and the part calls it where the code once called the
  session's own method. `mark_dirty` is `SiteSession._mark_dirty`, which
  looks `_set_dirty` up on each call, so a test that patches `_set_dirty`
  on a session after it is built is still heard.
"""
