"""Fast regression tests for the legacy BT.601 YUYV decoder.

The reference below is the original per-pixel formula (chroma terms
recomputed for each pixel, np.stack + clip + astype). The optimized
decoder computes chroma terms once per pair and writes into a
preallocated uint8 array; these tests pin its output to the reference
bit-for-bit so the optimization cannot silently drift.
"""

import numpy as np

from svs_to_ometiff.yuyv_decoder import yuyv_to_rgb


def _reference_legacy_rgb(raw: bytes, width: int, height: int) -> np.ndarray:
    """Original per-pixel BT.601 full-range conversion, kept as the oracle."""
    yuyv = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 4)
    y0 = yuyv[:, 0].astype(np.float32)
    u = yuyv[:, 1].astype(np.float32)
    y1 = yuyv[:, 2].astype(np.float32)
    v = yuyv[:, 3].astype(np.float32)

    def convert(y, cb, cr):
        rgb_float = np.stack(
            [
                y + 1.402 * (cr - 128.0),
                y - 0.344136 * (cb - 128.0) - 0.714136 * (cr - 128.0),
                y + 1.772 * (cb - 128.0),
            ],
            axis=1,
        )
        return np.clip(rgb_float, 0, 255).astype(np.uint8)

    rgb = np.empty((yuyv.shape[0] * 2, 3), dtype=np.uint8)
    rgb[0::2] = convert(y0, u, v)
    rgb[1::2] = convert(y1, u, v)
    return rgb.reshape(height, width, 3)


def test_legacy_decoder_matches_reference_on_random_tile():
    rng = np.random.default_rng(20261227)
    raw = rng.integers(0, 256, size=(32 * 64 * 2,), dtype=np.uint8).tobytes()
    actual = yuyv_to_rgb(raw, 64, 32)
    np.testing.assert_array_equal(actual, _reference_legacy_rgb(raw, 64, 32))


def test_legacy_decoder_neutral_chroma_is_grayscale():
    # U = V = 128 must reproduce Y exactly in every channel.
    raw = bytes((0, 128, 255, 128, 127, 128, 128, 128))
    actual = yuyv_to_rgb(raw, 4, 1)
    np.testing.assert_array_equal(
        actual,
        np.array(
            [[[0, 0, 0], [255, 255, 255], [127, 127, 127], [128, 128, 128]]],
            dtype=np.uint8,
        ),
    )


def test_legacy_decoder_exhaustive_chroma_sweep_matches_reference():
    # Every (U, V) pair at edge luma values: 65536 pairs per Y, as a
    # 256-row x 512-col tile. Pins the pair-chroma optimization to the
    # per-pixel formula over the whole chroma cube.
    u, v = np.meshgrid(np.arange(256, dtype=np.uint8), np.arange(256, dtype=np.uint8))
    for y in (0, 1, 127, 128, 254, 255):
        pairs = np.empty((u.size, 4), dtype=np.uint8)
        pairs[:, 0] = y
        pairs[:, 1] = u.ravel()
        pairs[:, 2] = y
        pairs[:, 3] = v.ravel()
        raw = pairs.tobytes()
        actual = yuyv_to_rgb(raw, 512, 256)
        np.testing.assert_array_equal(actual, _reference_legacy_rgb(raw, 512, 256))
