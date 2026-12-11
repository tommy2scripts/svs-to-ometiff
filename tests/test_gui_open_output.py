import subprocess
import sys

import pytest

from svs_to_ometiff_gui import serve
from svs_to_ometiff_gui.services import ConversionService


@pytest.mark.parametrize("kind", ["single", "batch"])
def test_open_folder_uses_the_persisted_completed_job(tmp_path, monkeypatch, kind):
    service = ConversionService(db_path=str(tmp_path / "jobs.sqlite3"))
    monkeypatch.setitem(serve.app.config, "CONVERSION_SERVICE", service)
    folder = tmp_path / "results with spaces"
    folder.mkdir()
    destination = folder / "volume.ome.tiff" if kind == "single" else folder
    job = service.create_job(kind, "source.svs", str(destination))
    service.db.mark_job_completed(job)
    calls = []
    monkeypatch.setattr(serve.subprocess, "run", lambda args, **kwargs: calls.append((args, kwargs))
                        or subprocess.CompletedProcess(args, 0))

    reply = serve.app.test_client().post("/open_folder", json={"request_id": job})
    assert reply.status_code == 200
    assert calls[0][0] == {
        "win32": ["explorer", str(folder)],
        "darwin": ["open", "--", str(folder)],
    }.get(sys.platform, ["xdg-open", "--", str(folder)])


def test_open_folder_for_failed_job_does_not_launch_file_manager(tmp_path, monkeypatch):
    service = ConversionService(db_path=str(tmp_path / "jobs.sqlite3"))
    monkeypatch.setitem(serve.app.config, "CONVERSION_SERVICE", service)
    job = service.create_job("single", "source.svs", str(tmp_path / "volume.ome.tiff"))
    service.db.mark_job_error(job, "Interrupted")

    def unexpected(*args, **kwargs):
        pytest.fail("File manager must not start for a failed job")

    monkeypatch.setattr(serve.subprocess, "run", unexpected)
    assert serve.app.test_client().post("/open_folder", json={"request_id": job}).status_code == 409
