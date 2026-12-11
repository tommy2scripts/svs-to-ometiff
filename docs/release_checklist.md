# Release Checklist

This checklist defines the required pre-release steps for verifying and packaging new versions of the `svs-to-ometiff` whole-slide converter utility. Follow these steps sequentially before tagging a release or deploying updates to production pipelines.

> [!WARNING]
> **Non-Diagnostic Disclaimer**
> This utility is designed for research use only. Never release a package that implies clinical or diagnostic utility. Ensure that all command interfaces and documentation carry prominent research-use disclaimers.

---

## 1. Local Environment Setup

Activate the standard development environment and clean up previous temporary builds:

```powershell
# Activate local virtual environment
.\.venv\Scripts\Activate.ps1

# Upgrade essential dev tooling
python -m pip install --upgrade pip setuptools
python -m pip install -e ".[dev]"
```

---

## 2. Code Quality & Formatting Audits

Verify that all source code complies with styling standards. The repository must be completely clean under Ruff static analysis:

```powershell
# Run Ruff linting and style checking
python -m ruff check src/ tests/

# Expected output: "All checks passed!"
```

---

## 3. Automated Test Suite Execution

Run the complete suite of 250+ automated unit and integration tests. No failures are acceptable:

```powershell
# Run full test suite with no cache provider and specific base directory
python -m pytest --basetemp=temp_pytest -p no:cacheprovider -v

# Require exit code 0; review and record any skipped tests.
```

---

## 4. Manual CLI Verification Checks

Verify all core CLI operations using a known valid test slide:

### 1. SVS Metadata Inspection
```powershell
svs-to-ometiff-inspect test_slide.svs
# Confirm: Compression is 33007 and Convertible is reported as "yes"
```

### 2. Disk Space Preflight Estimation
```powershell
svs-to-ometiff test_slide.svs test_slide.ome.tiff --preflight-only --temp-dir local_tmp
# Confirm: Displays correct size estimations and pass status without creating output file
```

### 3. Pyramidal Conversion
```powershell
svs-to-ometiff test_slide.svs test_slide.ome.tiff --temp-dir local_tmp --edge-mode crop
# Confirm: Conversion completes with standard progress metrics
```

### 4. Structural, Source Metadata & Tile Decode Checks
```powershell
svs-to-ometiff-verify test_slide.ome.tiff --source test_slide.svs --min-levels 6 --deep --html qc_report.html
# Confirm: verify command returns exit code 0, output passes all structural checks, and 'qc_report.html' is successfully written to disk.
```

---

## 5. Downstream Scope

- Open and zoom the output at overview and tissue detail in the intended viewer.
  Record the reader version, slide type, and whether a transform was saved.
- State explicitly in release notes: deep decoding confirms readability, not
  source RGB equality. Record whether the legacy full-range default or explicit
  Leica profile was used. Neither applies a source ICC profile. For the latter
  profile, repeat the [native-reference RGB comparison](leica-yuyv-validation.md)
  before extending the claim to another acquisition.
- Do not claim H&E-to-Xenium registration accuracy without independent paired
  landmark checks. Keep restricted validation slides and crops out of the repo.

---

## 6. Standalone Web GUI Verification

Manually launch the local web interface and verify basic interactive capabilities:

```powershell
# Launch GUI
svs-to-ometiff-gui
```

- Open `http://127.0.0.1:8765` in a browser.
- Verify that a file path can be successfully input.
- Confirm metadata reads correctly on screen.
- Run a single-file test conversion and verify that the progress bar updates smoothly.

---

## 7. Package Compilation and Distribution Verification

Verify that the project packages correctly and contains all necessary files:

```powershell
# Use a clean checkout and a fresh artifact directory.
python -m build --outdir release-dist
python -m twine check release-dist/*

# Expected output: "Checking dist\...: Passed"
```

---

## 8. Version Tagging & Git Flow

After all checks pass, update both `pyproject.toml` and
`src/svs_to_ometiff/__init__.py` to the same unused version and update
`CHANGELOG.md`. Verify the version against existing Git tags and PyPI before
tagging the reviewed commit.

Pushing a `v*` tag starts the CI publication path. Tag only when publication
is authorized. Do not also dispatch the manual Release workflow for the same
tag. The manual workflow tests and builds the exact commit resolved during
validation; it is not a replacement for the normal Linux and Windows checks.
If publication fails, inspect the job and check PyPI and GitHub Releases
separately before choosing a recovery action; a failed publish must not be
mistaken for an existing version or a successful release.
