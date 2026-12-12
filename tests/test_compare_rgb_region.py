"""Exercise the reference comparator as a standalone, offline checkout tool."""

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import tifffile
from click.testing import CliRunner

from svs_to_ometiff.cli import main
from tests.helpers import write_synthetic_33007_svs

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "compare_rgb_region.py"


def compare(out, ref, x=13, y=15):
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(out), str(ref), "--x", str(x), "--y", str(y)],
        capture_output=True, text=True, check=False,
    )


@pytest.fixture
def output_and_crop(tmp_path):
    source = tmp_path / "source.svs"
    output = tmp_path / "output.ome.tiff"
    reference = tmp_path / "reference.tif"
    write_synthetic_33007_svs(source, width=34, height=29)
    # Four synthetic (Y0, Cb, Y1, Cr) bytes per pair. Replace the neutral
    # fixture payload with two alternating rows whose RGB values are known.
    pairs = [bytes((0, 180, 16, 90)), bytes((16, 90, 0, 180))]
    with tifffile.TiffFile(source) as tif:
        offsets = tif.pages[0].dataoffsets
    with source.open("r+b") as handle:
        for offset in offsets:
            handle.seek(offset)
            handle.write((pairs[0] * 8 + pairs[1] * 8) * 8)
    result = CliRunner().invoke(
        main, [str(source), str(output), "--color-profile", "leica-12.4.7-yuyv",
               "--num-levels", "2", "--tile-size", "16", "--compression", "zlib"],
    )
    assert result.exit_code == 0, result.output
    # Frozen RGB reference uses neither the decoder nor pixels from its output.
    # X=13,Y=15 crosses tile boundaries and reaches the right and bottom edges.
    rgb = np.array([[[0, 0, 86], [0, 11, 105]],
                    [[83, 0, 0], [64, 0, 0]]], dtype=np.uint8)
    crop = np.tile(rgb, (15, 17, 1))[15:29, 13:34].copy()
    tifffile.imwrite(reference, crop, photometric="rgb")
    return output, reference, crop


def test_independent_crop_and_single_bad_channel(output_and_crop):
    output, ref, pixels = output_and_crop
    match = compare(output, ref)
    assert match.returncode == 0, match.stderr + match.stdout
    assert json.loads(match.stdout) == {
        "level": 0, "x": 13, "y": 15, "width": 21, "height": 14,
        "pixels_compared": 294, "pixels_different": 0,
        "channel_values_different_rgb": [0, 0, 0], "max_abs_error_rgb": [0, 0, 0],
    }
    pixels[-1, -1, 1] += 1
    tifffile.imwrite(ref, pixels, photometric="rgb")
    mismatch = compare(output, ref)
    assert mismatch.returncode == 1, mismatch.stderr
    report = json.loads(mismatch.stdout)
    assert report["pixels_different"] == 1
    assert report["channel_values_different_rgb"] == [0, 1, 0]
    assert report["max_abs_error_rgb"] == [0, 1, 0]


def test_rejects_incomplete_coverage_and_type_conversion(output_and_crop):
    output, ref, pixels = output_and_crop
    outside = compare(output, ref, x=14)
    assert outside.returncode == 2 and "outside" in outside.stderr
    tifffile.imwrite(ref, pixels.astype(np.uint16), photometric="rgb")
    bad_type = compare(output, ref)
    assert bad_type.returncode == 2 and "uint8" in bad_type.stderr

    tifffile.imwrite(ref, pixels, photometric="rgb", extratags=[(274, "H", 1, 4, False)])
    flipped = compare(output, ref)
    assert flipped.returncode == 2 and "orientation" in flipped.stderr


def test_unreadable_intersecting_tile_is_not_a_pixel_result(output_and_crop):
    output, ref, _ = output_and_crop
    with tifffile.TiffFile(output) as tif:
        page = tif.pages[0]
        offset, size = page.dataoffsets[-1], page.databytecounts[-1]
    # The synthetic zlib-compressed tile can no longer be decoded.
    with output.open("r+b") as handle:
        handle.seek(offset)
        handle.write(bytes(size))
    broken = compare(output, ref)
    assert broken.returncode == 2
    assert not broken.stdout.strip()
