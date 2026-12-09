"""Real, small, tiled OME files for geometry, unit, and tile-read regressions."""

import json
import struct

import numpy as np
import pytest
import tifffile
from click.testing import CliRunner

from svs_to_ometiff import verify as verify_cli
from svs_to_ometiff.verify import verify_ometiff


def slide(
    tmp_path,
    *,
    sizes=(64, 32, 16),
    physical='PhysicalSizeX="0.5" PhysicalSizeY="0.5"',
    mag="40",
    fill=None,
    strip_level=None,
    orientation_level=None,
    toplevel=False,
):
    path = tmp_path / "tiny.ome.tiff"
    n = sizes[0]
    xml = (
        '<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">'
        f'<Instrument ID="Instrument:0"><Objective ID="Objective:0:0" NominalMagnification="{mag}"/>'
        '</Instrument><Image ID="Image:0"><Pixels ID="Pixels:0" DimensionOrder="XYCZT" '
        f'Type="uint8" SizeX="{n}" SizeY="{n}" SizeZ="1" SizeC="3" SizeT="1" {physical}>'
        '<Channel ID="Channel:0:0" SamplesPerPixel="3"/><TiffData IFD="0" PlaneCount="1"/>'
        "</Pixels></Image></OME>"
    )
    with tifffile.TiffWriter(path, bigtiff=True) as f:
        for i, n in enumerate(sizes):
            pixels = (
                np.arange(n * n * 3, dtype=np.int32).astype(np.uint8).reshape(n, n, 3)
            )
            if fill is not None:
                pixels.fill(fill)
            f.write(
                pixels,
                tile=None if i == strip_level else (16, 16),
                compression="deflate",
                photometric="rgb",
                metadata=None,
                extratags=[(274, "H", 1, 3, False)] if i == orientation_level else [],
                description=xml if i == 0 else None,
                subfiletype=1 if i else 0,
                subifds=len(sizes) - 1
                if i == 0 and len(sizes) > 1 and not toplevel
                else None,
            )
    return path


def compare(monkeypatch, path, **source):
    meta = dict(width=64, height=64, mpp=0.5, magnification=40)
    meta.update(source)
    monkeypatch.setattr(verify_cli, "read_svs_metadata", lambda _: meta)
    return verify_ometiff(str(path), expected_tile_size=16, source_path="source.svs")


def test_source_match_normalizes_units(tmp_path, monkeypatch):
    result = compare(
        monkeypatch,
        slide(
            tmp_path,
            physical=(
                'PhysicalSizeX="500" PhysicalSizeXUnit="nm" '
                'PhysicalSizeY="0.5" PhysicalSizeYUnit="&#181;m"'
            ),
        ),
    )
    assert result["pass"], result["errors"]
    assert result["physical_size_x"] == result["physical_size_y"] == 0.5


def test_source_match_with_default_units(tmp_path, monkeypatch):
    result = compare(monkeypatch, slide(tmp_path))
    assert result["pass"], result["errors"]


@pytest.mark.parametrize(
    ("source", "error"),
    [
        ({"width": 50}, "dimensions"),
        ({"mpp": 0.3}, "MPP"),
        ({"magnification": 20}, "magnification"),
    ],
)
def test_source_mismatch(tmp_path, monkeypatch, source, error):
    result = compare(monkeypatch, slide(tmp_path), **source)
    assert not result["pass"]
    assert any(error in e for e in result["errors"])


@pytest.mark.parametrize(
    "physical",
    [
        'PhysicalSizeX="nan" PhysicalSizeY="0.5"',
        'PhysicalSizeX="0.5" PhysicalSizeY="inf"',
        'PhysicalSizeX="-1" PhysicalSizeY="0.5"',
        'PhysicalSizeX="0.5"',
        'PhysicalSizeX="0.5" PhysicalSizeXUnit="um" PhysicalSizeY="0.5"',
        'PhysicalSizeX="0.5" PhysicalSizeXUnit="pixel" PhysicalSizeY="0.5"',
    ],
)
def test_invalid_physical_calibration_fails_even_without_source(tmp_path, physical):
    result = verify_ometiff(str(slide(tmp_path, physical=physical)))
    assert not result["pass"]
    assert any("PhysicalSize" in e for e in result["errors"])


def test_invalid_magnification_does_not_pass_source_check(tmp_path, monkeypatch):
    result = compare(monkeypatch, slide(tmp_path, mag="nan"))
    assert not result["pass"]


@pytest.mark.parametrize("level", [0, 1, 2])
def test_deep_checks_decodability_at_every_level(tmp_path, level):
    path = slide(tmp_path)
    with tifffile.TiffFile(path) as tif:
        p = tif.series[0].levels[level].pages[0]
        offset = p.dataoffsets[-1]
    # Only alter encoded payload; TIFF directory, tile count and file size remain valid.
    with path.open("r+b") as f:
        f.seek(offset)
        f.write(b"BAD!")
    assert verify_ometiff(str(path))["pass"]
    result = verify_ometiff(str(path), deep=True)
    assert not result["pass"]
    assert any(f"level {level}" in e.lower() for e in result["errors"])


