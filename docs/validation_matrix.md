# Validation Matrix

This document provides a systematic validation matrix for the `svs-to-ometiff` whole-slide conversion tool, outlining supported scanner types, software configurations, test footprints, and downstream workflow integrations.

> [!WARNING]
> **Non-Diagnostic Disclaimer**
> `svs-to-ometiff` is designed and intended for research use only. The pyramidal OME-TIFF outputs and verification workflows have NOT been cleared, validated, or approved for clinical, diagnostic, or therapeutic use in patients. Independent validation must be performed by the user for all downstream analytical or clinical applications.

---

## 1. Scanner & Format Support Matrix

| Vendor | Instrument Series | Export Software Version | Pixel Compression | Status | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Aperio (Leica)** | Aperio AT2 | eSlide Manager v12+ | TIFF Raw YUYV (`33007`) | **Target input** | Inspect the actual file for the supported encoding. |
| **Aperio (Leica)** | Aperio GT450 | GT450 DX v1.0+ | TIFF Raw YUYV (`33007`) | **Target input** | Export mode and actual encoding determine compatibility. |
| **Aperio (Leica)** | Aperio Scanners | Any | JPEG (`7`) | *Unsupported* | Use standard vendors/OpenSlide for JPEG-encoded SVS slides. |
| **Aperio (Leica)** | Aperio Scanners | Any | JPEG 2000 (`33003`, `33005`) | *Unsupported* | Out of scope; use OpenSlide or vendor converters. |
| **Hamamatsu** | NanoZoomer | Any | NDPI / TIFF | *Unsupported* | Non-Aperio format; out of scope. |
| **Philips** | Ultra Fast | Any | iSyntax / TIFF | *Unsupported* | Non-Aperio format; out of scope. |
| **Leica** | SCN | SCN v1.0+ | SCN / TIFF | *Unsupported* | Out of scope; use Bio-Formats. |

---

## 2. Tested Environments & Platforms

The current GitHub Actions configuration exercises:

- **Windows:** Python 3.13 test run (excluding slow tests), wheel build, and
  smoke checks from a clean wheel installation.
- **Linux:** Ubuntu 24.04 and Python 3.9–3.13 for tests; Linux package build.
- **macOS:** Not covered by the current CI matrix.

---

## 3. Historical Real-Data Cohort

The following historical batch used a legacy verifier. Do not interpret it as
current full-pyramid decoding, scanner color, or registration evidence:

* **Cohort size**: 21 Aperio H&E slides.
* **Source Slide Characteristics**:
  * Dimensions: Ranging up to `77,262 x 39,858` pixels (approx. 3 gigapixels).
  * Objective Magnification: `20X`.
  * Physical Pixel Size (MPP): `0.275310798315331 µm/pixel`.
  * Compression Tag: `33007` (YUYV YCbCr 4:2:2).
* **Conversion Execution Findings**:
  * **Pass Rate**: 100% (21/21 succeeded).
  * **File Size Profile**: Output OME-TIFFs ranged from **1.0 GB to 8.1 GB** utilizing default `zlib` compression.
  * **Conversion Latency**: Average runtime of ~196 seconds per 3-gigapixel slide on local SSD workstations.
  * **Verification**: All 21 outputs passed `svs-to-ometiff-verify` checks:
    * OME metadata was recognized by the legacy verifier. This was not an independent schema audit.
    * TiffFile BigTIFF descriptor: **Pass**
    * Multi-level pyramid structure (6 levels, 5 SubIFDs): **Pass**
    * Physical resolution tag mapping correctness: **Pass**

---

## 4. Downstream Validation Boundaries

| Check | What it supports | What it does not support |
| :--- | :--- | :--- |
| Structural verifier | Tiled RGB layout, pyramid geometry, and file structure for this converter's output profile | General OME conformance, pixel equality, or color fidelity |
| Deep verifier and source metadata | Every output tile decodes; dimensions and available source calibration can be compared | The correctness of decoded source colors or the alignment of two images |
| Reader import and zoom | Rendering in the tested version on the tested slide; repeat in your reader | Support across all reader versions or Xenium registration accuracy |
| Independent color reference | Color performance for the scanner/export and application actually tested | Extrapolation to untested scanner settings, ICC profiles, or stains |
| Independent paired landmarks | Registration accuracy for the tested transform and regions | Same-section status or accuracy elsewhere without evidence |

For a color study, compare native-resolution lossless reference crops at the
same source coordinates. Include stained tissue, tissue edges, and blank
glass; freeze vendor viewer/ICC settings and error metrics before scoring held-out
crops. An embedded thumbnail can have different rendering and is not ground truth.
Do not select a decoder default from thumbnail agreement alone.

---

## 5. Deployment Warnings and Performance Rules

1. **Local SSD for Temp Directories**: Pyramidal reconstruction maps lower resolution levels via disk-backed memmap. Mapped network drives (e.g. `L:\...`) can experience substantial network latency or authentication failures. Always configure `--temp-dir` to point to a fast local SSD (e.g., `C:\temp_convert`).
2. **Preflight Run Requirement**: Keep preflight enabled (the default behaviour) for large slide conversions to ensure disk safety thresholds (`--disk-safety-factor`) are respected before decoders allocate multi-gigabyte files.
3. **Deterministic Output Paths**: When executing batch conversions (`svs-to-ometiff-batch`), review the planned destinations before converting. By default the converter refuses to overwrite an existing destination.
