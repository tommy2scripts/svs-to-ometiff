"""Geometry and color-provenance policy for page zero of a raw YUYV SVS."""

import struct

import numpy as np
import pytest
import tifffile
from click.testing import CliRunner

from svs_to_ometiff import convert
from svs_to_ometiff.inspect import inspect_svs, main as inspect_cli
from svs_to_ometiff.tile_reader import read_svs_metadata
from tests.helpers import expected_rgb_from_luma, make_known_yuyv_tile, write_synthetic_33007_svs


def _write_slide(path, *, orientation=None, icc=False):
    tags = []
    if orientation is not None:
        tags.append((274, "H", 1, orientation, False))
    if icc:
        # Opaque bytes: the reader must report tag presence, not parse, apply
        # or bless a possibly incompatible input color space.
        profile = b"opaque test profile"
        tags.append((34675, "B", len(profile), profile, False))
    data = np.frombuffer(make_known_yuyv_tile(32, 16), dtype="<u2").reshape(16, 32)
    tifffile.imwrite(
        path, data, byteorder="<", tile=(16, 16), photometric="minisblack",
        description="Aperio synthetic|MPP = 0.5", metadata=None, extratags=tags,
    )
    with tifffile.TiffFile(path) as tif:
        offset = tif.pages[0].tags["Compression"].valueoffset
    with path.open("r+b") as stream:
        stream.seek(offset)
        stream.write(struct.pack("<H", 33007))


@pytest.mark.parametrize("orientation", [None, 1])
def test_default_and_explicit_top_left_preserve_geometry(tmp_path, orientation):
    slide = tmp_path / "top-left.svs"
    _write_slide(slide, orientation=orientation)
    metadata = read_svs_metadata(str(slide))
    assert metadata["orientation"] == 1
    assert metadata["has_icc_profile"] is False
    info = inspect_svs(str(slide))
    assert (info["width"], info["height"], info["orientation"]) == (32, 16, 1)
    assert info["convertible"] is True
    assert info["has_icc_profile"] is False


@pytest.mark.parametrize("orientation", range(2, 9))
def test_nonstandard_orientation_is_rejected_before_output(tmp_path, orientation):
    slide, output = tmp_path / "oriented.svs", tmp_path / "out.ome.tiff"
    _write_slide(slide, orientation=orientation)
    with pytest.raises(ValueError, match=f"Orientation={orientation}"):
        convert(str(slide), str(output), tile_size=16, num_levels=1, compression=None, verbose=False)
    assert not output.exists()
    result = CliRunner().invoke(inspect_cli, [str(slide)])
    assert result.exit_code != 0
    assert f"Orientation={orientation}" in result.output


def test_inspector_reports_color_policy_without_claiming_color_management(tmp_path):
    slide = tmp_path / "tagged.svs"
    _write_slide(slide, icc=True)
    assert read_svs_metadata(str(slide))["has_icc_profile"] is True
    info = inspect_svs(str(slide))
    assert info["has_icc_profile"] is True
    assert info["convertible"] is True
    result = CliRunner().invoke(inspect_cli, [str(slide)])
    assert result.exit_code == 0
    assert "ICC" in result.output and "not applied or copied" in result.output


def test_conversion_warns_once_and_does_not_relabel_rgb_with_source_profile(tmp_path):
    slide, output = tmp_path / "tagged.svs", tmp_path / "result.ome.tiff"
    _write_slide(slide, icc=True)
    with pytest.warns(UserWarning, match="not applied or copied") as captured:
        convert(str(slide), str(output), tile_size=16, num_levels=1, compression=None, verbose=False)
    assert len(captured) == 1
    with tifffile.TiffFile(output) as tif:
        assert 34675 not in tif.pages[0].tags
        np.testing.assert_array_equal(tif.pages[0].asarray(), expected_rgb_from_luma(32, 16))


@pytest.mark.parametrize("mpp", ["nan", "inf", "-inf", "1e999"])
def test_source_rejects_nonfinite_physical_pixel_size(tmp_path, mpp):
    slide = tmp_path / "bad-scale.svs"
    write_synthetic_33007_svs(slide, description=f"Aperio synthetic|MPP = {mpp}")
    with pytest.raises(ValueError, match="MPP must be positive and finite"):
        read_svs_metadata(str(slide))


@pytest.mark.parametrize("mag", ["inf", "nan", "-inf"])
def test_nonfinite_optional_magnification_is_not_reported(tmp_path, mag):
    slide = tmp_path / "bad-mag.svs"
    write_synthetic_33007_svs(slide, description=f"Aperio synthetic|MPP = 0.5|AppMag = {mag}")
    assert inspect_svs(str(slide))["magnification"] is None


def test_stripped_input_gives_actionable_geometry_error(tmp_path):
    slide = tmp_path / "stripped.svs"
    tifffile.imwrite(slide, np.zeros((16, 16), dtype="u2"), metadata=None,
                     description="Aperio synthetic|MPP = 0.5")
    with pytest.raises(ValueError, match="must be tiled"):
        read_svs_metadata(str(slide))
