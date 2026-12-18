"""The parts `NsgeoPlugin` builds in `initGui`, one job each.

plugin.py keeps the QGIS entry points (`initGui`, `unload`), the toolbar
and its modes; everything else the plugin does is a part here, named for
its job: `site_files.py` is New site…, Open site… and Save site, and so on.
`initGui` builds each part, connects the docks' and toolbar's signals to
it, and `unload` tears it down in the plugin's own order. Start in
plugin.py's `initGui` to see which part a button or panel request reaches.

Two conventions every part follows:

- A part reports to the user through the plugin, held as `reporter`
  (`Reporter` below), and looks up `reporter.message` at each call. Tests
  replace `plugin.message` after `initGui` to read what was said, and a
  part that had kept the bound method would not be heard.
- A part's slots guard their bodies, and its dialogs are modeless, as
  plugin.py's module docstring explains. A comment in a part that says
  "see the module docstring" means that one.
"""

from __future__ import annotations

from typing import Any, Protocol


class Reporter(Protocol):
    """What a part needs of the plugin: `NsgeoPlugin.message`."""

    def message(
        self, text: str, level: Any = None, title: str = "nsgeo", duration: int = 6
    ) -> None: ...
