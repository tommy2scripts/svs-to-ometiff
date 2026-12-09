"""Disk-space preflight estimation tests."""

from pathlib import Path

import pytest

from svs_to_ometiff.preflight import (
    PreflightError,
    check_preflight,
    estimate_full_res_rgb_bytes,
    estimate_pyramid_rgb_bytes,
)


def test_estimate_full_res_rgb_bytes_from_dimensions() -> None:
    assert estimate_full_res_rgb_bytes(width=10, height=20) == 10 * 20 * 3


def test_estimate_pyramid_rgb_bytes_includes_requested_levels() -> None:
    assert estimate_pyramid_rgb_bytes(
        width=16,
        height=16,
        num_levels=3,
        downsample_factor=2,
    ) == (16 * 16 * 3) + (8 * 8 * 3) + (4 * 4 * 3)


def test_check_preflight_applies_safety_factor(tmp_path: Path) -> None:
    def fake_disk_usage(path: str):
        return (1_000_000, 0, 1_000_000)

    result = check_preflight(
        width=10,
        height=10,
        output_path=tmp_path / "out.ome.tiff",
        temp_dir=tmp_path,
        num_levels=1,
        downsample_factor=2,
        safety_factor=1.5,
        disk_usage=fake_disk_usage,
    )

    assert result.full_res_rgb_bytes == 300
    assert result.required_temp_bytes == 450
    assert result.required_output_bytes == 450
    assert result.pass_ is True


def test_check_preflight_passes_when_space_is_available(tmp_path: Path) -> None:
    def fake_disk_usage(path: str):
        return (1_000_000, 0, 1_000_000)

    result = check_preflight(
        width=100,
        height=100,
        output_path=tmp_path / "out.ome.tiff",
        temp_dir=tmp_path,
        num_levels=2,
        downsample_factor=2,
        safety_factor=1.2,
        disk_usage=fake_disk_usage,
    )

    assert result.pass_ is True
    assert result.errors == []


def test_check_preflight_fails_when_temp_space_is_insufficient(tmp_path: Path) -> None:
    def fake_disk_usage(path: str):
        return (1_000_000, 0, 1)

    with pytest.raises(PreflightError) as exc_info:
        check_preflight(
            width=100,
            height=100,
            output_path=tmp_path / "out.ome.tiff",
            temp_dir=tmp_path,
            num_levels=2,
            downsample_factor=2,
            safety_factor=1.2,
            disk_usage=fake_disk_usage,
        )

    assert "Insufficient temp space" in str(exc_info.value)
    assert "Use --temp-dir on a larger local SSD" in str(exc_info.value)


def _peak_check(tmp_path, *, free_temp, free_output):
    scratch = tmp_path / "scratch"
    destination = tmp_path / "dest"

    def free(path):
        return (20_000_000, 0, free_temp if Path(path) == scratch else free_output)

    return check_preflight(
        width=1000,
        height=1000,
        num_levels=2,
        downsample_factor=2,
        safety_factor=1,
        output_path=destination / "out.ome.tiff",
        temp_dir=scratch,
        disk_usage=free,
    )


def test_shared_volume_combines_peak_scratch_and_staged_output(tmp_path):
    # Each component requires 3.75 MB and fits by itself. Both coexist during write.
    with pytest.raises(PreflightError, match="combined") as error:
        _peak_check(tmp_path, free_temp=6_000_000, free_output=6_000_000)
    assert "7,500,000" in str(error.value)


def test_shared_volume_uses_lower_available_capacity_and_accepts_exact_fit(tmp_path):
    with pytest.raises(PreflightError, match="combined"):
        _peak_check(tmp_path, free_temp=7_500_000, free_output=7_499_999)
    result = _peak_check(tmp_path, free_temp=7_500_000, free_output=7_500_000)
    assert result.pass_


def test_separate_filesystems_budget_components_independently(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "svs_to_ometiff.preflight._filesystem_id",
        lambda path: 1 if path.name == "scratch" else 2,
    )
    assert _peak_check(tmp_path, free_temp=3_750_000, free_output=3_750_000).pass_
    with pytest.raises(PreflightError, match="Insufficient output space"):
        _peak_check(tmp_path, free_temp=7_500_000, free_output=3_749_999)


def test_unknown_volume_uses_conservative_combined_check(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "svs_to_ometiff.preflight._filesystem_id",
        lambda path: None if path.name == "scratch" else 2,
    )
    with pytest.raises(PreflightError, match="combined"):
        _peak_check(tmp_path, free_temp=6_000_000, free_output=6_000_000)


def test_output_at_volume_root_queries_root_not_current_directory(tmp_path):
    queried = []

    def free(path):
        queried.append(Path(path).resolve())
        return (20_000_000, 0, 20_000_000)

    root = Path(tmp_path.anchor)
    check_preflight(
        width=10,
        height=10,
        num_levels=1,
        downsample_factor=2,
        safety_factor=1,
        output_path=root / "out.ome.tiff",
        temp_dir=tmp_path,
        disk_usage=free,
    )
    assert root in queried
