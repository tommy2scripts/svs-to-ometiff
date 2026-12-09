import hashlib

import pytest

from svs_to_ometiff.config import ConvertConfig
from svs_to_ometiff.yuyv_decoder import LEICA_COLOR_PROFILE
from svs_to_ometiff_gui import verified_output as publication
from svs_to_ometiff_gui.db import JobDB
from svs_to_ometiff_gui.services import ConversionService
from tests.helpers import write_synthetic_33007_svs


class ForcedExit(BaseException):
    pass


@pytest.mark.parametrize("point", ["convert", "verify", "hash", "between", "after", "corrupt", "foreign"])
def test_recover_interrupted_single(tmp_path, monkeypatch, point):
    source = tmp_path / "input.svs"
    write_synthetic_33007_svs(source, width=64, height=48)
    output = tmp_path / "final.ome.tiff"
    receipt = output.with_name(output.name + ".verification.json")
    db_path = str(tmp_path / "jobs.sqlite3")
    db = JobDB(db_path)
    job_id = "4856bf3b-91f9-4768-ac3b-88186758f431"
    db.create_job(job_id, "single", str(source), str(output))
    unrelated = tmp_path / "unrelated.tiff"
    unrelated.write_bytes(b"must keep")

    def stop(*args, **kwargs):
        raise ForcedExit

    original = publication._publish_no_clobber

    def publish(src, target):
        if target == output and point in {"between", "foreign"}:
            if point == "foreign":
                saved = tmp_path / "remember-original-receipt"
                receipt.rename(saved)
                receipt.write_bytes(b"unrelated receipt")
            raise ForcedExit
        original(src, target)
        if target == output and point in {"after", "corrupt"}:
            if point == "corrupt":
                with output.open("r+b") as stream:
                    stream.write(b"broken")
            raise ForcedExit

    with monkeypatch.context() as mp:
        if point in {"convert", "verify", "hash"}:
            mp.setattr(publication, {"convert": "convert", "verify": "verify_ometiff", "hash": "_sha256"}[point], stop)
        else:
            mp.setattr(publication, "_publish_no_clobber", publish)
        with pytest.raises(ForcedExit):
            publication.convert_verified(
                ConvertConfig(str(source), str(output), tile_size=16, num_levels=3, color_profile=LEICA_COLOR_PROFILE),
                db=db, job_id=job_id,
            )

    original_hash = hashlib.sha256(output.read_bytes()).hexdigest() if output.exists() else None
    for _ in range(2):
        service = ConversionService(db_path=db_path)
        service.recover_interrupted()
        row = service.db.get_job(job_id)
        assert row["status"] == ("completed" if point == "after" else "error")
        assert not service.is_active
    assert unrelated.read_bytes() == b"must keep"
    assert not list(tmp_path.glob(".svs-gui-stage-*"))
    if point in {"after", "corrupt"}:
        assert hashlib.sha256(output.read_bytes()).hexdigest() == original_hash
        assert receipt.is_file()
    else:
        assert not output.exists()
        if point == "foreign":
            assert receipt.read_bytes() == b"unrelated receipt"
        else:
            assert not receipt.exists()
