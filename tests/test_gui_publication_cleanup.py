"""A locked private staging directory cannot invalidate verified final files."""
import hashlib
import json
import uuid

import pytest

from svs_to_ometiff.config import ConvertConfig
from svs_to_ometiff_gui import verified_output as publication
from svs_to_ometiff_gui.db import JobDB
from tests.helpers import write_synthetic_33007_svs


@pytest.fixture
def job(tmp_path):
    src, dst = tmp_path / "input.svs", tmp_path / "output.ome.tiff"
    write_synthetic_33007_svs(src, width=64, height=48)
    config = ConvertConfig(str(src), str(dst), tile_size=16, num_levels=3)
    db = JobDB(str(tmp_path / "jobs.sqlite3"))
    job_id = str(uuid.uuid4())
    db.create_job(job_id, "single", str(src), str(dst))
    return config, db, job_id, dst, dst.with_name(dst.name + ".verification.json")


def locked(*args):
    raise PermissionError("stage locked by viewer")


@pytest.mark.parametrize("journaled", [True, False])
def test_cleanup_warning_preserves_verified_pair(job, monkeypatch, journaled):
    config, db, job_id, dst, receipt = job
    real_convert = publication.convert

    def convert_with_warning(cfg):
        return {**real_convert(cfg), "cleanup_warning": "scratch cleanup delayed"}

    monkeypatch.setattr(publication, "convert", convert_with_warning)
    monkeypatch.setattr(publication, "_remove_stage", locked)
    result = publication.convert_verified(config, **({"db": db, "job_id": job_id} if journaled else {}))

    digest = hashlib.sha256(dst.read_bytes()).hexdigest()
    data = json.loads(receipt.read_text(encoding="utf-8"))
    assert data["verification"]["pass"] is True
    assert result["output_sha256"] == data["output_sha256"] == digest
    assert result["verification_receipt"] == str(receipt)
    assert "scratch cleanup delayed" in result["cleanup_warning"]
    assert "stage locked by viewer" in result["cleanup_warning"]


def test_cleanup_failure_does_not_mask_conversion_error(job, monkeypatch):
    config, db, job_id, dst, receipt = job

    def fail(*args):
        raise ValueError("source conversion failed")

    monkeypatch.setattr(publication, "convert", fail)
    monkeypatch.setattr(publication, "_remove_stage", locked)
    with pytest.raises(ValueError, match="source conversion failed"):
        publication.convert_verified(config, db=db, job_id=job_id)
    assert not dst.exists() and not receipt.exists()


@pytest.mark.parametrize("corrupt", [False, True])
def test_recovery_cleanup_cannot_change_verified_disposition(job, monkeypatch, corrupt):
    config, db, job_id, dst, receipt = job
    monkeypatch.setattr(publication, "_remove_stage", lambda *args: None)
    original = publication.convert_verified(config, db=db, job_id=job_id)
    if corrupt:
        with dst.open("r+b") as stream:
            stream.write(b"changed")
    expected = dst.read_bytes(), receipt.read_bytes()
    monkeypatch.setattr(publication, "_remove_stage", locked)
    recovered = publication.reconcile_publication(db, db.get_job(job_id))
    if corrupt:
        assert recovered is None
    else:
        assert recovered["output_sha256"] == original["output_sha256"]
        assert recovered["verification_receipt"] == str(receipt)
        assert "stage locked by viewer" in recovered["cleanup_warning"]
    assert (dst.read_bytes(), receipt.read_bytes()) == expected
