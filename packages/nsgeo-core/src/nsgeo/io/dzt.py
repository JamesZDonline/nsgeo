"""GSSI DZT reader.

Written from the format description and verified against real SIR-4000 files
(32-bit) and pulseEKKO lines exported to DZT by EKKO_Project (16-bit). See
spec section 6a: several widely cited facts about this format do not hold in
real data, and each is called out at the point it matters.
"""

from __future__ import annotations

import math
import re
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np

MINHEADSIZE = 1024

#: On-disk sample dtype by rh_bits. 8- and 16-bit samples are unsigned offset
#: binary, centred on `_CENTRES`; 32-bit samples are signed and centred near
#: zero. Verified for 16-bit (pulseEKKO export: values 17351..42461, midpoint
#: 32768) and 32-bit (SIR-4000). Reading 16-bit as signed wraps every sample
#: just below the centre to about +32767 and just above to about -32767, which
#: loads without error but draws a banded, scrambled profile. 8-bit follows
#: the same convention by the format description and has no real file yet.
_DTYPES = {8: "<u1", 16: "<u2", 32: "<i4"}

#: The value an unsigned sample takes at zero amplitude, by rh_bits.
_CENTRES = {8: 1 << 7, 16: 1 << 15, 32: 0}

#: The leading samples of every trace that are a per-trace header, not radar
#: data. Verified in both real variants, with different contents: SIR-4000
#: writes a trace counter (0, 1, 2, ...) then a mark word (0, or 0x9201 on a
#: marked trace); the pulseEKKO export writes 0xFFFF then 0xE800 on every
#: trace. They are set to zero amplitude on read rather than trimmed, so the
#: sample count and the time of every sample stay exactly as the header says.
TRACE_HEADER_SAMPLES = 2

#: The furthest into the file `read_header` reads for a header text block that
#: runs past the first 1024 bytes. Never past the start of the samples either.
_MAX_TEXT_END = 65536

#: Antenna names that say nothing about the antenna, so the header text is read
#: for what it records. A pulseEKKO export writes "not specified".
_UNNAMED_ANTENNAS = ("", "not specified")

#: The largest antenna separation read from header text, in metres; one above
#: it is dropped. Equal to `nsgeo.velocity_fit.MAX_ANTSEP_M` (a test holds them
#: equal); not imported, because this reader imports nothing of the rest.
_MAX_ANTSEP_M = 5.0

_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_UNIT_METRES = {"m": 1.0, "meter": 1.0, "meters": 1.0, "metre": 1.0, "metres": 1.0}
_UNIT_FEET = {"ft": 0.3048, "foot": 0.3048, "feet": 0.3048}


class DztError(Exception):
    """Raised when a DZT file is malformed or uses an unsupported variant."""


@dataclass(frozen=True)
class DztHeader:
    tag: int
    n_samples: int
    bits: int
    n_channels: int
    data_offset: int
    samples_per_second: float
    traces_per_metre: float
    range_ns: float
    position_ns: float
    epsr: float
    antenna: str
    zero: int
    #: Read from the header's free text when the antenna is unnamed (a
    #: pulseEKKO export: `parse_header_text`), else None. Distances in metres.
    frequency_mhz: float | None = None
    antsep_m: float | None = None
    start_pos_m: float | None = None
    final_pos_m: float | None = None

    @property
    def antenna_named(self) -> bool:
        """Whether `antenna` names the antenna: neither blank nor "not
        specified" (case and surrounding space ignored)."""
        return _names_antenna(self.antenna)

    @property
    def dt_ns(self) -> float:
        """Sample interval in nanoseconds."""
        return self.range_ns / self.n_samples

    @property
    def bytes_per_sample(self) -> int:
        return self.bits // 8

    @property
    def dtype(self) -> str:
        """The on-disk sample dtype (not the dtype `read_samples` returns)."""
        return _DTYPES[self.bits]


def _names_antenna(antenna: str) -> bool:
    return antenna.strip().lower() not in _UNNAMED_ANTENNAS


def _key_number(text: str, key: str) -> float | None:
    """The number after the first `KEY=` in `text`, or None. The key may not
    follow a letter or underscore (so MY_ANTSEP is not ANTSEP), case is
    ignored, and spaces may sit either side of the `=`."""
    match = re.search(rf"(?<![A-Za-z_]){key}\s*=\s*({_NUMBER})", text, re.IGNORECASE)
    return float(match.group(1)) if match else None


