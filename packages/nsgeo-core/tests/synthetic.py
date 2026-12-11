"""Test-only DZT writer. Produces files with known headers and known samples
so the reader can be round-trip tested without committing real survey data."""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np

MINHEADSIZE = 1024


def write_dzt(
    path: Path,
    data: np.ndarray,
    *,
    traces_per_metre: float = 60.0,
    range_ns: float = 110.864,
    bits: int = 32,
    n_channels: int = 1,
    rh_data: int = 128,
    tag: int = 2047,
    epsr: float = 14.0,
    antenna: str = "HS350US",
    text: bytes | None = None,
    text_offset: int = 130,
    ntext: int | None = None,
) -> None:
    """Write `data` (n_samples, n_traces) as a DZT file.

    `data` is signed amplitude at every bit depth. Its first two samples per
    trace land where real files keep a per-trace header, so the reader
    returns them as 0 whatever is written there.

    For n_channels > 1, `data` is (n_channels, n_samples, n_traces) and
    channels are interleaved per trace, which is how GSSI writes them.

    `text` is a header text block written at `text_offset`, with `rh_text` and
    `rh_ntext` pointing at it (`ntext` overrides the length written, to make a
    block that claims more than is there). Bytes past the header are dropped,
    as a block cut short.
    """
    if data.ndim == 2:
        if n_channels != 1:
            raise ValueError(f"2D data requires n_channels=1, got n_channels={n_channels}")
        n_samples, n_traces = data.shape
        stack = data[None, :, :]
    elif data.ndim == 3:
        n_ch, n_samples, n_traces = data.shape
        if n_ch != n_channels:
            raise ValueError(
                f"data has shape {data.shape} but n_channels={n_channels}; "
                f"mismatch on first dimension"
            )
        stack = data
    else:
        raise ValueError(f"data must be 2D or 3D, got shape {data.shape}")

    head = bytearray(MINHEADSIZE)
    struct.pack_into("<H", head, 0, tag)
    struct.pack_into("<H", head, 2, rh_data)
    struct.pack_into("<H", head, 4, n_samples)
    struct.pack_into("<H", head, 6, bits)
    struct.pack_into("<h", head, 8, 105)  # rh_zero: junk, as in real files
    struct.pack_into("<f", head, 10, 250.0)  # rhf_sps
    struct.pack_into("<f", head, 14, traces_per_metre)
    struct.pack_into("<f", head, 18, 5.0)  # rhf_mpm
    struct.pack_into("<f", head, 22, -11.086)  # rhf_position
    struct.pack_into("<f", head, 26, range_ns)
    struct.pack_into("<H", head, 52, n_channels)
    struct.pack_into("<f", head, 54, epsr)  # rhf_epsr
    name = antenna.encode("latin-1")[:14]
    head[98 : 98 + len(name)] = name

    headsize = MINHEADSIZE * rh_data if rh_data < MINHEADSIZE else MINHEADSIZE * n_channels
    blob = bytearray(headsize)
    blob[:MINHEADSIZE] = head
    if text is not None:
        struct.pack_into("<H", blob, 44, text_offset)
        struct.pack_into("<H", blob, 46, len(text) if ntext is None else ntext)
        fits = text[: max(headsize - text_offset, 0)]
        blob[text_offset : text_offset + len(fits)] = fits

    # 8- and 16-bit are unsigned offset binary on disk, as real GSSI files
    # are: `data` is signed amplitude, so the centre is added before writing.
    dtype, centre = {8: ("<u1", 1 << 7), 16: ("<u2", 1 << 15), 32: ("<i4", 0)}[bits]
    # interleave channels per trace: trace0ch0, trace0ch1, trace1ch0, ...
    interleaved = (
        (np.transpose(stack, (2, 0, 1)).astype(np.int64) + centre).astype(dtype).reshape(-1)
    )
    path.write_bytes(bytes(blob) + interleaved.tobytes())


def gpr_steps() -> list[str]:
    """Every registered step that runs on a Radargram. The mag steps run on
    MagReadings and have their own sweeps in test_mag_steps.py."""
    from nsgeo.processing.base import available_steps, step_instrument

    return [n for n in available_steps() if step_instrument(n) == "gpr"]