def test_deep_reads_all_tiles_without_level_materialization(tmp_path, monkeypatch):
    path = slide(tmp_path)

    def forbid(*a, **k):
        raise AssertionError("whole-level reads are not permitted")

    monkeypatch.setattr(tifffile.TiffPageSeries, "asarray", forbid)
    result = verify_ometiff(str(path), deep=True)
    assert result["pass"], result["errors"]
    assert result["decoded_tiles_per_level"] == [16, 4, 1]


def test_rejects_strip_at_intermediate_level(tmp_path):
    result = verify_ometiff(str(slide(tmp_path, strip_level=1)))
    assert not result["pass"]
    assert any("tiled" in e for e in result["errors"])


def test_rejects_tile_range_outside_file_before_decoding(tmp_path):
    path = slide(tmp_path)
    with tifffile.TiffFile(path) as tif:
        tag = tif.series[0].levels[1].pages[0].tags["TileOffsets"]
        loc = tag.valueoffset
        fmt = tif.byteorder + ("Q" if tag.dtype.name == "LONG8" else "I")
    with path.open("r+b") as f:
        f.seek(loc)
        f.write(struct.pack(fmt, path.stat().st_size + 1))
    result = verify_ometiff(str(path))
    assert not result["pass"]
    assert any("bounds" in e for e in result["errors"])


@pytest.mark.parametrize(
    ("fill", "passed", "field", "phrase"),
    [
        (0, False, "errors", "entirely empty/black"),
        (128, True, "warnings", "variance"),
    ],
)
def test_deep_checks_smallest_image_pixels_not_padding(
    tmp_path, fill, passed, field, phrase
):
    result = verify_ometiff(str(slide(tmp_path, sizes=(19,), fill=fill)), deep=True)
    assert result["pass"] == passed
    assert any(phrase in message for message in result[field])


def test_strict_cli_escalates_profile_warning(tmp_path):
    result = CliRunner().invoke(
        verify_cli.main, [str(slide(tmp_path)), "--strict", "--json"]
    )
    assert result.exit_code == 1
    assert any("Strict mode:" in e for e in json.loads(result.output)["errors"])


def test_json_cli_reports_pyramid(tmp_path):
    result = CliRunner().invoke(verify_cli.main, [str(slide(tmp_path)), "--json"])
    assert result.exit_code == 0, result.output
    report = json.loads(result.output)
    assert report["pass"] and report["is_ome"] and report["is_bigtiff"]
    assert report["levels"] == [[64, 64, 3], [32, 32, 3], [16, 16, 3]]
    assert report["subifds"] == 2


@pytest.mark.parametrize("orientation_level", [0, 1])
def test_requires_native_top_left_output_frame(tmp_path, orientation_level):
    result = verify_ometiff(str(slide(tmp_path, orientation_level=orientation_level)))
    assert not result["pass"]
    assert any("Orientation=1" in e for e in result["errors"])


def test_top_level_directory_is_not_a_subifd(tmp_path):
    result = verify_ometiff(str(slide(tmp_path, toplevel=True)))
    assert not result["pass"]
    assert result["subifds"] == 0
    assert any("top-level IFD" in e for e in result["errors"])


@pytest.mark.parametrize("bad_kind", ["repeated", "outside", "base"])
def test_checks_actual_subifd_offsets(tmp_path, bad_kind):
    path = slide(tmp_path)
    with tifffile.TiffFile(path) as tif:
        base = tif.pages[0]
        tag = base.tags["SubIFDs"]
        offset = tag.valueoffset
        bad = {
            "repeated": base.subifds[1],
            "outside": path.stat().st_size + 1,
            "base": base.offset,
        }[bad_kind]
        fmt = tif.byteorder + ("Q" if tag.dtype.name in {"IFD8", "LONG8"} else "I")
    with path.open("r+b") as f:
        f.seek(offset)
        f.write(struct.pack(fmt, bad))
    result = verify_ometiff(str(path))
    assert not result["pass"]
    assert any("SubIFD" in e for e in result["errors"])


@pytest.mark.parametrize("which", ["output", "source", "hardlink"])
def test_html_report_cannot_replace_input_files(tmp_path, which, monkeypatch):
    import os

    output = slide(tmp_path)
    original = output.read_bytes()
    source = tmp_path / "source.svs"
    source.write_bytes(b"source fixture")
    monkeypatch.setattr(
        verify_cli, "read_svs_metadata", lambda _: {"width": 64, "height": 64}
    )
    target = output if which == "output" else source
    if which == "hardlink":
        target = tmp_path / "report.html"
        try:
            os.link(output, target)
        except PermissionError:
            pytest.skip("Filesystem does not permit creating a hardlink fixture")
    result = CliRunner().invoke(
        verify_cli.main,
        [str(output), "--source", str(source), "--html", str(target), "--json"],
    )
    assert result.exit_code == 1
    assert any("input" in e for e in json.loads(result.output)["errors"])
    assert output.read_bytes() == original
    assert source.read_bytes() == b"source fixture"
