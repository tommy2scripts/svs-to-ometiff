# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.7.1] - Pending release

### Added
- Standalone offline, level-0 RGB region comparison against native vendor exports.
  Document which Drylab and Leica checks apply to the decoder versus the final TIFF.
- Offline OME 2016-06 schema and end-to-end synthetic slide acceptance tests.
- De-identified Drylab slide validation case study and evidence figures.
- Verify staged single-slide GUI conversions before saving a local TIFF and
  its checksum receipt. Allow explicit Leica YUYV selection for verified inputs.

### Fixed
- Reconnecting and simultaneous GUI listeners receive the same terminal conversion status.
- Windows folder opening uses the completed job's saved destination.
- A staging cleanup failure no longer marks an otherwise verified output as failed.
- Rebuild the worker pool if it breaks while idle before accepting another job.
- Single-file and batch routes refuse to overwrite an existing destination
  unless explicitly requested. The final file is published without a race
  between checking and claiming its destination.
- Emit the OME 2016-06 micrometre unit for physical pixel sizes.
- Reject non-top-left storage orientation instead of silently changing slide
  geometry. Report when a source ICC profile is present and not applied.
- Verify actual pyramid SubIFDs and stream tiles across every level in deep
  mode, including the full-resolution image.
- Budget concurrent scratch and staged TIFF storage together when they use the
  same filesystem, or when separate volume identity cannot be established.

### Changed
- Distinguish published PyPI and unreleased development quickstarts.
- Add native Windows unit tests and a built-wheel entry-point smoke job to CI.
- Document the limits of color, alignment, and historical validation; surface
  manual release failures instead of skipping them.

## [0.7.0] - 2026-05-15

### Added
- **JPEG/JPEG 2000 compression support**: `--compression jpeg` and `--compression jpeg2000` CLI options with runtime codec availability detection via `imagecodecs`. JPEG 2000 provides lossless compression; JPEG is lossy with configurable quality via `--compression-args`.
- **ConvertConfig serialization**: `to_dict()` and `from_dict()` methods on the frozen dataclass for API integration, job queue replay, and persistence. Round-trip safe with automatic validation.
- **Graceful shutdown signal handling**: SIGINT (Ctrl+C) and SIGTERM handlers for clean worker termination, temp file cleanup, and in-flight conversion cancellation with checkpoint-based recovery.
- **Large-file integration tests**: `pytest.mark.slow` tests with 2048×2048 and 16384×16384 synthetic SVS fixtures covering tile counts, edge-tile padding, SubIFD validation, memory-path verification, and JPEG 2000 round-trip pixel fidelity.

### Changed
- `_SUPPORTED_COMPRESSION` extended to include `"jpeg"` and `"jpeg2000"`.
- `"none"` → `None` compression normalization moved from CLI into `ConvertConfig.__post_init__` for consistency across all entry points.

## [0.6.1] - 2026-05-14

### Fixed
- Restores package importability after the broken `0.6.0` release by removing
  duplicate `--temp-dir` CLI parameters and stale converter cleanup code.
- Consolidates Windows-safe memmap cleanup into one retrying temp-directory
  lifecycle so cleanup-only failures are reported as warnings after successful
  writes.
- Aligns Python API defaults with CLI and GUI defaults: 1024 tile size, zlib
  compression, six pyramid levels, and crop edge handling.
- Carries GUI cleanup warnings to the browser without marking completed
  conversions as failed.

### Changed
- Verifier output now reports SubIFD count, tile size, and physical pixel size
  / MPP metadata when available, with missing MPP treated as a warning.
- README adds the recommended inspect, convert, verify workflow plus Windows
  local-temp guidance for network-drive workflows.

## [0.6.0] - 2026-05-13
### Added
- Configurable --temp-dir option for CLI and batch modes
- Windows-safe temporary file cleanup
- Import style cleanup (ruff compliance)
- Xenium Explorer wording improvements
- New tests for temp cleanup and batch temp_dir

## [0.5.2] - 2026-05-13

### Fixed
- **Public release docs**: Rewrites the README around the unified CLI, GUI,
  Python API, Docker usage, validation limits, and resource requirements.
- **GUI validation**: Validates GUI conversion settings with the same
  `ConvertConfig` rules used by the CLI before background jobs are queued.
