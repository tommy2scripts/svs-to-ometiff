# Leica YUYV profile: validation scope

The opt-in profile preserves the tested native RGB decoding behavior for a
verified packed-YUYV source. It does not auto-detect the encoding, apply ICC
color management, or establish equivalence across scanner versions.

## What the checks establish

| Check | Observed result | Scope |
| --- | --- | --- |
| Native RGB decoder vs. Leica 12.4.7 | Exact match over one 20x slide | Comparison of decoded source pixels with native vendor exports, not a test of the TIFF writer |
| Finished eight-level CLI OME-TIFF vs. Leica | 24/24 RGB digests matched | 21 crops and three full-width strips; independent reference, not whole-slide coverage of the finished TIFF |
| Finished CLI TIFF write/readback | Zero differences across every level-0 RGB channel value; seven downsampled levels matched the documented block averaging | Level-0 comparison uses the packaged decoder; it tests preservation by the writer, not a second independent decoder |
| Independent reader | Bio-Formats in QuPath recognized eight pyramid levels and the expected physical X/Y calibration | Reader compatibility for the tested artifact, not a Xenium alignment test |
| Hosted Drylab app | Receipts report identical SHA-256 for the app download and CLI output, plus no downloadable TIFF for one unsupported fixture | The pinned app verification receipt records structural checks, not a deep tile decode; the matching CLI artifact had separate pixel checks. These receipts do not constitute an app source review. |

The CLI and app results above were obtained from the packaged candidate.
They do not establish that every deployment uses that candidate. The current
hosted app source is not included in this change.

## Before integrating the hosted app

Review the exact deployed source and build pins. Run the app from the proposed
repository checkout and verify the actual bytes served for download: compare
the CLI and app SHA-256, the vendor crop/strip reference digests, and the
pyramid level count and physical scale reported by an independent reader.
Verify that failed conversion or verification leaves no downloadable output.

Raw slides, crop images, checksums tied to private inputs, notebook outputs,
and raw job logs are not part of this public evidence note. This is
research-use validation only; 40x slides, heterogeneous scanner sources,
Xenium registration, and diagnostic use were not established.