def parse_header_text(block: bytes, antenna: str) -> dict[str, float]:
    """What a header text block records, by `DztHeader` field name.

    A DZT converted from pulseEKKO keeps the original header as free text:
    `FREQ=500`, `ANTSEP=0.230`, `STARTPOS=...`, `FINALPOS=...` and `UNITS=...`
    among other lines, some running on into the next without a line break.
    Read only when `antenna` is blank or "not specified": a named antenna's
    file is left as it always was. The text ends at the first NUL. `UNITS` of
    metres or feet gives metres; none counts as metres, and any other unit
    drops the distances. A frequency that is not finite and positive, a
    separation outside 0 to 5 m, or a position that is not finite is dropped
    on its own. Never raises: anything unreadable gives no field.
    """
    try:
        if _names_antenna(antenna):
            return {}
        text = block.split(b"\x00", 1)[0].decode("latin-1")
        fields: dict[str, float] = {}
        freq = _key_number(text, "FREQ")
        if freq is not None and math.isfinite(freq) and freq > 0:
            fields["frequency_mhz"] = freq
        unit = re.search(r"(?<![A-Za-z_])UNITS\s*=\s*([A-Za-z]+)", text, re.IGNORECASE)
        name = unit.group(1).lower() if unit else "m"
        scale = _UNIT_METRES.get(name, _UNIT_FEET.get(name))
        if scale is None:
            return fields
        antsep = _key_number(text, "ANTSEP")
        if antsep is not None and 0.0 <= antsep * scale <= _MAX_ANTSEP_M:
            fields["antsep_m"] = antsep * scale  # a NaN fails the comparison
        for field, key in (("start_pos_m", "STARTPOS"), ("final_pos_m", "FINALPOS")):
            value = _key_number(text, key)
            if value is not None and math.isfinite(value * scale):
                fields[field] = value * scale
        return fields
    except Exception:  # noqa: BLE001 -- free text from any writer: unreadable means none
        return {}


def _text_block(raw: bytes) -> bytes:
    """The bytes `rh_text` (offset 44) and `rh_ntext` (46) point at, as far as
    `raw` holds them; empty when the header holds none."""
    if len(raw) < 48:
        return b""
    offset, length = struct.unpack_from("<HH", raw, 44)
    return raw[offset : offset + length] if length else b""


def _text_end(raw: bytes) -> int:
    """Where the header text block ends, by its own pointer; 0 for none."""
    if len(raw) < 48:
        return 0
    offset, length = struct.unpack_from("<HH", raw, 44)
    return offset + length if length else 0


def parse_header(raw: bytes) -> DztHeader:
    """Parse a DZT header from at least the first 1024 bytes.

    All header *fields* live within the first 1024 bytes, which is why opening
    a survey is cheap. This is distinct from the header *size*, which is
    1024 * rh_data and is commonly far larger.
    """
    if len(raw) < MINHEADSIZE:
        raise DztError(f"file too short for a DZT header: {len(raw)} bytes")

    tag = struct.unpack_from("<H", raw, 0)[0]
    rh_data = struct.unpack_from("<H", raw, 2)[0]
    n_samples = struct.unpack_from("<H", raw, 4)[0]
    bits = struct.unpack_from("<H", raw, 6)[0]
    zero = struct.unpack_from("<h", raw, 8)[0]
    sps = struct.unpack_from("<f", raw, 10)[0]
    spm = struct.unpack_from("<f", raw, 14)[0]
    position = struct.unpack_from("<f", raw, 22)[0]
    range_ns = struct.unpack_from("<f", raw, 26)[0]
    n_channels = struct.unpack_from("<H", raw, 52)[0] or 1
    epsr = struct.unpack_from("<f", raw, 54)[0]
    antenna = raw[98:112].split(b"\x00")[0].decode("latin-1").strip()

    if n_samples == 0:
        raise DztError("header declares zero samples per trace")
    if not math.isfinite(range_ns) or range_ns <= 0:
        raise DztError(f"header declares a non-finite or non-positive range: {range_ns} ns")
    if not math.isfinite(position):
        raise DztError(f"header declares a non-finite position (t0): {position} ns")
    if bits not in _DTYPES:
        raise DztError(f"unsupported bit depth {bits}; expected one of {sorted(_DTYPES)}")

    # Verified against real files: rh_data is 128, giving a 131072-byte
    # header. Assuming MINHEADSIZE here produces a non-integer trace count.
    data_offset = MINHEADSIZE * rh_data if rh_data < MINHEADSIZE else MINHEADSIZE * n_channels
    if data_offset < MINHEADSIZE:
        # Only reachable with rh_data == 0, and then the samples would be
        # read starting inside the header itself. `trace_count`'s
        # divisibility guard does not catch it -- a header length is itself
        # a whole multiple of the trace size often enough that the count
        # divides evenly (measured on a real file with rh_data zeroed: 672
        # traces against a true 608), so 64 traces of raw header bytes are
        # prepended and every position along the line shifts by about a
        # metre, silently. Cannot reject a real file: the observed value
        # across all ten is 131072, and the `else` branch floors at
        # 1024 * n_channels.
        raise DztError(
            f"header declares rh_data={rh_data}, putting the start of the "
            f"samples at byte {data_offset}, inside the {MINHEADSIZE}-byte "
            f"header; refusing to read header bytes as traces because that "
            f"would shift every position along the line"
        )

    text_fields = parse_header_text(_text_block(raw), antenna)

    return DztHeader(
        tag=tag,
        n_samples=n_samples,
        bits=bits,
        n_channels=n_channels,
        data_offset=data_offset,
        samples_per_second=sps,
        traces_per_metre=spm,
        range_ns=range_ns,
        position_ns=position,
        epsr=epsr,
        antenna=antenna,
        zero=zero,
        **text_fields,
    )


