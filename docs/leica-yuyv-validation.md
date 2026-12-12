# Native RGB evidence: Leica decoder and Drylab output

**For the tested 20x H&E acquisition, the opt-in decoder reproduced Leica's
native, unprofiled RGB.** The downloaded eight-level Drylab OME-TIFF also passed
an independent *region* check. These are related but different results.

| Object checked | Comparison and result | What that establishes |
| --- | --- | --- |
| Candidate decoder, one 20x source | Decoded RGB vs. Leica Image Library 12.4.7 native 1:1 uncompressed exports: 78 contiguous full-width bands, 3,276,208,026 source pixels, no differing RGB values | Whole-slide **decoder** agreement on one acquisition; not whole-slide verification of the downloaded TIFF against Leica |
| Decoder, synthetic inputs | All 16,777,216 possible 8-bit Y/U/V tuples matched the native reference in **each** packed luma position. Clamping luma before adding chroma instead produced 1,048,482 differing pixels per position, maximum channel error 19 | Tests both packed positions and below-black luma; not another slide, stain or scanner |
| Finished Drylab download, level 0 | Decoded 21 crops and 3 full-width strips from a local TIFF whose freshly computed whole-file SHA-256 matched the archived Drylab download digest. Direct byte-by-byte comparison to all 24 original Leica RGB reference TIFFs: zero differing pixels, zero differing channels, maximum absolute error 0 over 125,348,250 region pixel comparisons (376,044,750 channel values), covering 124,276,272 distinct coordinates. All 24 region RGB digests also matched | Exact RGB agreement in the tested regions. Some overlap: the sum of crop areas is **not** unique coverage. The remaining output pixels were not independently compared with Leica in this check. |
| Finished eight-level TIFF, level 0 vs. packaged decoder | Drylab's recorded write/read check: 50,232 source tiles (477 partial), 3,276,208,026 visible pixels, zero differing channel values | Whole-slide **write/read** agreement with the same decoder. This is not a second independent color reference. |
| Finished TIFF, independent reimplementation of the signed-integer profile | A separate implementation (no converter imports) compared raw source tiles to the hash-matched finished TIFF at level 0: 50,232 source tiles, 3,159 output tiles, 3,276,208,026 RGB pixels / 9,828,624,078 channel values. Zero differing pixels or channels; maximum absolute error 0. A deliberate +13 change to a single channel was detected. | Whole-slide agreement with an independently implemented *decoding rule*, not a fresh whole-slide export from the Leica library. The 24-region Leica comparison above is the direct test of the final TIFF against the vendor. |
| Finished TIFF, seven reduced levels | The 1,091,969,083 downsampled pixels matched the declared block-average/floor rule, with zero differences | Pyramid construction, not 1:1 source RGB. |
| Drylab, CLI and local GUI delivery paths | The pinned app download, local GUI and CLI TIFFs had matching whole-file digests; the archived local artifact's hash was rechecked | Byte identity of **these artifacts**, not another independent scanner measurement or a promise about other deployments |
| Reader | Bio-Formats in QuPath recognized eight levels and the expected physical X/Y calibration. A separate 24-region cross-reader check reported zero differences. | Reader interoperability for this TIFF; not the 24 Leica reference regions, image registration or diagnostic validation |

**Settings for the eight-level artifact:** `leica-12.4.7-yuyv`, 1024-pixel
tiles, lossless zlib, factor 2, cropped pyramid edges. The public converter's
default remains `legacy-full-range`; a compression tag of 33007 alone does not
establish the encoding or profile. Neither profile applies an ICC transform.
For a hosted conversion, confirm the pinned Leica build and selected profile in
the receipt rather than assuming the UI default is the tested build.
The pinned app receipt reported structural checks and no downloadable TIFF for
one unsupported fixture. This is not a source audit of the current hosted app.
The [earlier six-level Drylab case](drylab-slide-validation.md) was a different
output: it establishes file integrity and reader behavior, **not** native color.

## Repeat the check on your own downloaded file

1. Use an authorized slide with independently confirmed packed YUYV. Record
   the exact converter revision, decoding profile, writer settings, scanner
   acquisition, and viewer/library version privately. If comparing delivery
   paths, hash the file **after downloading it** and compare that hash to the
   independently retained CLI artifact.
2. From the native vendor reader, export 1:1, lossless interleaved 8-bit RGB
   TIFF regions in native storage coordinates (top left, level 0). Record each
   rectangle's zero-based left/top pixel. Disable ICC/display transforms,
   annotation, scaling and overlays. Include tissue, blank glass, an edge and
   a tile boundary; do not use screenshots, thumbnails or crops decoded with
   this package as independent references.
3. From a checkout with the project dependencies installed, run the structural
   verifier once (adjust the minimum level count). Then run the RGB helper for
   each reference rectangle, substituting its **actual** coordinates:

   ```sh
   svs-to-ometiff-verify downloaded.ome.tiff --source source.svs --min-levels 8 --deep
   python scripts/compare_rgb_region.py downloaded.ome.tiff vendor-crop.tif --x 1200 --y 800
   ```

   The first command checks structure, source metadata and tile readability; it
   does **not** compare RGB. The second compares every R, G and B code in that
   rectangle **without color conversion or resampling**. JSON reports region
   dimensions, pixels compared, pixels different, differing channel values and
   maximum absolute error by channel. Exit **0** = all region pixels match,
   **1** = RGB mismatch, **2** = comparison not completed. Only intersecting
   output tiles are decoded; the decoded reference crop is limited to 256 MiB.
4. Keep the per-region results, coordinates and reference digests privately.
   A regional pass is not a whole-slide pass. To claim whole-slide vendor
   agreement for a finished TIFF, cover the entire output at level 0 with
   no gaps and require every region to match its independent reference.
   For a delivery test, a byte-identical copy inherits the pixel results of
   that exact artifact; a different file requires its own pixel comparison.

The case does not validate 40x acquisitions, other scanner/library versions,
color-managed rendering, quantitative stain measurements, H&E-to-Xenium
registration or diagnostic use. No private filenames, raw images, identifying
digests or hosted app source are needed by this public example. The historical
private artifact comparisons are not run in CI; automated tests exercise
known synthetic RGB, a one-code mismatch, and refusal of invalid comparisons.
