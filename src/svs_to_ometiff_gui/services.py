"""Conversion service — business logic extracted from Flask routes.

This module owns the background conversion threads, progress queues,
and path resolution logic. Flask routes delegate to this service.
"""

import logging
import re
import signal
import threading
import time
import uuid
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from multiprocessing import Manager
from pathlib import Path
from queue import Empty
from typing import Optional

from svs_to_ometiff.batch_plan import (
    find_duplicate_output_paths,
    output_path_for_input,
)
from svs_to_ometiff.converter import convert
from svs_to_ometiff.inspect import inspect_svs

from svs_to_ometiff_gui.config import Config
from svs_to_ometiff_gui.db import JobDB, LeaseBusy, process_lease
from svs_to_ometiff_gui.models import ConversionJob
from svs_to_ometiff_gui.progress import ProgressStream

# ---------------------------------------------------------------------------
# Progress estimation
# ---------------------------------------------------------------------------

_TILE_ROW_RE = re.compile(r"Tile row\s+(\d+)\s+of\s+(\d+)", re.IGNORECASE)


def estimate_percent(message: str) -> Optional[float]:
    """Parse a legacy converter progress message and return an estimated percent."""
    msg = message.strip()

    # Tile row progress → 10-60%
    m = _TILE_ROW_RE.search(msg)
    if m:
        current, total = int(m.group(1)), int(m.group(2))
        if total > 0:
            frac = current / total
            return round(10 + frac * 50, 1)

    low = msg.lower()
    if "reading" in low or "metadata" in low or "opening" in low:
        return 5.0
    if "building" in low and "pyramid" in low:
        return 62.0
    if "level" in low and "memmap" in low:
        return 70.0
    if "pyramid built" in low:
        return 82.0
    if "writing" in low and "ome" in low.replace("-", ""):
        return 86.0
    if message.lower().startswith("  level"):
        return 92.0
    if "done in" in low:
        return 100.0

    return None


def build_progress_event(message: str, **fields) -> dict:
    """Build a GUI progress event from structured converter callback fields.

    Structured fields are the primary progress seam. Human-readable message
    parsing is retained only as a legacy Adapter when no explicit percent is
    provided by the converter.
    """
    event: dict = {"message": message}
    event.update(fields)
    if event.get("percent") is None:
        percent = estimate_percent(message)
        if percent is not None:
            event["percent"] = percent
        else:
            event.pop("percent", None)
    return event


def resolve_path(path: str) -> Optional[str]:
    """If path is a bare filename, search common directories for it."""
    if not path:
        return None
    p = Path(path)
    if p.is_file():
        return str(p)
    if "/" not in path and "\\" not in path:
        home = Path.home()
        candidates = [
            home / "Downloads" / path,
            home / "Desktop" / path,
            Path.cwd() / path,
        ]
        for c in candidates:
            if c.is_file():
                return str(c)
    return None


def batch_output_path(input_path: str, output_dir: str) -> str:
    """Return the GUI batch destination path for one input slide."""
    return output_path_for_input(input_path, output_dir)


def find_duplicate_batch_outputs(
    inputs: list[str],
    output_dir: str,
) -> dict[str, list[str]]:
    """Return destination paths that would be written by multiple inputs."""
    return find_duplicate_output_paths(inputs, output_dir)


def format_duplicate_batch_outputs(duplicates: dict[str, list[str]]) -> str:
    """Build a compact user-facing error for colliding batch outputs."""
    lines = ["Batch output path collision detected."]
    for out_path, input_paths in duplicates.items():
        lines.append(f"{out_path}:")
        for input_path in input_paths:
            lines.append(f"  - {input_path}")
    lines.append("Use distinct filenames or split the batch to avoid overwriting outputs.")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Worker Functions (Must be top-level for multiprocessing)
# ---------------------------------------------------------------------------

def _install_worker_signal_handlers() -> None:
    """Install signal handlers in worker processes for graceful cancellation.

    Sets a module-level threading.Event in ``svs_to_ometiff.converter`` so
    the conversion pipeline can check for cancellation between stages.
    """
    from svs_to_ometiff.converter import _shutdown_event as _converter_shutdown_event

    def _handle_worker_shutdown(signum, frame):
        _converter_shutdown_event.set()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, _handle_worker_shutdown)
        except (ValueError, OSError):
            pass


