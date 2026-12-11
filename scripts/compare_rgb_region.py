"""Compare a level-0 TIFF rectangle to an independent 1:1 RGB TIFF export."""

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import tifffile

MAX_REFERENCE_BYTES = 256 * 1024**2
MAX_TILE_BYTES = 32 * 1024**2


def _require_rgb(page, label):
    if not (
        page.dtype == np.uint8 and page.photometric == 2
        and page.planarconfig == 1 and page.samplesperpixel == 3
        and page.shape == (page.imagelength, page.imagewidth, 3)
    ):
        raise ValueError(f"{label} must be interleaved uint8 RGB (no alpha)")
    orientation = page.tags.get("Orientation")
    if orientation is not None and int(orientation.value) != 1:
        raise ValueError(f"{label} must have top-left orientation")


def compare_region(artifact: Path, reference: Path, x: int, y: int) -> dict:
    """Compare raw RGB values in level-0 storage coordinates without resampling."""
    with tifffile.TiffFile(artifact) as slide, tifffile.TiffFile(reference) as ref:
        page = slide.pages[0]
        region = ref.pages[0]
        _require_rgb(page, "Output page 0")
        _require_rgb(region, "Reference page 0")
        if not page.is_tiled or not slide.is_ome:
            raise ValueError("Expected a tiled OME-TIFF output")
        width, height = region.imagewidth, region.imagelength
        if width <= 0 or height <= 0:
            raise ValueError("Reference rectangle must be nonempty")
        if x < 0 or y < 0 or x + width > page.imagewidth or y + height > page.imagelength:
            raise ValueError("Reference rectangle is outside the level-0 image")
        if width * height * 3 > MAX_REFERENCE_BYTES:
            raise ValueError("Reference exceeds 256 MiB decoded; split into smaller regions")
        tw, th = page.tilewidth, page.tilelength
        if tw * th * 3 > MAX_TILE_BYTES:
            raise ValueError("Output tile exceeds 32 MiB decoded")
        # Reject absent/sparse data rather than reporting a match on implied zeros.
        if any(v <= 0 for v in region.dataoffsets) or any(v <= 0 for v in region.databytecounts):
            raise ValueError("Missing reference pixel data")
        expected = region.asarray(maxworkers=1)
        counts = np.zeros(3, dtype=np.int64)
        maxerr = np.zeros(3, dtype=np.int16)
        pixels = different = 0
        cols = (page.imagewidth + tw - 1) // tw
        for row in range(y // th, (y + height - 1) // th + 1):
            for col in range(x // tw, (x + width - 1) // tw + 1):
                i = row * cols + col
                offset, size = page.dataoffsets[i], page.databytecounts[i]
                if offset <= 0 or size <= 0:
                    raise ValueError("Missing intersecting output tile")
                if size > MAX_TILE_BYTES + 1024**2:
                    raise ValueError("Encoded output tile exceeds the reader limit")
                slide.filehandle.seek(offset)
                raw = slide.filehandle.read(size)
                if len(raw) != size:
                    raise ValueError("Incomplete intersecting output tile")
                tile, _, _ = page.decode(raw, i)
                if tile is None:
                    raise ValueError("Empty decoded output tile")
                bx, by = col * tw, row * th
                x0, x1 = max(x, bx), min(x + width, bx + tw)
                y0, y1 = max(y, by), min(y + height, by + th)
                actual = tile[0, y0 - by:y1 - by, x0 - bx:x1 - bx, :]
                target = expected[y0 - y:y1 - y, x0 - x:x1 - x, :]
                if actual.shape != target.shape:
                    raise ValueError("Incomplete decoded coverage of reference rectangle")
                error = np.abs(actual.astype(np.int16) - target)
                counts += np.count_nonzero(error, axis=(0, 1))
                maxerr = np.maximum(maxerr, error.max(axis=(0, 1)))
                different += int(np.count_nonzero(np.any(error, axis=2)))
                pixels += actual.shape[0] * actual.shape[1]
    if pixels != width * height:
        raise ValueError("Comparison did not cover every reference pixel")
    return {
        "level": 0, "x": x, "y": y, "width": width, "height": height,
        "pixels_compared": pixels, "pixels_different": different,
        "channel_values_different_rgb": counts.tolist(), "max_abs_error_rgb": maxerr.tolist(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path, help="finished, tiled RGB OME-TIFF")
    parser.add_argument("reference", type=Path, help="unscaled native vendor RGB TIFF region")
    parser.add_argument("--x", type=int, required=True, help="zero-based left pixel")
    parser.add_argument("--y", type=int, required=True, help="zero-based top pixel")
    args = parser.parse_args()
    try:
        report = compare_region(args.artifact, args.reference, args.x, args.y)
    # Codec backends raise different exceptions. Exit 1 is reserved for an
    # actual, completed RGB comparison with differing pixels.
    except Exception as exc:
        parser.exit(2, f"Comparison not completed: {exc}\n")
    print(json.dumps(report))
    return int(report["pixels_different"] != 0)


if __name__ == "__main__":
    sys.exit(main())