def read_header(path: str | Path) -> DztHeader:
    """Read only the header. Cheap: reads 1024 bytes regardless of file size,
    and more only for an unnamed antenna's header text block that runs past
    them (up to its end, the start of the samples, or 64 KiB, whichever is
    first): a named antenna's text is never read (`parse_header_text`)."""
    with open(path, "rb") as fh:
        raw = fh.read(MINHEADSIZE)
        end = _text_end(raw)
        if end > len(raw) and not (first := parse_header(raw)).antenna_named:
            limit = min(end, first.data_offset, _MAX_TEXT_END)
            if limit > len(raw):
                raw += fh.read(limit - len(raw))
        return parse_header(raw)


def _bytes_per_trace(header: DztHeader) -> int:
    return header.n_samples * header.bytes_per_sample * header.n_channels


def trace_count(path: str | Path, header: DztHeader) -> int:
    """Number of traces, derived from file size. Raises if not a whole number."""
    payload = Path(path).stat().st_size - header.data_offset
    if payload <= 0:
        raise DztError(f"file has no traces after a {header.data_offset}-byte header")
    per = _bytes_per_trace(header)
    if payload % per:
        raise DztError(
            f"non-integer trace count: {payload} payload bytes is not divisible by "
            f"{per} bytes/trace. The header size ({header.data_offset}) is probably "
            f"wrong; refusing to truncate because that would silently misalign data."
        )
    return payload // per


def read_samples(path: str | Path, header: DztHeader | None = None) -> np.ndarray:
    """Read all samples as signed int32, shape (n_channels, n_samples, n_traces).

    Channels are interleaved per trace on disk. Amplitudes are otherwise raw,
    with two exceptions, both decoding rather than processing:

    - 8- and 16-bit samples have their offset-binary centre subtracted, so
      every bit depth comes back signed and centred on zero. The centre comes
      from the bit depth, never from rh_zero: rh_zero is 105 in real SIR-4000
      files (neither documented sentinel), though the 16-bit pulseEKKO export
      does write 0x8000 there.
    - The first `TRACE_HEADER_SAMPLES` samples of each trace (in each channel)
      are set to 0, because they are a per-trace header, not radar data.
      Multi-channel files are unverified against real data on this point.
    """
    path = Path(path)
    if header is None:
        header = read_header(path)
    n_traces = trace_count(path, header)
    flat = np.fromfile(path, dtype=np.dtype(header.dtype), offset=header.data_offset)
    expected = n_traces * header.n_channels * header.n_samples
    if flat.size != expected:
        raise DztError(f"expected {expected} samples, read {flat.size}")
    samples = flat.astype(np.int32, copy=False)
    centre = _CENTRES[header.bits]
    if centre:
        samples -= centre
    traces = samples.reshape(n_traces, header.n_channels, header.n_samples)
    traces[:, :, :TRACE_HEADER_SAMPLES] = 0
    return traces.transpose(1, 2, 0)