def _run_single_conversion_worker(request_id: str, kwargs: dict, m_queue, db_path=None):
    """Run conversion in an isolated process."""
    _install_worker_signal_handlers()

    def progress_callback(message: str, **cb_kwargs):
        if cb_kwargs.get("phase") == "complete":
            message = "Staged TIFF written; verification pending."
        event = build_progress_event(message, **cb_kwargs)
        if event.get("percent") is not None:
            event["percent"] = min(float(event["percent"]), 96.0)
        m_queue.put((request_id, "progress", event))

    from contextlib import nullcontext

    from svs_to_ometiff.config import ConvertConfig
    from svs_to_ometiff_gui.verified_output import convert_verified

    try:
        options = {**kwargs, "progress_logger": progress_callback}
        options["input_svs"] = options.pop("config_or_input_svs")
        with process_lease(db_path, "worker") if db_path else nullcontext():
            db = JobDB(db_path) if db_path else None
            if db is not None:
                row = db.get_job(request_id)
                if row is None or row["status"] not in {"pending", "running"}:
                    return
                result = convert_verified(ConvertConfig(**options), db=db, job_id=request_id)
            else:
                result = convert_verified(ConvertConfig(**options))
        complete_data = {
            "output_sha256": result["output_sha256"],
            "verification_receipt": result["verification_receipt"],
        }
        cleanup_warning = result.get("cleanup_warning")
        if cleanup_warning:
            complete_data["cleanup_warning"] = cleanup_warning
        m_queue.put((request_id, "complete", complete_data))
    except Exception as exc:  # noqa: BLE001
        logging.exception("Single conversion worker failed")
        m_queue.put((request_id, "error", {"error": str(exc)}))


def _run_batch_conversion_worker(request_id: str, inputs: list[str], output_dir: str, job_template_dict: dict, m_queue):
    """Run batch conversion in an isolated process."""
    _install_worker_signal_handlers()
    total_files = len(inputs)
    compression = job_template_dict.get("compression")
    if compression == "none":
        compression = None

    try:
        duplicates = find_duplicate_batch_outputs(inputs, output_dir)
        if duplicates:
            raise ValueError(format_duplicate_batch_outputs(duplicates))

        for idx, input_path in enumerate(inputs):
            filename = Path(input_path).name
            output_path = batch_output_path(input_path, output_dir)

            m_queue.put((request_id, "progress", {
                "message": f"Starting {filename}...",
                "file": filename,
                "file_idx": idx,
                "total_files": total_files,
                "percent": 0,
                "overall_percent": (idx * 100) / total_files,
                "phase": "starting_file",
            }))

            def progress_callback(message: str, current_file=filename, i=idx, **cb_kwargs):
                event = build_progress_event(
                    message,
                    file=current_file,
                    file_idx=i,
                    total_files=total_files,
                    **cb_kwargs,
                )
                percent = event.get("percent")
                if percent is not None:
                    event["overall_percent"] = ((i * 100) + percent) / total_files
                else:
                    event["overall_percent"] = (i * 100) / total_files
                m_queue.put((request_id, "progress", event))

            result = convert(
                config_or_input_svs=input_path,
                output_ometiff=output_path,
                tile_size=job_template_dict.get("tile_size", 1024),
                compression=compression,
                num_levels=job_template_dict.get("num_levels", 6),
                downsample_factor=job_template_dict.get("downsample_factor", 2),
                edge_mode=job_template_dict.get("edge_mode", "crop"),
                temp_dir=job_template_dict.get("temp_dir"),
                compressionargs=job_template_dict.get("compressionargs"),
                progress_logger=progress_callback,
            )
            cleanup_warning = result.get("cleanup_warning")
            if cleanup_warning:
                m_queue.put((request_id, "progress", {
                    "message": f"Completed {filename}, but temporary cleanup failed: {cleanup_warning}",
                    "file": filename,
                    "file_idx": idx,
                    "total_files": total_files,
                    "percent": 100,
                    "overall_percent": ((idx + 1) * 100) / total_files,
                    "phase": "cleanup_warning",
                    "cleanup_warning": cleanup_warning,
                }))

            m_queue.put((request_id, "progress", {
                "message": f"Completed {filename}",
                "file": filename,
                "file_idx": idx,
                "total_files": total_files,
                "percent": 100,
                "overall_percent": ((idx + 1) * 100) / total_files,
                "phase": "completed_file",
            }))

        m_queue.put((request_id, "complete", {}))
    except Exception as exc:  # noqa: BLE001
        logging.exception("Batch conversion worker failed")
        m_queue.put((request_id, "error", {"error": str(exc)}))


# ---------------------------------------------------------------------------
# Service Class
# ---------------------------------------------------------------------------

class JobAlreadyRunning(RuntimeError):
    pass


