import io
import xml.etree.ElementTree as ET

import numpy as np
import pytest
import tifffile
from click.testing import CliRunner
from PIL import Image

from svs_to_ometiff.cli import main
from svs_to_ometiff.config import ConvertConfig
from svs_to_ometiff.converter import convert
from svs_to_ometiff.yuyv_decoder import LEICA_COLOR_PROFILE, yuyv_to_rgb
from tests.helpers import write_synthetic_33007_svs


def test_dark_luma_is_not_clamped_before_chroma():
    # These guard values are independently checked against the vendor export.
    # First pixel below nominal black; shared Cb=180 and Cr=90.
    packed = bytes((0, 180, 16, 90, 235, 128, 236, 128))
    actual = yuyv_to_rgb(packed, 4, 1, color_profile=LEICA_COLOR_PROFILE)
    np.testing.assert_array_equal(actual[0], [[0, 0, 86], [0, 11, 105], [255, 255, 255], [255, 255, 255]])
    assert not np.array_equal(actual, yuyv_to_rgb(packed, 4, 1))


def test_cli_opt_in_writes_lossless_pyramid_and_legacy_default_unchanged(tmp_path):
    source = tmp_path / "source.svs"
    write_synthetic_33007_svs(source, width=32, height=32)
    runner = CliRunner()
    options = ["--tile-size", "16", "--num-levels", "2", "--compression", "deflate"]
    outputs = {}
    for name in ("default", "leica"):
        dest = tmp_path / f"{name}.ome.tiff"
        flags = ["--color-profile", LEICA_COLOR_PROFILE] if name == "leica" else []
        result = runner.invoke(main, [str(source), str(dest), *options, *flags])
        assert result.exit_code == 0, result.output
        with tifffile.TiffFile(dest) as t:
            assert len(t.series[0].levels) == 2
            pixels = ET.fromstring(t.ome_metadata).find(".//{*}Pixels")
            assert pixels.attrib["PhysicalSizeX"] == "0.5"
            assert "PhysicalSizeXUnit" not in pixels.attrib
            assert "PhysicalSizeYUnit" not in pixels.attrib
            outputs[name] = t.pages[0].asarray()
    assert outputs["default"][0, 16, 0] == 16
    assert outputs["leica"][0, 16, 0] == 0
    assert outputs["leica"][7, 11, 0] == 255  # Neutral chroma, Y=235.


def test_leica_profile_disallows_lossy_compression():
    with pytest.raises(ValueError, match="lossless"):
        ConvertConfig("source.svs", "out.ome.tiff", compression="jpeg", color_profile=LEICA_COLOR_PROFILE)


def test_length_valid_jpeg_under_33007_is_rejected_without_output(tmp_path):
    source = tmp_path / "mislabeled.svs"
    out = tmp_path / "never-written.ome.tiff"
    write_synthetic_33007_svs(source, width=32, height=32, src_tile_size=32)
    with tifffile.TiffFile(source) as t:
        location = t.pages[0].dataoffsets[0]
        n = t.pages[0].databytecounts[0]
    jpeg = io.BytesIO()
    Image.new("RGB", (32, 32), (80, 40, 120)).save(jpeg, format="JPEG")
    data = jpeg.getvalue()
    assert len(data) < n and data.startswith(bytes((255, 216)))
    with source.open("r+b") as f:
        f.seek(location)
        f.write(data.ljust(n, bytes((0,))))
    for profile in ("legacy-full-range", LEICA_COLOR_PROFILE):
        with pytest.raises(ValueError, match="JPEG start-of-image"):
            convert(str(source), str(out), color_profile=profile, tile_size=16, num_levels=2)
        assert not out.exists()
