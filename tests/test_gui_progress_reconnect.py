from queue import Queue
from threading import Thread

import pytest

from svs_to_ometiff_gui.serve import app
from svs_to_ometiff_gui.services import ConversionService


@pytest.mark.parametrize("terminal", ["complete", "error"])
def test_reconnected_progress_listener_cannot_lose_terminal_event(tmp_path, monkeypatch, terminal):
    service = ConversionService(db_path=str(tmp_path / "jobs.sqlite3"))
    monkeypatch.setitem(app.config, "CONVERSION_SERVICE", service)
    request_id = service.create_job("single", "source.svs", "output.ome.tiff")
    manager_queue = Queue()
    service._m_queue = manager_queue
    dispatcher = Thread(target=service._dispatch_events, daemon=True)
    dispatcher.start()
    path = f"/progress/{request_id}"
    clients = [app.test_client(), app.test_client()]
    first = second = listener = None
    old_queue = getattr(service, 'progress_queues', {}).get(request_id)

    try:
        manager_queue.put((request_id, "progress", {"message": "Verifying"}))
        first = clients[0].get(path, buffered=False)
        assert b"event: progress" in next(first.response)
        second = clients[1].get(path, buffered=False)
        assert b"event: progress" in next(second.response)

        manager_queue.put((request_id, terminal, {"error": "Interrupted"} if terminal == "error" else {}))
        # The first response reaches terminal state before the reconnect reads it.
        assert b"event: " + terminal.encode() in b"".join(first.response)
        chunks = Queue()
        listener = Thread(target=lambda: chunks.put(b"".join(second.response)), daemon=True)
        listener.start()
        listener.join(timeout=2)
        assert not listener.is_alive(), "The reconnect missed the terminal event"
        assert b"event: " + terminal.encode() in chunks.get_nowait()
        assert b"event: " + terminal.encode() in app.test_client().get(path).data
    finally:
        # Unblock old implementations so a failing assertion doesn't leak the thread.
        if listener is not None and listener.is_alive():
            if old_queue is not None:
                old_queue.put(("error", {"error": "test cleanup"}))
            else:
                service.shutdown(timeout_seconds=1)
            listener.join(timeout=2)
        if first is not None:
            first.close()
        if second is not None and (listener is None or not listener.is_alive()):
            second.close()
        manager_queue.put(("__shutdown__", "shutdown", {}))
        dispatcher.join(timeout=2)



def test_progress_resume_skips_events_already_seen(tmp_path, monkeypatch):
    service = ConversionService(db_path=str(tmp_path / "jobs.sqlite3"))
    monkeypatch.setitem(app.config, "CONVERSION_SERVICE", service)
    request_id = service.create_job("single", "source.svs", "output.ome.tiff")
    stream = service.progress_streams[request_id]
    stream.publish("progress", {"message": "Reading"})
    stream.publish("progress", {"message": "Verifying"})
    stream.publish("complete", {"output_sha256": "example"})
    reply = app.test_client().get(f"/progress/{request_id}", headers={"Last-Event-ID": "1"})
    assert b"Reading" not in reply.data
    assert b"id: 2\nevent: progress" in reply.data
    assert b"id: 3\nevent: complete" in reply.data
