# Local research GUI implementation

1. Fix PR #24 test collection separately: generate the JPEG fixture using the installed TIFF codec, without Pillow. Re-run the Leica tests and CI.
2. Carry the explicit color profile through the existing single-job form, route and ConversionJob. Do not change batch defaults.
3. Verify single GUI conversions before exposing a final filename. Reuse the converter and its disk preflight; stage next to destination, deep-verify (exact level count, source geometry and scale), hash, then publish no-clobber with a checksum receipt. Keep conversion progress below 100% until publication. No network upload or private fixtures in Git.
4. Test a real Windows GUI-worker synthetic happy path and regressions for preflight failure, verification failure, cancellation and no-clobber. Rerun local regression and CI. Separately validate the private 20x reference through the GUI using 24 Leica hashes and Bio-Formats scale and pyramid checks; record blockers explicitly.
5. Open a draft PR only. No merge, deployment or clinical claims.
