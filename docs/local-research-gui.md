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

## Interrupted conversions (release gate)

Verification and publication are not yet a crash-atomic transaction. A forced
process exit after receipt publication but before TIFF publication can leave a
receipt without a TIFF; a process exit after both publications but before the
completion event can leave a verified pair recorded as an error in job history.
A forced exit can also leave a staging directory. Do not treat job status or a
receipt alone as proof of success. Do not overwrite or automatically delete
existing output files to retry an interrupted job.

Before marking this PR ready, test restart/reconciliation from an installed
Windows wheel using synthetic slides and a fresh job database:

- Interrupt during conversion, deep verification and hashing: no final pair
  may be reported as successful; retry must remain possible.
- Interrupt between receipt and TIFF publication: reconcile the orphan receipt
  only with positive evidence of ownership; preserve unrelated files.
- Interrupt after publication but before the completion event: only reconcile
  as completed after checking job ownership, output name, size and SHA-256.
- Interrupt a worker without terminating the server: the job must leave the
  active state, report an error or verified completion, and allow another job.
- Test both output and receipt collisions, cancellation, repeated restart,
  mismatching checksums and concurrent/duplicate launch. Never clobber files.

These are outstanding acceptance criteria, not recorded passing results. Keep
the PR in draft until recovery is implemented and the packaged Windows tests
pass. Do not upload private reference slides or deploy the GUI.
