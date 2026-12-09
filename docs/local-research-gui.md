# Verified single-slide research GUI

The desktop GUI uses the same converter package as the CLI. For a single slide,
choose the existing legacy color profile or explicitly select Leica 12.4.7
YUYV for a source independently verified to use that profile. For the validated
20x procedure use 8 levels, 1024-pixel tiles, zlib, factor 2 and crop edge mode.
Do not use this profile as general scanner color calibration.

Choose a new local destination name and allow room for both a staged TIFF
and temporary pyramid files. The GUI estimates free space first, stages on the
destination volume, checks source geometry and pixel scale, decodes every
output tile, and saves the TIFF with a neighboring `.verification.json` receipt
containing settings, package version, and SHA-256. It does not publish a final
TIFF on failed conversion or verification. Windows uses no-overwrite rename;
elsewhere the destination filesystem must support hard links.

Use the GUI on loopback for a single user. This change does not add networking
or shared hosting. Batch is unchanged and does not use the verified single-job
workflow. Tile verification does not itself establish RGB equality to an
external scanner, registration to Xenium, or clinical suitability. Use the
private Leica reference digests to assess the tested scanner/slide.

## Interrupted local conversions

Relaunch the local GUI from the same working directory so it can open the same
`jobs.sqlite3`. It reconciles interrupted single-slide jobs before serving the
browser. A second launch sharing that job database is refused while the app
or a previous single-slide worker is still active. Wait for it to finish and
launch again. The last single-slide job can reconnect from the same browser
and URL; interrupted jobs are not automatically resumed.

- Without a verified published pair, the job is reported as interrupted.
  Recovery removes a staging directory only when its recorded identity
  matches, and removes a receipt without a TIFF only when its identity and
  digest match the publication record.
- A published pair is recovered as complete only after verifying its job ID,
  name, file identities, size and full SHA-256. Reopening may therefore take
  time for large slides. Unknown or mismatched files are left alone; retry
  with a new destination rather than overwriting them.
- If a conversion worker dies but the app stays open, the job is reconciled
  and another conversion can start on a fresh worker.

This is process-interruption recovery on a local filesystem, not a guarantee
against power loss, faulty storage, lost job history, or network mounts.
Staging from older builds or interrupted before its identity is recorded
is not automatically removed. A manually specified scratch folder may retain
temporary converter files; the app does not scan or delete it. Batch does not
gain verified publication or restart recovery.

Windows wheel verification uses a synthetic compression-33007 slide and fresh
job histories. `tests/windows_installed_recovery.py SYNTHETIC.svs` is an
opt-in process-level check run with Python from a separate environment where
the wheel is installed. It tests forced exits at conversion, tile checking,
hashing and both publication boundaries, plus corrupted output, retry, repeated
restart, concurrent jobs and duplicate launch. The unit suite separately
covers cooperative cancellation, output/receipt collisions and preservation
of a replacement receipt.