class ConversionService:
    """Manages conversion jobs, progress queues, and SQLite state."""

    def __init__(self, db_path: str = "jobs.sqlite3"):
        self.config = Config()
        self.db = JobDB(db_path)
        self.progress_streams: dict[str, ProgressStream] = {}
        self.active_jobs = set()
        
        self._executor = None
        self._m_queue = None
        self._manager = None
        self._dispatcher_thread = None
        self._shutdown_event = threading.Event()
        self._start_lock = threading.Lock()
        self._pool_broken = False

    def _ensure_executor(self):
        """Lazily initialize the pool; rebuild a pool after a worker died."""
        if self._pool_broken and self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)
            self._executor = None
        if self._executor is None:
            if self._manager is None:
                self._manager = Manager()
                self._m_queue = self._manager.Queue()
                self._dispatcher_thread = threading.Thread(target=self._dispatch_events, daemon=True)
                self._dispatcher_thread.start()
            self._executor = ProcessPoolExecutor(max_workers=self.config.MAX_CONCURRENT_JOBS)
            self._pool_broken = False

    def _recover_job(self, job: dict) -> tuple[str, dict]:
        from svs_to_ometiff_gui.verified_output import reconcile_publication

        if job["job_type"] == "single":
            try:
                result = reconcile_publication(self.db, job)
                if result:
                    return "complete", {**result, "recovered": True}
            except (OSError, ValueError, KeyError):
                logging.getLogger(__name__).exception("Could not reconcile interrupted publication")
                return "error", {"error": "Interrupted conversion could not be verified. Existing output was preserved."}
        return "error", {"error": "Conversion interrupted before verified completion. Retry with an unused destination if needed."}

    def recover_interrupted(self):
        """Run before the local server listens, with the server lease held."""
        with process_lease(self.db.db_path, "worker"):
            for job in self.db.interrupted_jobs():
                event, data = self._recover_job(job)
                if event == "complete":
                    self.db.mark_job_completed(job["id"])
                else:
                    self.db.mark_job_error(job["id"], data["error"])

    def _watch_future(self, future, request_id: str) -> None:
        def done(completed):
            if completed.cancelled() or self._shutdown_event.is_set():
                return
            error = completed.exception()
            if error is not None:
                if isinstance(error, BrokenProcessPool):
                    self._pool_broken = True
                self._m_queue.put((request_id, "worker_exit", {}))

        future.add_done_callback(done)

    def _dispatch_events(self):
        """Background thread to read from multiprocess queue and write to DB/SSE."""
        while True:
            if self._shutdown_event.is_set():
                break

            try:
                item = self._m_queue.get(timeout=0.5)
            except Empty:
                continue  # timeout, loop back to check shutdown event
            except Exception:
                if self._shutdown_event.is_set():
                    break
                continue

            try:
                request_id, event_type, data = item
                if request_id == "__shutdown__":
                    break

                if request_id not in self.active_jobs:
                    continue
                if event_type == "worker_exit":
                    try:
                        with process_lease(self.db.db_path, "worker"):
                            event_type, data = self._recover_job(self.db.get_job(request_id))
                    except LeaseBusy:
                        event_type, data = "error", {"error": "Conversion worker exited."}
                # Update SQLite
                if event_type == "progress":
                    pct = data.get("percent", 0.0)
                    if "overall_percent" in data:
                        pct = data["overall_percent"]
                    phase = data.get("phase", "")
                    self.db.update_job_progress(request_id, pct, phase)
                elif event_type == "complete":
                    self.db.mark_job_completed(request_id)
                    self.active_jobs.discard(request_id)
                elif event_type == "error":
                    self.db.mark_job_error(request_id, data.get("error", "Unknown error"))
                    self.active_jobs.discard(request_id)

                # Persist terminal state before removing the stream. Existing
                # readers retain their reference; new readers can use SQLite.
                stream = self.progress_streams.get(request_id)
                if stream is not None:
                    stream.publish(event_type, data)
                    if event_type in {"complete", "error"}:
                        self.progress_streams.pop(request_id, None)
            except Exception:
                logging.getLogger(__name__).exception("Failed to dispatch/update job progress")

    @property
    def is_active(self) -> bool:
        return len(self.active_jobs) > 0

    def create_job(self, job_type: str, input_path: str, output_path: str) -> str:
        """Allocate a new request_id, DB row, and progress queue."""
        request_id = str(uuid.uuid4())
        self.db.create_job(request_id, job_type, input_path, output_path)
        self.progress_streams[request_id] = ProgressStream()
        self.active_jobs.add(request_id)
        return request_id

    def _terminate_worker_processes(
        self,
        timeout_seconds: int,
        log: logging.Logger,
    ) -> None:
        """Terminate running ProcessPoolExecutor workers before teardown."""
        if self._executor is None:
            return

        processes = getattr(self._executor, "_processes", None)
        if not isinstance(processes, dict):
            return

        workers = [
            process
            for process in processes.values()
            if process is not None and process.is_alive()
        ]
        if not workers:
            return

        for process in workers:
            process.terminate()

        deadline = time.monotonic() + max(timeout_seconds, 0)
        for process in workers:
            remaining = max(0.0, deadline - time.monotonic())
            process.join(timeout=remaining)

        for process in workers:
            if not process.is_alive():
                continue
            log.warning("Worker process %s did not stop after SIGTERM; killing", process.pid)
            kill = getattr(process, "kill", None)
            if callable(kill):
                kill()
            else:
                process.terminate()
            process.join(timeout=1)

    # ------------------------------------------------------------------
    # Single conversion
    # ------------------------------------------------------------------
    def start_conversion(self, job: ConversionJob) -> str:
        """Create job, spawn process, return request_id."""
        with self._start_lock:
            if self.is_active:
                raise JobAlreadyRunning
            self._ensure_executor()
            job.output_path = str(Path(job.output_path).absolute())
            request_id = self.create_job("single", job.input_path, job.output_path)
            job.request_id = request_id
            self._submit(request_id, _run_single_conversion_worker,
                         request_id, job.to_converter_kwargs(), self._m_queue, self.db.db_path)
            return request_id

    def _submit(self, request_id, worker, *args):
        try:
            try:
                future = self._executor.submit(worker, *args)
            except BrokenProcessPool:
                # A submit-time rejection means this work was not queued.
                # Retry once on a fresh pool, never after a running job fails.
                self._pool_broken = True
                self._ensure_executor()
                future = self._executor.submit(worker, *args)
        except Exception as exc:
            if isinstance(exc, BrokenProcessPool):
                self._pool_broken = True
            self.active_jobs.discard(request_id)
            message = "Could not start conversion worker."
            self.db.mark_job_error(request_id, message)
            stream = self.progress_streams.pop(request_id, None)
            if stream is not None:
                stream.publish("error", {"error": message})
            raise
        self._watch_future(future, request_id)

    # ------------------------------------------------------------------
    # Batch conversion
    # ------------------------------------------------------------------
    def start_batch_conversion(
        self,
        inputs: list[str],
        output_dir: str,
        job_template: ConversionJob,
    ) -> str:
        """Create job, spawn batch process, return request_id."""
        with self._start_lock:
            if self.is_active:
                raise JobAlreadyRunning
            self._ensure_executor()
            request_id = self.create_job("batch", f"{len(inputs)} files", output_dir)
        
            # Submit to process pool
            # Note: We pass a simple dict to the worker because it must be pickleable
            template_dict = {
                "compression": job_template.compression,
                "tile_size": job_template.tile_size,
                "num_levels": job_template.num_levels,
                "downsample_factor": job_template.downsample_factor,
                "edge_mode": job_template.edge_mode,
                "temp_dir": job_template.temp_dir,
                "compressionargs": job_template.compressionargs,
            }
            self._submit(
                request_id,
                _run_batch_conversion_worker,
                request_id,
                inputs,
                output_dir,
                template_dict,
                self._m_queue,
            )
            return request_id

    # ------------------------------------------------------------------
    # Slide inspection
    # ------------------------------------------------------------------
    @staticmethod
    def inspect_slide(path: str) -> dict:
        return inspect_svs(path)

    # ------------------------------------------------------------------
    # Graceful shutdown
    # ------------------------------------------------------------------
    def shutdown(self, timeout_seconds: int = 10) -> None:
        """Gracefully stop all conversions, cancel workers, and release resources."""
        log = logging.getLogger(__name__)
        log.info("ConversionService shutdown initiated (timeout=%ds)", timeout_seconds)

        self._shutdown_event.set()

        # Cancel running futures and terminate worker processes
        if self._executor is not None:
            self._terminate_worker_processes(timeout_seconds, log)
            self._executor.shutdown(wait=False, cancel_futures=True)
            self._executor = None

        # Broadcast shutdown to every listener; no request consumes it.
        shutdown_error = {"error": "Server shutting down - conversion cancelled"}
        for stream in list(self.progress_streams.values()):
            stream.publish("error", shutdown_error)
        self.progress_streams.clear()

        # Unblock the dispatch thread with a sentinel
        if self._m_queue is not None:
            try:
                self._m_queue.put(("__shutdown__", "shutdown", {}), timeout=1)
            except Exception:
                pass

        # Wait for the dispatch thread to finish
        if self._dispatcher_thread is not None and self._dispatcher_thread.is_alive():
            self._dispatcher_thread.join(timeout=timeout_seconds)

        # Tear down the multiprocessing manager
        if self._manager is not None:
            try:
                self._manager.shutdown()
            except Exception:
                pass
            self._manager = None

        self._m_queue = None
        self._dispatcher_thread = None
        self.active_jobs.clear()
        log.info("ConversionService shutdown complete")
