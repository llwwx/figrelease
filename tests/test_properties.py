"""Property-based tests (Hypothesis) for decoders, geometry, normalisation, and invariants."""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

ROOT = Path(__file__).resolve().parents[1]
REF_DIR = ROOT / "benchmarks" / "reference"
if str(REF_DIR) not in sys.path:
    sys.path.insert(0, str(REF_DIR))

import figrelease_ref.raster as ref_raster  # noqa: E402

from figrelease.audit import audit  # noqa: E402
from figrelease.bundle import figure_id, unit_key  # noqa: E402
from figrelease.geometry import IDENTITY, apply, mat_mul, text_tokens  # noqa: E402
from figrelease.raster import parse_png_bytes, parse_tiff  # noqa: E402
from figrelease.units import parse_length  # noqa: E402


def _chunk(ctype: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _encode_png(
    rows: list[bytes], width: int, height: int, color_type: int, filters: list[int], palette: bytes = b""
) -> bytes:
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color_type]
    stride = width * bpp
    raw = bytearray()
    prev = bytes(stride)
    for y, row in enumerate(rows):
        ft = filters[y % len(filters)]
        raw.append(ft)
        if ft == 0:
            raw.extend(row)
        elif ft == 1:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                raw.append((row[i] - left) & 0xFF)
        elif ft == 2:
            for i in range(stride):
                raw.append((row[i] - prev[i]) & 0xFF)
        elif ft == 3:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                raw.append((row[i] - ((left + prev[i]) >> 1)) & 0xFF)
        elif ft == 4:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                up = prev[i]
                ul = prev[i - bpp] if i >= bpp else 0
                raw.append((row[i] - _paeth(left, up, ul)) & 0xFF)
        prev = row
    ihdr = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    parts = [b"\x89PNG\r\n\x1a\n", _chunk(b"IHDR", ihdr)]
    if palette:
        parts.append(_chunk(b"PLTE", palette))
    parts.append(_chunk(b"IDAT", zlib.compress(bytes(raw))))
    parts.append(_chunk(b"IEND", b""))
    return b"".join(parts)


@settings(max_examples=40, deadline=None)
@given(
    w=st.integers(min_value=4, max_value=40),
    h=st.integers(min_value=4, max_value=24),
    ctype=st.sampled_from([0, 2, 3, 4, 6]),
    filters=st.lists(st.integers(min_value=0, max_value=4), min_size=1, max_size=6),
    seed=st.integers(min_value=0, max_value=10_000),
    sparse=st.booleans(),
)
def test_png_streaming_bit_exact_against_reference(w, h, ctype, filters, seed, sparse):
    """Sparse streaming PNG decoder must match the naive reference bit-for-bit."""
    import random

    rng = random.Random(seed)
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    bg_px = bytes([255] * bpp) if ctype != 3 else b"\x00"
    rows = []
    for y in range(h):
        if sparse and y > 0 and rng.random() < 0.45:
            rows.append(rows[-1])
            continue
        row = bytearray(bg_px * w)
        if sparse:
            for _ in range(rng.randint(0, 4)):
                x = rng.randrange(w)
                px = bytes(rng.randrange(256) for _ in range(bpp))
                span = rng.randint(1, min(6, w - x))
                row[x * bpp : (x + span) * bpp] = px * span
        else:
            row = bytearray(rng.randrange(256) for _ in range(w * bpp))
        rows.append(bytes(row))
    palette = bytes(rng.randrange(256) for _ in range(256 * 3)) if ctype == 3 else b""
    blob = _encode_png(rows, w, h, ctype, filters, palette=palette)
    got = parse_png_bytes(blob)
    exp = ref_raster.parse_png_bytes(blob)
    assert got.error is None and exp.error is None
    assert got.features == exp.features


def _write_tiff(path: Path, pixels: bytes, w: int, h: int, endian: str, compression: int, predictor: int = 1):
    e = "<" if endian == "II" else ">"
    spp = 3
    stride = w * spp
    body = bytearray()
    for y in range(h):
        row = bytearray(pixels[y * stride : (y + 1) * stride])
        if predictor == 2:
            for i in range(stride - 1, spp - 1, -1):
                row[i] = (row[i] - row[i - spp]) & 0xFF
        body.extend(row)
    raw = bytes(body)
    if compression == 8:
        comp = zlib.compress(raw)
    elif compression == 32773:
        # PackBits literal chunks of <=128 bytes
        pb = bytearray()
        i = 0
        while i < len(raw):
            blk = raw[i : i + 128]
            pb.append(len(blk) - 1)
            pb.extend(blk)
            i += len(blk)
        comp = bytes(pb)
    else:
        comp = raw
    data_off = 8
    ifd_off = data_off + len(comp)
    bps_off = ifd_off + 2 + 10 * 12 + 4
    entries = [
        (256, 4, 1, w),
        (257, 4, 1, h),
        (258, 3, 3, bps_off),
        (259, 3, 1, compression),
        (262, 3, 1, 2),
        (273, 4, 1, data_off),
        (277, 3, 1, spp),
        (279, 4, 1, len(comp)),
        (284, 3, 1, 1),
        (317, 3, 1, predictor),
    ]
    out = bytearray(endian.encode("ascii") + struct.pack(e + "HI", 42, ifd_off) + comp)
    out += struct.pack(e + "H", len(entries))
    for tag, typ, cnt, val in entries:
        if typ == 3 and cnt == 1:
            packed = struct.pack(e + "H", val) + b"\x00\x00"
        else:
            packed = struct.pack(e + "I", val)
        out += struct.pack(e + "HHI", tag, typ, cnt) + packed
    out += struct.pack(e + "I", 0)
    out += struct.pack(e + "HHH", 8, 8, 8)
    path.write_bytes(bytes(out))


