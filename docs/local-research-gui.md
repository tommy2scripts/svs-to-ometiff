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
