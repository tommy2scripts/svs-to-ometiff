# Drylab slide validation

Two different outputs were tested. The six-level **prototype** below established
structure and reader behavior, not native RGB fidelity. The later **eight-level
output** with the opt-in Leica profile matched all 24 independent native RGB
reference regions. See the [evidence by artifact and replay instructions](leica-yuyv-validation.md).

## Earlier six-level prototype

This case study summarizes reported Drylab results for **one de-identified
H&E whole-slide image**. The real slide, labels, and crop pixels are not part of
this repository. The figures below are derived from aggregate measurements, not
slide images. The Drylab prototype and the converter in this repository are
different builds; results must not be pooled or attributed to this release.

![Drylab reported 4,268 of 4,268 tiles decoded, six of six pyramid levels sampled in Bio-Formats, and 124 of 124 sampled tiles matching a prior conversion.](evidence/drylab-integrity.svg)

| Check | Drylab-reported result | Interpretation |
| --- | --- | --- |
| Readability | 4,268/4,268 output tiles decoded on the staged file; workspace copy checksum matched | Tile integrity and copy integrity of the tested artifact |
| OME metadata | OME 2016-06 schema passed after correcting the physical-size unit; the old `um` value failed | Metadata conformance for the tested artifact, not a general TIFF validator |
| Reader coverage | Bio-Formats 8.5.0 forced OME reader could read a crop at all six levels; tifffile and explicit pyvips SubIFD access also exposed six levels | Reader interoperability on this file; OpenSlide generic TIFF exposed only the base level in this check |
| Pixel regression | 124 sampled tiles matched the prior conversion before the metadata-only repair; the repair changed no tile bytes | Agreement with the prior decoder on those tiles, not agreement with a scanner reference |

## Color: a useful lead, not a release claim

![Mean RGB absolute error against the embedded thumbnail: 13.95 for BT.601 full-range and 3.96 for BT.601 limited-range. Thumbnail agreement is not reference color accuracy.](evidence/drylab-thumbnail.svg)

Drylab compared native reduced-resolution source tiles decoded under two
range assumptions to a separately rendered embedded thumbnail. The reported
mean absolute RGB error was 13.95 (full-range) versus 3.96 (limited-range), on
the 0–255 channel scale. The thumbnail has a different rendering and
downsampling history. The experiment did not establish which decoder reproduces
the vendor's native-resolution colors. The public converter still defaults to the
legacy full-range profile; the later native-reference result applies only to its
explicit Leica profile on the tested source.
Quantitative stain measurements, tissue segmentation, and H&E-to-Xenium
registration are unvalidated.

## Reproduce the safe checks

Run the included acceptance test on a fabricated compression-33007 input.
It checks the actual output XML against the locally bundled OME 2016-06 schema,
tests that the old unit is rejected, checks exact level-0 pixels against
independently known synthetic luma, and decodes every output tile across
three levels. This test does not need a scanner image or network access after
installing the development dependencies.

```sh
python -m pip install -e ".[dev]"
python -m pytest tests/test_slide_acceptance.py
```

For a slide you have permission to use, compare available calibration metadata
and decode every tile:

```sh
svs-to-ometiff-verify output.ome.tiff --source input.svs --min-levels 6 --deep --json
```

Adjust the minimum to the expected pyramid. Record the input/output hashes,
converter commit and settings, observed level count, and per-level tile
counts privately. In each intended reader, record its version and reopen
a small crop at each level, without saving an alignment. For an independent color
study, use matching lossless native-resolution vendor-viewer crops, lock the
viewer color settings, and test held-out slides before proposing a default
change. Do not commit source slides, histology crops, labels, or raw scanner
descriptions without documented authorization for the repository's audience.