@settings(max_examples=20, deadline=None)
@given(
    w=st.integers(min_value=4, max_value=24),
    h=st.integers(min_value=4, max_value=16),
    seed=st.integers(min_value=0, max_value=10_000),
)
def test_tiff_endianness_and_compression_invariance(tmp_path_factory, w, h, seed):
    import random

    rng = random.Random(seed)
    pixels = bytes(rng.randrange(256) for _ in range(w * h * 3))
    d = tmp_path_factory.mktemp("tiff")
    p_ii = d / "ii_raw.tif"
    p_mm = d / "mm_deflate_pred2.tif"
    p_pb = d / "ii_packbits.tif"
    _write_tiff(p_ii, pixels, w, h, "II", 1, 1)
    _write_tiff(p_mm, pixels, w, h, "MM", 8, 2)
    _write_tiff(p_pb, pixels, w, h, "II", 32773, 1)

    r_ii = parse_tiff(str(p_ii))
    r_mm = parse_tiff(str(p_mm))
    r_pb = parse_tiff(str(p_pb))
    r_ref = ref_raster.parse_tiff(str(p_mm))
    assert r_ii.features == r_mm.features == r_pb.features == r_ref.features


@given(
    num=st.integers(min_value=1, max_value=99),
    zeros=st.integers(min_value=0, max_value=3),
    prefix=st.sampled_from(["Fig", "fig", "FIG", "Figure", "figure", "plot_fig", "make_figure"]),
    sep=st.sampled_from(["", "_", "-", "."]),
    sub=st.sampled_from([None, "a", "b", "c"]),
    ext=st.sampled_from(["png", "eps", "pdf", "svg", "py", "drawio"]),
)
def test_figure_id_normalization_invariance(num, zeros, prefix, sep, sub, ext):
    num_s = "0" * zeros + str(num)
    sub_s = (sep + sub) if sub else ""
    fn = f"{prefix}{sep}{num_s}{sub_s}.{ext}"
    fid = figure_id(fn)
    assert fid == (f"fig{num}", sub)
    assert unit_key(fid) == f"fig{num}{sub or ''}"


@given(
    val=st.floats(min_value=0.1, max_value=50.0, allow_nan=False, allow_infinity=False),
)
def test_unit_conversion_identities(val):
    inches = parse_length(f"{val:.6f}in")
    cm = parse_length(f"{val * 2.54:.6f}cm")
    mm = parse_length(f"{val * 25.4:.6f}mm")
    bp = parse_length(f"{val * 72.0:.6f}bp")
    pt = parse_length(f"{val * 72.27:.6f}pt")
    assert cm == pytest.approx(inches, rel=1e-4)
    assert mm == pytest.approx(inches, rel=1e-4)
    assert bp == pytest.approx(inches, rel=1e-4)
    assert pt == pytest.approx(inches, rel=1e-4)


@given(
    a=st.lists(st.floats(min_value=-10, max_value=10, allow_nan=False, allow_infinity=False), min_size=6, max_size=6),
    b=st.lists(st.floats(min_value=-10, max_value=10, allow_nan=False, allow_infinity=False), min_size=6, max_size=6),
    x=st.floats(min_value=-100, max_value=100, allow_nan=False, allow_infinity=False),
    y=st.floats(min_value=-100, max_value=100, allow_nan=False, allow_infinity=False),
)
def test_affine_composition_associativity(a, b, x, y):
    assert mat_mul(IDENTITY, a) == pytest.approx(a)
    assert mat_mul(a, IDENTITY) == pytest.approx(a)
    p1 = apply(mat_mul(a, b), x, y)
    p2 = apply(b, *apply(a, x, y))
    assert p1 == pytest.approx(p2, abs=1e-6, rel=1e-6)


def test_ligature_nfkc_token_equivalence():
    assert text_tokens(["Re\ufb01ner", "Re\ufb02ectance", "e\ufb00ect", "o\ufb03ce", "ba\ufb04e"]) == text_tokens(
        ["Refiner", "Reflectance", "effect", "office", "baffle"]
    )


def test_audit_order_invariance():
    figs = sorted((ROOT / "examples/broken/figures").iterdir())
    tex = str(ROOT / "examples/broken/manuscript.tex")
    rep_fwd = audit([str(p) for p in figs], tex=tex)
    rep_rev = audit([str(p) for p in reversed(figs)], tex=tex)
    assert rep_fwd == rep_rev
