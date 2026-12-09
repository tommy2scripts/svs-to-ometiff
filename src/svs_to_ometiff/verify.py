"""Read-only integrity checks for the converter's single-image OME BigTIFF profile."""

import json
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Optional

import click
import numpy as np
import tifffile

from svs_to_ometiff.tile_reader import read_svs_metadata
from svs_to_ometiff.qc_report import generate_qc_html


# Common calibrated OME microscopy units; never treat "pixel" or ASCII "um" as micrometres.
_UM_PER_UNIT = {
    "m": 1e6,
    "dm": 1e5,
    "cm": 1e4,
    "mm": 1e3,
    "\u00b5m": 1.0,
    "nm": 1e-3,
    "pm": 1e-6,
    "fm": 1e-9,
    "\u00c5": 1e-4,
    "in": 25400.0,
}


def _positive(value, label):
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a finite, positive number") from None
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{label} must be a finite, positive number")
    return number


def _calibration(ome_xml, report):
    if not ome_xml:
        report["errors"].append("Missing OME-XML")
        return None
    root = ET.fromstring(ome_xml)
    images = root.findall("{*}Image")
    if len(images) != 1:
        report["errors"].append("Converter profile expects exactly one OME Image")
        return None
    pixels = images[0].find("{*}Pixels")
    if pixels is None:
        report["errors"].append("OME Image is missing Pixels metadata")
        return None
    if report["levels"]:
        height, width = report["levels"][0][:2]
        expected = dict(SizeX=width, SizeY=height, SizeC=3, SizeZ=1, SizeT=1)
        if (
            any(int(pixels.get(k, 0)) != v for k, v in expected.items())
            or pixels.get("Type") != "uint8"
        ):
            report["errors"].append(
                "OME Pixels dimensions or Type disagree with the uint8 RGB base image"
            )
    if ("PhysicalSizeX" in pixels.attrib) != ("PhysicalSizeY" in pixels.attrib):
        report["errors"].append(
            "Partial OME physical calibration: require both PhysicalSizeX and PhysicalSizeY"
        )
    for axis in "XY":
        key = "PhysicalSize" + axis
        value = pixels.get(key)
        if value is None:
            report["warnings"].append(
                f"OME physical pixel size / MPP metadata {key} was not found"
            )
            continue
        unit = pixels.get(key + "Unit", "\u00b5m")  # OME schema default
        if unit not in _UM_PER_UNIT:
            report["errors"].append(
                f"{key} has unsupported physical unit {unit!r}; expected a calibrated OME "
                "length unit such as nm, \u00b5m, or mm"
            )
            continue
        try:
            um = _positive(value, key) * _UM_PER_UNIT[unit]
            report["physical_size_" + axis.lower()] = _positive(um, key)
        except ValueError as exc:
            report["errors"].append(str(exc))
    objective = root.find("{*}Instrument/{*}Objective")
    if objective is not None and objective.get("NominalMagnification") is not None:
        try:
            return _positive(
                objective.get("NominalMagnification"), "NominalMagnification"
            )
        except ValueError as exc:
            report["errors"].append(str(exc))
    return None


def _source_check(path, report, magnification, tolerance):
    try:
        meta = read_svs_metadata(path)
        if report["levels"]:
            h, w = report["levels"][0][:2]
            if w != meta["width"] or h != meta["height"]:
                report["errors"].append(
                    f"Output Level 0 dimensions {w}x{h} do not match source dimensions "
                    f"{meta['width']}x{meta['height']}"
                )
        if meta.get("mpp") is not None:
            src = _positive(meta["mpp"], "Source MPP")
            x, y = report["physical_size_x"], report["physical_size_y"]
            if x is None or y is None:
                report["errors"].append(
                    "Source has MPP, but output lacks valid physical pixel size metadata"
                )
            elif abs(x - src) > tolerance or abs(y - src) > tolerance:
                report["errors"].append(
                    f"Output MPP ({x:.6f}, {y:.6f}) differs from source MPP {src:.6f} "
                    f"by more than tolerance {tolerance}"
                )
        if meta.get("magnification") is not None:
            src = _positive(meta["magnification"], "Source magnification")
            if magnification is None:
                report["warnings"].append(
                    "Source has magnification, but output is missing nominal magnification metadata"
                )
            elif abs(magnification - src) > 1e-2:
                report["errors"].append(
                    f"Output magnification {magnification}x does not match source magnification {src}x"
                )
    except Exception as exc:
        report["errors"].append(f"Failed to read or compare source metadata: {exc}")


