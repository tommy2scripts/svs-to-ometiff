from concurrent.futures import Future
from concurrent.futures.process import BrokenProcessPool
from unittest.mock import MagicMock

from svs_to_ometiff_gui.models import ConversionJob
from svs_to_ometiff_gui.services import ConversionService


def test_next_job_replaces_idle_broken_pool_before_worker_accepts_it(tmp_path, monkeypatch):
    service = ConversionService(db_path=str(tmp_path / "jobs.sqlite3"))
    broken = MagicMock()
    broken.submit.side_effect = BrokenProcessPool("worker exited when idle")
    fresh = MagicMock()
    fresh.submit.return_value = Future()
    service._executor = broken
    service._manager = object()
    monkeypatch.setattr("svs_to_ometiff_gui.services.ProcessPoolExecutor", lambda **kwargs: fresh)
    job = ConversionJob(input_path="synthetic.svs", output_path=str(tmp_path / "test.ome.tiff"))

    request_id = service.start_conversion(job)

    broken.submit.assert_called_once()
    broken.shutdown.assert_called_once()
    fresh.submit.assert_called_once()
    assert fresh.submit.call_args.args[1] == request_id
    assert len(service.db.get_recent_jobs()) == 1
