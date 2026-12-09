"""
SVS inspection helper and CLI command.

Provides a lightweight way to inspect source SVS metadata without decoding
any image tiles. Reuses ``read_svs_metadata`` from the tile_reader module.
"""

import sys

import click

from svs_to_ometiff.tile_reader import ICC_PROFILE_WARNING, read_svs_metadata

SUPPORTED_COMPRESSION = 33007


def inspect_svs(path: str) -> dict[str, object]:
    """
    Return metadata about a source SVS file.

    Does not decode any image tiles — only reads TIFF headers and tags.

    Args:
        path: Path to the SVS file.

    Returns:
        Dict with keys: compression, width, height, convertible,
        src_tile_width, src_tile_height, tile_count, mpp, magnification,
        orientation and has_icc_profile (source page zero).

    Raises:
        FileNotFoundError: If the file does not exist.
        ValueError: Propagated from ``read_svs_metadata`` on invalid SVS.
    """
    meta = read_svs_metadata(path)
    compression = meta["compression"]
    return {
        "compression": compression,
        "width": meta["width"],
        "height": meta["height"],
        "convertible": compression == SUPPORTED_COMPRESSION,
        "src_tile_width": meta["src_tile_width"],
        "src_tile_height": meta["src_tile_height"],
        "tile_count": meta["tile_count"],
        "mpp": meta["mpp"],
        "magnification": meta.get("magnification"),
        "orientation": meta["orientation"],
        "has_icc_profile": meta["has_icc_profile"],
    }


@click.command()
@click.argument("svs_path", type=click.Path(exists=True))
def main(svs_path: str) -> None:
    """Inspect a source SVS file and print its metadata."""
    try:
        info = inspect_svs(svs_path)
    except FileNotFoundError:
        click.echo(f"Error: file not found: {svs_path}", err=True)
        sys.exit(1)
    except (ValueError, Exception) as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    click.echo(f"Compression: {info['compression']}")
    click.echo(f"Dimensions: {info['width']} x {info['height']}")
    click.echo(f"TIFF orientation: {info['orientation']} (top-left)")
    if info["has_icc_profile"]:
        click.echo(f"Warning: {ICC_PROFILE_WARNING}", err=True)
    else:
        click.echo("ICC profile: none on source page 0")
    click.echo(f"Tile size: {info['src_tile_width']} x {info['src_tile_height']}")
    mpp = info["mpp"]
    click.echo(f"MPP: {mpp}")
    magnification = info.get("magnification")
    if magnification is not None:
        mag_display = int(magnification) if magnification == int(magnification) else magnification
        click.echo(f"Magnification: {mag_display}X")

    if info["convertible"]:
        click.echo("Convertible: yes")
    else:
        click.echo(
            f"Convertible: no (only {SUPPORTED_COMPRESSION} is supported)",
            err=True,
        )
        sys.exit(1)