- **Docker hardening**: Uses localhost-only Compose binding, a restricted data
  mount, the correct `SVS_GUI_MAX_JOBS` variable, and a non-root runtime user.
- **Source distribution**: Includes public project files and GUI assets in the
  source archive.

## [0.5.1] - 2026-05-12

### Fixed
- **Unified package release**: Publishes the corrected `svs-to-ometiff`
  package with both the core library/CLI and Flask GUI in one wheel.
- **CI dependencies**: Adds Ruff to the development extra so CI linting works
  from a clean install.
- **Source install docs**: Replaces the stale self-dependency in
  `requirements.txt` with the actual runtime dependencies.
- **GUI defaults**: Aligns fallback conversion defaults with the documented
  `zlib` GUI default.

## [0.5.0] - 2026-05-11

### Fixed
- **GUI conversion call**: Fixed `TypeError` caused by passing keyword arguments
  directly to `convert()`. GUI now constructs a `ConvertConfig` and normalizes
  `"none"` compression to `None` before calling `convert()`.
- **`_close_memmaps`**: Replaced fragile `._mmap` private-attribute access with
  `level.close()`, fixing compatibility across numpy versions.
- **`iter_svs_rgb_tiles` progress**: Prints now go to stderr instead of stdout,
  preventing progress output from corrupting piped data.

### Changed
- **Compression options**: Removed the previously advertised but unsupported
  `jpeg2000` option from the CLI, batch CLI, and GUI compression selector.
  Use `zlib`, `lzw`, `deflate`, or `none`; users who specifically need
  JPEG 2000 should recompress outputs with a dedicated TIFF tool after
  conversion.
- **`estimate_peak_ram_bytes`**: Now actually uses `num_levels` and
  `downsample_factor` parameters to compute a more realistic estimate instead of
  returning a flat 1.2× multiplier.
- **`svs-to-ometiff-inspect`**: Now prints metadata for non-33007 files before
  reporting them as non-convertible, making the tool useful for discovery.

### Added
- **PEP 561 `py.typed` markers**: Both packages are now discoverable by type
  checkers (mypy, pyright).
- **Formal test files**: `tests/test_api.py` (6 tests for public API shape) and
  `tests/test_gui_params.py` (5 tests for parameter normalization and edge
  cases).
- **Packaging**: `CITATION.cff`, `CONTRIBUTING.md`, `SECURITY.md` added.
- **README**: Complete rewrite with validation status, supported/unsupported
  inputs, resource requirements, troubleshooting section, verified output
  example, and separate sections for CLI, API, and GUI usage.

## [0.4.1] - 2026-05-07

### Changed
- **Safe defaults**: Changed default conversion profile to `compression=none`,
  `num_levels=3`, `tile_size=512`, `downsample_factor=2`. This is the
  conservative profile validated on real Aperio AT2/GT450 data.
  Previous defaults were `compression=lzw`, `num_levels=6`.
- CLI `--compression` default now shows `none` (was `lzw`).
- `--compression none` avoids `imagecodecs` dependency at runtime.

### Added
- **`svs-to-ometiff-inspect`**: New CLI command to inspect source SVS metadata
  (compression, dimensions, tile size, MPP) before conversion.
- **`svs-to-ometiff-verify`**: New CLI command to verify output OME-TIFF
  structure (OME compliance, BigTIFF, pyramid levels, RGB shape, dtype).
- **Config validation**: `ConvertConfig` now rejects invalid `tile_size`,
  `num_levels`, `downsample_factor`, and unsupported `compression` values
  at construction time (fail-fast).
- **Release metadata tests**: Version consistency enforced between
  `pyproject.toml`, `__version__`, CLI `--version`, and experimental warning.
- End-to-end CLI smoke test covering inspect -> convert -> verify flow.
- CI now runs `twine check dist/*` on every build.
- `docs/release_checklist.md`: Deterministic release/publish steps.
- `docs/real_file_validation_template.md`: Template for collecting
  real-file validation evidence.

### Fixed
- CLI `--version` and experimental warning now use `__version__` dynamically
  instead of hardcoded strings.

### Notes
- This is still an **alpha/experimental** release. Validated on Aperio
  AT2/GT450 compression 33007 only. Not for diagnostic use.
