"""No-clobber policy across the CLI, conversion API and low-level TIFF writer."""

import os

import numpy as np
import pytest
import tifffile
from click.testing import CliRunner

from svs_to_ometiff import batch, cli, converter, writer
from svs_to_ometiff.config import ConvertConfig
from tests.helpers import write_synthetic_33007_svs


def _write(path, **kwargs):
    writer.write_pyramidal_ometiff(
        str(path), [np.zeros((16, 16, 3), np.uint8)], 0.5,
        tile_size=16, compression=None, verbose=False, **kwargs,
    )


def test_existing_output_refused_before_decode(tmp_path, monkeypatch):
    dest = tmp_path / "old.ome.tiff"
    dest.write_bytes(b"keep")
    monkeypatch.setattr(converter, "read_svs_metadata", lambda _: pytest.fail("read source"))
    with pytest.raises(FileExistsError, match="already exists"):
        converter.convert(str(tmp_path / "unused.svs"), str(dest))
    assert dest.read_bytes() == b"keep"


def test_writer_no_clobber_and_explicit_overwrite(tmp_path):
    dest = tmp_path / "old.ome.tiff"
    dest.write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        _write(dest)
    assert dest.read_bytes() == b"keep"
    _write(dest, overwrite=True)
    with tifffile.TiffFile(dest) as tif:
        assert tif.pages[0].shape == (16, 16, 3)
    assert list(tmp_path.iterdir()) == [dest]


def test_concurrent_output_appearing_during_write_wins(tmp_path, monkeypatch):
    dest = tmp_path / "race.ome.tiff"
    original = writer._iter_padded_tiles

    def create_competing_result(*args, **kw):
        with dest.open("xb") as stream:
            stream.write(b"other completed conversion")
        yield from original(*args, **kw)

    monkeypatch.setattr(writer, "_iter_padded_tiles", create_competing_result)
    with pytest.raises(FileExistsError):
        _write(dest)
    assert dest.read_bytes() == b"other completed conversion"
    assert list(tmp_path.iterdir()) == [dest]


def test_failed_explicit_overwrite_leaves_existing_intact(tmp_path, monkeypatch):
    dest = tmp_path / "old.ome.tiff"
    dest.write_bytes(b"previous valid output")

    def fail(*args, **kwargs):
        raise RuntimeError("simulated encoder failure")

    monkeypatch.setattr(writer.tifffile.TiffWriter, "write", fail)
    with pytest.raises(RuntimeError, match="simulated encoder failure"):
        _write(dest, overwrite=True)
    assert dest.read_bytes() == b"previous valid output"
    assert list(tmp_path.iterdir()) == [dest]


@pytest.mark.parametrize("value", ["false", 1, None])
def test_truthy_strings_are_not_overwrite_authorization(tmp_path, value):
    dest = tmp_path / "old.ome.tiff"
    dest.write_bytes(b"keep")
    with pytest.raises((ValueError, TypeError), match="overwrite"):
        _write(dest, overwrite=value)
    with pytest.raises((ValueError, TypeError), match="overwrite"):
        ConvertConfig.from_dict(dict(input_svs="a.svs", output_ometiff=str(dest), overwrite=value))
    assert dest.read_bytes() == b"keep"


def test_forced_overwrite_cannot_target_source(tmp_path):
    source = tmp_path / "slide.svs"
    source.write_bytes(b"source")
    with pytest.raises(ValueError, match="different"):
        converter.convert(str(source), str(source), overwrite=True)
    assert source.read_bytes() == b"source"


def test_forced_overwrite_cannot_alias_source(tmp_path):
    source = tmp_path / "slide.svs"
    source.write_bytes(b"source")
    dest = tmp_path / "alias.ome.tiff"
    try:
        os.link(source, dest)
    except PermissionError:
        pytest.skip("test filesystem denies hard link creation")
    with pytest.raises(ValueError, match="different"):
        converter.convert(str(source), str(dest), overwrite=True)
    assert source.read_bytes() == dest.read_bytes() == b"source"


def test_single_cli_existing_without_flag_skips_even_preflight(tmp_path):
    src = tmp_path / "bad.svs"
    src.write_bytes(b"not TIFF")
    dest = tmp_path / "old.ome.tiff"
    dest.write_bytes(b"keep")
    result = CliRunner().invoke(cli.main, [str(src), str(dest)])
    assert result.exit_code != 0
    assert "already exists" in result.output
    assert dest.read_bytes() == b"keep"


@pytest.mark.parametrize("which", ["single", "batch"])
def test_cli_explicit_overwrite_end_to_end(tmp_path, which):
    src = tmp_path / "slide.svs"
    write_synthetic_33007_svs(src)
    dest = tmp_path / "slide.ome.tiff"
    dest.write_bytes(b"previous")
    common = ["--no-preflight", "--quiet", "--tile-size", "16", "--num-levels", "1"]
    command, args = ((cli.main, [str(src), str(dest), "--overwrite"]) if which == "single"
                     else (batch.main, [str(tmp_path), "--force"]))
    result = CliRunner().invoke(command, args + common)
    assert result.exit_code == 0, result.output
    with tifffile.TiffFile(dest) as tif:
        assert tif.is_ome and tif.pages[0].shape == (16, 16, 3)



@pytest.mark.parametrize("mpp", [float("nan"), float("inf")])
def test_nonfinite_scale_is_not_valid_ome_metadata(mpp):
    with pytest.raises(ValueError, match="mpp"):
        writer.build_ome_xml(16, 16, mpp)
