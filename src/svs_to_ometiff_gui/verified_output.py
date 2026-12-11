"""Publish a single local GUI conversion only after verification."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import stat
import uuid
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from svs_to_ometiff import __version__
from svs_to_ometiff.config import ConvertConfig, check_output_policy
from svs_to_ometiff.converter import _shutdown_event, convert
from svs_to_ometiff.preflight import check_preflight
from svs_to_ometiff.pyramid import _next_level_shape
from svs_to_ometiff.tile_reader import read_svs_metadata
from svs_to_ometiff.verify import verify_ometiff

from svs_to_ometiff_gui.db import JobDB


def _check_cancelled() -> None:
    if _shutdown_event.is_set():
        raise RuntimeError("Conversion cancelled before verified output was saved.")


def _sha256(path: Path, *, cancellable: bool = True) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(8 * 1024 * 1024):
            if cancellable:
                _check_cancelled()
            digest.update(block)
    return digest.hexdigest()


def _publish_no_clobber(source: Path, target: Path) -> None:
    if os.name == "nt":
        # Windows rename fails rather than replacing an existing path.
        os.rename(source, target)
    else:
        os.link(source, target)


def _identity(path: Path, *, directory: bool = False) -> tuple[int, int, int]:
    info = path.lstat()
    if getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
        raise ValueError("Unexpected reparse point")
    if not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)):
        raise ValueError("Unexpected file type")
    if not info.st_ino:
        raise ValueError("The destination filesystem does not expose file identity")
    return info.st_dev, info.st_ino, 0 if directory else info.st_size


def _matches(path: Path, expected, *, directory: bool = False) -> bool:
    try:
        return bool(expected) and list(_identity(path, directory=directory)) == list(expected)
    except (OSError, ValueError):
        return False


def _unlink_if_ours(path: Path, identity: tuple[int, int, int]) -> None:
    if _matches(path, identity):
        path.unlink()


def _stage_path(output: Path, job_id: str) -> Path:
    return output.parent / f".svs-gui-stage-{uuid.UUID(job_id).hex}"


def _remove_stage(stage: Path, record: dict) -> None:
    if _matches(stage, record.get("stage"), directory=True):
        shutil.rmtree(stage)


def _cleanup_stage(stage: Path, record: dict) -> str | None:
    """Cleanup is best effort, not part of the verified publication decision."""
    try:
        _remove_stage(stage, record)
    except OSError as exc:
        warning = f"Could not remove temporary staging directory {stage.name}: {exc}"
        logging.getLogger(__name__).warning("%s", warning)
        return warning
    return None


@contextmanager
def _staging(output: Path, db: JobDB | None, job_id: str | None):
    stage = _stage_path(output, job_id if db is not None and job_id is not None else str(uuid.uuid4()))
    stage.mkdir(mode=0o700)
    record = {"stage": _identity(stage, directory=True)}
    try:
        if db is not None and job_id is not None:
            db.record_publication(job_id, record)
        yield stage, record
    except Exception:
        _cleanup_stage(stage, record)
        raise
    else:
        warning = _cleanup_stage(stage, record)
        if warning:
            record["cleanup_warning"] = warning


def reconcile_publication(db: JobDB, job: dict) -> dict | None:
    """Recover only authorized bytes; never remove a final TIFF."""
    record = db.publication(job["id"])
    if not record:
        return None  # Includes old jobs without a journal; do not adopt their files.
    output = Path(job["output_path"])
    receipt = output.with_name(output.name + ".verification.json")
    stage = _stage_path(output, job["id"])
    result = None
    try:
        receipt_matches = (
            _matches(receipt, record.get("receipt"))
            and _sha256(receipt, cancellable=False) == record.get("receipt_sha256")
        )
        if receipt_matches and _matches(output, record.get("output")):
            data = json.loads(receipt.read_text(encoding="utf-8"))
            digest = record["output_sha256"]
            if (
                data.get("job_id") == job["id"]
                and data.get("output_name") == output.name
                and data.get("output_sha256") == digest
                and data.get("output_size_bytes") == record["output"][2]
                and data.get("verification", {}).get("pass") is True
                and _sha256(output, cancellable=False) == digest
                and _matches(output, record["output"])
                and _matches(receipt, record["receipt"])
            ):
                result = {"output_sha256": digest, "verification_receipt": str(receipt)}
        elif receipt_matches and not os.path.lexists(output):
            _unlink_if_ours(receipt, record["receipt"])
    finally:
        warning = _cleanup_stage(stage, record)
    if warning and result is not None:
        result["cleanup_warning"] = warning
    return result


def convert_verified(config: ConvertConfig, *, db: JobDB | None = None, job_id: str | None = None) -> dict:
    """Expose the final TIFF only by no-clobber publication of verified bytes."""
    out = Path(config.output_ometiff).absolute()
    receipt = out.with_name(out.name + ".verification.json")
    check_output_policy(str(out), overwrite=False)
    check_output_policy(str(receipt), overwrite=False)
    _check_cancelled()
    meta = read_svs_metadata(config.input_svs)
    scratch = config.temp_dir or str(out.parent)
    check_preflight(
        width=int(meta["width"]),
        height=int(meta["height"]),
        output_path=out,
        temp_dir=scratch,
        num_levels=config.num_levels,
        downsample_factor=config.downsample_factor,
        safety_factor=1.2,
    )
    with _staging(out, db, job_id) as (stage, record):
        staged = stage / out.name
        pending_receipt = stage / receipt.name
        result = convert(replace(config, output_ometiff=str(staged), temp_dir=config.temp_dir or str(stage), overwrite=False))
        _check_cancelled()
        if config.progress_logger:
            config.progress_logger("Verifying every output tile", phase="verification", percent=96.0)
        report = verify_ometiff(
            str(staged),
            min_levels=config.num_levels,
            expected_tile_size=config.tile_size,
            source_path=config.input_svs,
            deep=True,
        )
        _check_cancelled()
        errors = list(report.get("errors", []))
        h, w = int(meta["height"]), int(meta["width"])
        expected_shapes = []
        for _ in range(config.num_levels):
            expected_shapes.append((h, w, 3))
            h, w = _next_level_shape(h, w, config.downsample_factor, config.edge_mode)
        if [tuple(shape) for shape in report.get("levels", [])] != expected_shapes:
            errors.append("Pyramid geometry differs from the requested settings.")
        if (report.get("tile_width"), report.get("tile_height")) != (config.tile_size, config.tile_size):
            errors.append("Output tile dimensions differ from the requested tile size.")
        if not report.get("pass") or errors:
            raise ValueError("Staged TIFF did not pass verification: " + "; ".join(errors))
        digest = _sha256(staged)
        size = staged.stat().st_size
        receipt_data = {
            "converter_version": __version__,
            "color_profile": config.color_profile,
            "settings": {k: v for k, v in config.to_dict().items() if k not in {"input_svs", "output_ometiff", "temp_dir"}},
            "output_name": out.name,
            "output_size_bytes": size,
            "output_sha256": digest,
            "verification": report,
        }
        if job_id is not None:
            receipt_data["job_id"] = job_id
        with pending_receipt.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(receipt_data, indent=2) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        _check_cancelled()
        # Both targets are on the staging volume. Use a no-clobber
        # move/link, so the TIFF becomes visible with exactly the verified bytes.
        output_identity = _identity(staged)
        receipt_identity = _identity(pending_receipt)
        if db is not None and job_id is not None:
            record.update(
                output=output_identity,
                receipt=receipt_identity,
                output_sha256=digest,
                receipt_sha256=_sha256(pending_receipt),
            )
            db.record_publication(job_id, record)
        _publish_no_clobber(pending_receipt, receipt)
        published = False
        try:
            _check_cancelled()
            _publish_no_clobber(staged, out)
            published = True
            if _identity(out) != output_identity:
                raise RuntimeError("Published TIFF differs from the verified staged file.")
            _check_cancelled()
        except Exception:
            if published:
                _unlink_if_ours(out, output_identity)
            _unlink_if_ours(receipt, receipt_identity)
            raise
    if record.get("cleanup_warning"):
        result["cleanup_warning"] = "; ".join(filter(None, (result.get("cleanup_warning"), record["cleanup_warning"])))
    return {
        **result,
        "output_path": str(out),
        "output_sha256": digest,
        "verification_receipt": str(receipt),
    }
