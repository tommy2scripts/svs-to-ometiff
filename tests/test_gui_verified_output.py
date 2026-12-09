import hashlib
import json
from pathlib import Path

import pytest

from svs_to_ometiff.converter import _shutdown_event
from svs_to_ometiff.yuyv_decoder import LEICA_COLOR_PROFILE
from svs_to_ometiff_gui.models import ConversionJob
from tests.helpers import write_synthetic_33007_svs


def paths(tmp_path):
    source = tmp_path / "synthetic.svs"
    write_synthetic_33007_svs(source, width=64, height=48)
    output = tmp_path / "verified.ome.tiff"
    receipt = output.with_name(output.name + ".verification.json")
    return source, output, receipt


def convert_gui(source, output):
    from svs_to_ometiff_gui.verified_output import convert_verified

    job = ConversionJob(str(source), str(output), tile_size=16, num_levels=3, color_profile=LEICA_COLOR_PROFILE)
    return convert_verified(job.to_convert_config())


def test_gui_profile_and_verified_output(tmp_path):
    source, output, receipt = paths(tmp_path)
    result = convert_gui(source, output)
    actual = json.loads(receipt.read_text(encoding="utf-8"))
    assert actual["color_profile"] == LEICA_COLOR_PROFILE
    assert len(actual["verification"]["levels"]) == 3
    assert actual["verification"]["verification_mode"] == "full_tile_decode"
    assert actual["output_sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
    assert Path(result["verification_receipt"]) == receipt


@pytest.mark.parametrize("failure", ["verify", "cancel", "disk"])
def test_failed_single_job_does_not_publish(tmp_path, monkeypatch, failure):
    from svs_to_ometiff_gui import verified_output

    source, output, receipt = paths(tmp_path)
    if failure == "verify":
        monkeypatch.setattr(verified_output, "verify_ometiff", lambda *a, **k: {"pass": False})
    elif failure == "cancel":
        def cancel(*args, **kwargs):
            _shutdown_event.set()
            return {"pass": True}
        monkeypatch.setattr(verified_output, "verify_ometiff", cancel)
    else:
        def low_disk(**kwargs):
            raise ValueError("Insufficient space")
        monkeypatch.setattr(verified_output, "check_preflight", low_disk)
    try:
        with pytest.raises((ValueError, RuntimeError)):
            convert_gui(source, output)
        assert not output.exists() and not receipt.exists()
    finally:
        if failure == "cancel":
            _shutdown_event.clear()


def test_does_not_clobber_existing_output(tmp_path):
    source, output, receipt = paths(tmp_path)
    output.write_bytes(b"existing")
    with pytest.raises((FileExistsError, ValueError)):
        convert_gui(source, output)
    assert output.read_bytes() == b"existing"
    assert not receipt.exists()

def test_receipt_collision_is_not_overwritten(tmp_path):
    source, output, receipt = paths(tmp_path)
    receipt.write_text("existing", encoding="utf-8")
    with pytest.raises(FileExistsError):
        convert_gui(source, output)
    assert receipt.read_text(encoding="utf-8") == "existing"
    assert not output.exists()


def test_gui_route_accepts_explicit_profile_without_changing_default(tmp_path):
    from svs_to_ometiff_gui.serve import _build_conversion_job

    source, output, _ = paths(tmp_path)
    kwargs = {"input_path": str(source), "output_path": str(output)}
    assert _build_conversion_job({}, **kwargs).color_profile == "legacy-full-range"
    assert _build_conversion_job({"color_profile": LEICA_COLOR_PROFILE}, **kwargs).color_profile == LEICA_COLOR_PROFILE
    with pytest.raises(ValueError, match="Unknown YUYV color profile"):
        _build_conversion_job({"color_profile": "auto"}, **kwargs)

@pytest.mark.parametrize("field", ["levels", "tile_width"])
def test_readable_but_different_settings_are_not_published(tmp_path, monkeypatch, field):
    from svs_to_ometiff_gui import verified_output

    source, output, receipt = paths(tmp_path)
    verify = verified_output.verify_ometiff
    def verify_different(*args, **kwargs):
        report = verify(*args, **kwargs)
        assert report["pass"]
        if field == "levels":
            report["levels"][1] = (25, 32, 3)
        else:
            report[field] = 32
        return report
    monkeypatch.setattr(verified_output, "verify_ometiff", verify_different)
    with pytest.raises(ValueError, match="did not pass verification"):
        convert_gui(source, output)
    assert not output.exists() and not receipt.exists()
def test_batch_refuses_single_slide_color_profile():
    from svs_to_ometiff_gui.serve import app

    with app.test_client() as client:
        response = client.post("/convert/batch", json={"inputs": ["unused.svs"], "color_profile": LEICA_COLOR_PROFILE})
    assert response.status_code == 400
    assert "only supports the legacy" in response.get_json()["error"]