def _tile_layout(page, size):
    """Check dense interleaved RGB tile layout before reading pixels."""
    if not page.is_tiled or not page.tilewidth or not page.tilelength:
        raise ValueError("is not tiled")
    orientation = page.tags.get("Orientation")
    if orientation is not None and int(orientation.value) != 1:
        raise ValueError(
            "profile requires top-left Orientation=1; refusing to infer a coordinate transform"
        )
    # JPEG-in-TIFF commonly stores YCbCr, which tifffile decodes to RGB.
    rgb = int(page.photometric) == 2 or (
        int(page.photometric) == 6 and int(page.compression) in {6, 7, 34892, 33007}
    )
    if (
        not rgb
        or page.samplesperpixel != 3
        or int(page.planarconfig) != 1
        or page.dtype != np.dtype("uint8")
        or page.shape != (page.imagelength, page.imagewidth, 3)
    ):
        raise ValueError("expected interleaved RGB (Y, X, 3), uint8")
    tw, th = page.tilewidth, page.tilelength
    n = ((page.imagewidth + tw - 1) // tw) * ((page.imagelength + th - 1) // th)
    offsets, counts = page.dataoffsets, page.databytecounts
    if n < 1 or len(offsets) != n or len(counts) != n:
        raise ValueError(
            f"expected {n} tiles, found {len(offsets)} offsets and {len(counts)} byte counts"
        )
    for i, (offset, count) in enumerate(zip(offsets, counts)):
        if offset < 16 or count <= 0 or offset + count > size:
            raise ValueError(
                f"tile {i} offset/byte count outside file bounds or missing"
            )
        if int(page.compression) == 1 and count != tw * th * 3:
            raise ValueError(
                f"tile {i} uncompressed byte count disagrees with tile dimensions"
            )
    return n


def _decode_level(page, n, index, last, report):
    """Decode all segments sequentially; never materialize a whole pyramid level."""
    count = 0
    low, high = 255, 0
    try:
        for tile, pos, _shape in page.segments(
            maxworkers=1, sort=False, buffersize=4 << 20
        ):
            if (
                tile is None
                or tile.shape != (1, page.tilelength, page.tilewidth, 3)
                or tile.dtype != page.dtype
            ):
                raise ValueError("missing tile or unexpected decoded shape/dtype")
            if last:
                # Exclude storage padding from the blank/uniform-image check.
                h = min(page.tilelength, page.imagelength - pos[2])
                w = min(page.tilewidth, page.imagewidth - pos[3])
                active = tile[0, :h, :w, :]
                low = min(low, int(active.min()))
                high = max(high, int(active.max()))
            count += 1
        if count != n:
            raise ValueError(f"decoded {count} of {n} expected tiles")
        if last and high == 0:
            report["errors"].append(
                "Deep check failed: the smallest pyramid level is entirely empty/black (all zeroes)"
            )
        elif last and low == high:
            report["warnings"].append(
                "Deep check warning: the smallest pyramid level has zero variance/is uniform"
            )
    except Exception as exc:
        report["errors"].append(
            f"Deep verification failed at level {index}, tile {count}: {exc}"
        )
    finally:
        report["decoded_tiles_per_level"][index] = count


def verify_ometiff(
    path: str,
    *,
    min_levels: int = 1,
    expected_tile_size: Optional[int] = 1024,
    source_path: Optional[str] = None,
    deep: bool = False,
    tolerance: float = 1e-4,
) -> dict:
    """Verify the converter's single-image tiled RGB profile (not general OME conformance).

    Structural mode checks actual SubIFD pointers, level geometry and tile byte ranges.
    Deep mode also decodes every tile in every level. Neither proves source pixel
    equivalence or spatial registration. Returned physical sizes are micrometres/pixel.
    """
    report = dict(
        is_ome=False,
        is_bigtiff=False,
        levels=[],
        subifds=0,
        tile_width=None,
        tile_height=None,
        dtype=None,
        physical_size_x=None,
        physical_size_y=None,
        errors=[],
        warnings=[],
        verification_mode="full_tile_decode" if deep else "structure",
        decoded_tiles_per_level=[],
    )
    try:
        if not math.isfinite(tolerance) or tolerance < 0:
            raise ValueError("MPP tolerance must be finite and nonnegative")
        if min_levels < 1:
            raise ValueError("min_levels must be positive")
        # Verification is confined to this one file, never sibling/companion files.
        with tifffile.TiffFile(path, _multifile=False) as tif:
            report["is_ome"], report["is_bigtiff"] = (
                bool(tif.is_ome),
                bool(tif.is_bigtiff),
            )
            if not tif.is_ome:
                report["errors"].append("Not an OME-TIFF (is_ome=False)")
            if not tif.is_bigtiff:
                report["errors"].append("Not a BigTIFF (is_bigtiff=False)")
            if len(tif.pages) != 1:
                report["errors"].append(
                    "Converter profile expects one top-level IFD; reduced levels must be SubIFDs"
                )
            base = tif.pages[0]
            size = tif.filehandle.size
            offsets = tuple(base.subifds or ())
            report.update(
                subifds=len(offsets),
                tile_width=base.tilewidth,
                tile_height=base.tilelength,
                dtype=str(base.dtype),
            )
            if (
                len(set(offsets)) != len(offsets)
                or base.offset in offsets
                or any(o < 16 or o >= size for o in offsets)
            ):
                raise ValueError("Invalid, repeated, or out-of-bounds SubIFD offset")
            if not tif.series:
                raise ValueError("No series found in TIFF")
            levels = tif.series[0].levels
            report["levels"] = [level.shape for level in levels]
            report["decoded_tiles_per_level"] = [0] * len(levels)
            if len(levels) < min_levels:
                report["errors"].append(
                    f"Expected at least {min_levels} levels, found {len(levels)}"
                )
            if any(len(level.pages) != 1 or level.pages[0] is None for level in levels):
                raise ValueError(
                    "Expected one readable RGB image plane per pyramid level"
                )
            pages = [level.pages[0] for level in levels]
            if tuple(p.offset for p in pages) != (base.offset, *offsets):
                raise ValueError(
                    "Reported levels do not match the base IFD's actual ordered SubIFD pointers"
                )
            if (
                expected_tile_size is not None
                and (base.tilewidth, base.tilelength) != (expected_tile_size,) * 2
            ):
                report["warnings"].append(
                    f"Level 0 tile size is {base.tilewidth} x {base.tilelength}; expected "
                    f"{expected_tile_size} x {expected_tile_size} for the default profile"
                )
            magnification = _calibration(tif.ome_metadata, report)
            for i, page in enumerate(pages):
                try:
                    if i:
                        prev = pages[i - 1]
                        if (
                            page.imagewidth > prev.imagewidth
                            or page.imagelength > prev.imagelength
                            or (page.imagewidth, page.imagelength)
                            == (prev.imagewidth, prev.imagelength)
                        ):
                            raise ValueError("pyramid dimensions do not decrease")
                        if not page.is_reduced:
                            report["warnings"].append(
                                f"Level {i} lacks the reduced-image SubfileType bit"
                            )
                    if i and page.subifds:
                        raise ValueError(
                            "nested SubIFDs are not ordered direct children of the base plane"
                        )
                    if tuple(levels[i].shape) != tuple(page.shape):
                        raise ValueError(
                            "declared series dimensions disagree with TIFF image dimensions"
                        )
                    n = _tile_layout(page, size)
                except Exception as exc:
                    report["errors"].append(f"Level {i}: {exc}")
                    continue
                if deep:
                    _decode_level(page, n, i, i == len(pages) - 1, report)
            if source_path is not None:
                _source_check(source_path, report, magnification, tolerance)
    except Exception as exc:
        report["errors"].append(f"Verification failed: {exc}")
    report["pass"] = not report["errors"]
    return report


@click.command()
@click.argument("path", type=click.Path(exists=True))
@click.option(
    "--min-levels",
    default=1,
    type=int,
    show_default=True,
    help="Minimum number of pyramid levels required.",
)
@click.option(
    "--source",
    type=click.Path(exists=True),
    help="Path to the original SVS source for metadata comparison.",
)
@click.option(
    "--deep",
    is_flag=True,
    help="Stream-decode every tile on every level (full read; slower). Checks readability, not source pixel equality or image registration.",
)
@click.option(
    "--json",
    "json_output",
    is_flag=True,
    help="Format verification output as machine-readable JSON.",
)
@click.option(
    "--strict",
    is_flag=True,
    help="Strict mode (escalates warnings to errors and fails verification).",
)
@click.option(
    "--tolerance",
    default=1e-4,
    type=float,
    show_default=True,
    help="Absolute source-comparison tolerance in micrometres/pixel.",
)
@click.option(
    "--html",
    "html_report",
    type=click.Path(),
    help="Path to save a standalone HTML QC report.",
)
def main(
    path: str,
    min_levels: int,
    source: Optional[str],
    deep: bool,
    json_output: bool,
    strict: bool,
    tolerance: float,
    html_report: Optional[str],
) -> None:
    """Verify a single-image, tiled RGB OME BigTIFF, its SubIFDs and tile byte ranges.

    PATH is the path to the OME-TIFF file to verify.

    Exit code 0 means all checks passed, exit code 1 means one or more
    checks failed.
    """
    try:
        result = verify_ometiff(
            path,
            min_levels=min_levels,
            source_path=source,
            deep=deep,
            tolerance=tolerance,
        )
    except Exception as exc:
        if json_output:
            click.echo(
                json.dumps(
                    {
                        "pass": False,
                        "errors": [f"Error: {exc}"],
                        "warnings": [],
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
        else:
            click.echo(f"[FAIL] {path}")
            click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    # Escalating warnings to errors in strict mode
    if strict and result["warnings"]:
        for warning in result["warnings"]:
            result["errors"].append(f"Strict mode: {warning}")
        result["pass"] = False

    # Generate standalone HTML QC report if requested
    if html_report is not None:
        try:
            target = Path(html_report)
            if target.exists() and any(
                target.samefile(candidate)
                for candidate in (path, source)
                if candidate is not None
            ):
                raise ValueError("HTML report must not overwrite either input image")
            report_content = generate_qc_html(path, result, source_path=source)
            target.write_text(report_content, encoding="utf-8")
        except Exception as exc:
            result["errors"].append(f"Failed to generate HTML QC report: {exc}")
            result["pass"] = False

    if json_output:
        click.echo(json.dumps(result, indent=2, sort_keys=True))
        if not result["pass"]:
            sys.exit(1)
        return

    status = "PASS" if result["pass"] else "FAIL"
    click.echo(f"[{status}] {path}")
    click.echo(f"OME: {'yes' if result['is_ome'] else 'no'}")
    click.echo(f"BigTIFF: {'yes' if result['is_bigtiff'] else 'no'}")
    click.echo(f"Levels: {len(result['levels'])}")
    click.echo(f"Level shapes: {result['levels']}")
    click.echo(f"Dtype: {result['dtype']}")
    click.echo(f"SubIFDs: {result['subifds']}")
    click.echo(f"Tile size: {result['tile_width']} x {result['tile_height']}")
    if result["physical_size_x"] is not None and result["physical_size_y"] is not None:
        click.echo(
            "Physical pixel size: "
            f"{result['physical_size_x']} x {result['physical_size_y']} µm/px"
        )
    else:
        click.echo("Physical pixel size: not found")

    if result["warnings"]:
        click.echo("Warnings:")
        for warning in result["warnings"]:
            click.echo(f"  - {warning}", err=True)

    if result["errors"]:
        click.echo("Errors:")
        for err in result["errors"]:
            click.echo(f"  - {err}", err=True)

    if not result["pass"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
