"""Exercise recovery through a wheel installed into a separate Windows environment.

Run this script with the installed Python and pass a synthetic compression-33007
SVS (64x48 or larger; use tests.helpers.write_synthetic_33007_svs to generate it).
"""
import hashlib
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


FAULTS = """
import os
from pathlib import Path
import time
import webbrowser
from svs_to_ometiff_gui import verified_output as pub

webbrowser.open = lambda *args, **kwargs: False
case = os.getenv('SVS_TEST_CASE', '')

def stop():
    marker = Path('at-fault')
    if marker.exists():
        return
    marker.write_text(str(os.getpid()))
    if os.getenv('SVS_TEST_HOLD') == '1':
        deadline = time.monotonic() + 45
        while not Path('release-fault').exists() and time.monotonic() < deadline:
            time.sleep(.03)
    os._exit(93)

if case in ('convert', 'verify', 'hash'):
    attr = {'convert': 'convert', 'verify': 'verify_ometiff', 'hash': '_sha256'}[case]
    original = getattr(pub, attr)

    def intercepted(*args, **kwargs):
        if kwargs.get('cancellable', True):
            stop()
        return original(*args, **kwargs)

    setattr(pub, attr, intercepted)

if case in ('between', 'after', 'corrupt'):
    original = pub._publish_no_clobber

    def intercepted(source, target):
        is_tiff = target.name.endswith('.ome.tiff')
        if is_tiff and case == 'between':
            stop()
        original(source, target)
        if is_tiff and case in ('after', 'corrupt'):
            if case == 'corrupt' and not Path('at-fault').exists():
                with target.open('r+b') as stream:
                    stream.write(b'bad!')
            stop()

    pub._publish_no_clobber = intercepted
"""


def loopback_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def launch(folder, env, tag):
    with (folder / f"{tag}.log").open("wb") as log:
        return subprocess.Popen(
            [sys.executable, "-m", "svs_to_ometiff_gui"], cwd=folder, env=env,
            stdout=log, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )


def wait_for(probe, seconds=30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            result = probe()
            if result:
                return result
        except (OSError, URLError, sqlite3.Error):
            pass
        time.sleep(.10)
    raise AssertionError("Timed out waiting for the package to reach the expected state")


def stop_process(proc):
    if proc.poll() is None:
        if os.name == "nt":
            # Kill only the process tree started by this test, including its manager.
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, check=False)
        if proc.poll() is None:
            proc.kill()
    proc.wait(timeout=15)


def test_case(base, source, case, restart):
    folder = base / f"{case}-{'restart' if restart else 'worker'}"
    folder.mkdir()
    port = loopback_port()
    endpoint = f"http://127.0.0.1:{port}"
    env = {**os.environ, "PYTHONPATH": str(base), "SVS_GUI_HOST": "127.0.0.1",
           "SVS_GUI_PORT": str(port), "SVS_TEST_CASE": case, "SVS_TEST_HOLD": str(int(restart))}
    output = folder / "first.ome.tiff"
    receipt = output.with_name(output.name + ".verification.json")
    marker = folder / "at-fault"
    release = folder / "release-fault"
    proc = launch(folder, env, "first")
    duplicate = None

    def http(path, body=None):
        payload = json.dumps(body).encode() if body is not None else None
        ask = Request(endpoint + path, data=payload, headers={"Content-Type": "application/json"})
        with urlopen(ask, timeout=3) as response:
            return response.read().decode()

    def convert(out):
        return json.loads(http("/convert", {
            "input_path": str(source), "output_path": str(out), "tile_size": 16,
            "num_levels": 3, "color_profile": "leica-12.4.7-yuyv",
        }))["request_id"]

    def state(job, expected):
        with sqlite3.connect(folder / "jobs.sqlite3", timeout=.1) as db:
            return db.execute("SELECT status FROM jobs WHERE id=?", (job,)).fetchone() == (expected,)

    def assert_output(out, own_job):
        sidecar = out.with_name(out.name + ".verification.json")
        doc = json.loads(sidecar.read_text(encoding="utf-8"))
        assert doc["job_id"] == own_job and doc["verification"]["pass"]
        assert doc["output_name"] == out.name
        assert doc["output_sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()

    try:
        wait_for(lambda: http("/health"))
        if case == "convert" and not restart:
            for suffix in (".ome.tiff", ".ome.tiff.verification.json"):
                target = folder / "collision.ome.tiff"
                existing = folder / f"collision{suffix}"
                existing.write_bytes(b"do not overwrite")
                collision = convert(target)
                wait_for(lambda: state(collision, "error"))
                assert existing.read_bytes() == b"do not overwrite"
                assert not marker.exists()
                existing.unlink()
        job = convert(output)
        wait_for(marker.exists)
        if restart:
            try:
                convert(folder / "unwanted.ome.tiff")
            except HTTPError as error:
                assert error.code == 409
            else:
                raise AssertionError("Concurrent job was accepted")
            duplicate = launch(folder, env, "duplicate")
            assert duplicate.wait(timeout=15) != 0
            assert "still owns this job history" in (folder / "duplicate.log").read_text(encoding="utf-8")
            stop_process(proc)
            release.touch()
            env["SVS_TEST_CASE"] = ""
            # The old worker lease can briefly survive the terminated server.
            for attempt in range(20):
                proc = launch(folder, env, f"restarted-{attempt}")
                try:
                    if proc.wait(timeout=.30) != 0:
                        time.sleep(.15)
                        continue
                except subprocess.TimeoutExpired:
                    wait_for(lambda: http("/health") if proc.poll() is None else False, seconds=12)
                    break
            else:
                raise AssertionError("App failed to restart")
        status = "completed" if case == "after" else "error"
        wait_for(lambda: state(job, status))
        event = "complete" if status == "completed" else "error"
        assert f"event: {event}\n" in http(f"/progress/{job}")
        if case == "after":
            assert_output(output, job)
        elif case == "corrupt":
            assert output.read_bytes().startswith(b"bad!") and receipt.exists()
        else:
            assert not output.exists() and not receipt.exists()
        assert not list(folder.glob(".svs-gui-stage-*"))
        retry = output if not output.exists() else folder / "retry.ome.tiff"
        new_job = convert(retry)
        wait_for(lambda: state(new_job, "completed"))
        assert_output(retry, new_job)
        if restart:
            stop_process(proc)
            proc = launch(folder, env, "second-restart")
            wait_for(lambda: http("/health"))
            assert state(job, status) and state(new_job, "completed")
        print(f"PASS {case}: {'server restart' if restart else 'live server / dead worker'}; retry verified", flush=True)
    finally:
        release.touch()
        if duplicate is not None:
            stop_process(duplicate)
        stop_process(proc)


def main():
    from svs_to_ometiff_gui import verified_output

    path = Path(verified_output.__file__).resolve()
    assert "site-packages" in path.parts, f"Not testing an installed wheel: {path}"
    source = Path(sys.argv[1]).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="svs-wheel-recovery-", ignore_cleanup_errors=True) as tmp:
        base = Path(tmp)
        (base / "sitecustomize.py").write_text(FAULTS, encoding="utf-8")
        for case in ("convert", "verify", "hash", "between", "after", "corrupt"):
            test_case(base, source, case, restart=False)
        for case in ("convert", "verify", "hash", "between", "after", "corrupt"):
            test_case(base, source, case, restart=True)


if __name__ == "__main__":
    main()
