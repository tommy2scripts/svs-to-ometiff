"""
YUYV (YCbCr 4:2:2 interleaved) to RGB decoder using BT.601 full-range conversion.

Observed Aperio compression tag 33007 tiles store raw YUYV YCbCr 4:2:2,
which is not standard JPEG or JPEG 2000. Each 2-pixel block is encoded as
4 bytes: [Y0, U, Y1, V]. This module decodes those tile payloads to RGB.

Reference: ITU-R BT.601 (YCbCr to RGB, full-range, no headroom/footroom).
"""

import numpy as np

LEGACY_COLOR_PROFILE = "legacy-full-range"
LEICA_COLOR_PROFILE = "leica-12.4.7-yuyv"
COLOR_PROFILES = (LEGACY_COLOR_PROFILE, LEICA_COLOR_PROFILE)


def yuyv_to_rgb(
    raw_bytes: bytes,
    tile_width: int = 256,
    tile_height: int = 256,
    *,
    color_profile: str = LEGACY_COLOR_PROFILE,
) -> np.ndarray:
    """
    Decode a single YUYV-encoded tile to an RGB image.

    The YUYV format packs each pair of adjacent pixels as 4 bytes:
        [Y0, U0, Y1, V0]
    Where Y0/Y1 are luma values and U0/V0 are shared chroma samples.

    The legacy default uses BT.601 full-range (0-255) conversion:
        R = Y + 1.402    * (Cr - 128)
        G = Y - 0.344136 * (Cb - 128) - 0.714136 * (Cr - 128)
        B = Y + 1.772    * (Cb - 128)

    Args:
        raw_bytes: Raw YUYV tile data (tile_height * tile_width * 2 bytes).
        tile_width: Width of the tile in pixels (default 256).
        tile_height: Height of the tile in pixels (default 256).
        color_profile: Explicit decoding profile; defaults to legacy behavior.

    Returns:
        RGB image as a numpy array of shape (tile_height, tile_width, 3),
        dtype uint8.

    Raises:
        ValueError: If dimensions are invalid or the byte count does not match
            the expected tile size.
    """
    if color_profile not in COLOR_PROFILES:
        raise ValueError(f"Unknown YUYV color profile: {color_profile!r}")
    if tile_width <= 0 or tile_height <= 0:
        raise ValueError(
            "YUYV tile dimensions must be positive; "
            f"got {tile_width}x{tile_height}"
        )
    if tile_width % 2 != 0:
        raise ValueError(
            "YUYV 4:2:2 tiles require an even tile_width because each "
            f"chroma sample is shared by a 2-pixel pair; got {tile_width}"
        )

    expected_bytes = tile_width * tile_height * 2
    actual_bytes = len(raw_bytes)
    if actual_bytes != expected_bytes:
        raise ValueError(
            f"Expected {expected_bytes} bytes for {tile_width}x{tile_height} "
            f"YUYV tile (width * height * 2), got {actual_bytes}"
        )

    # Interpret as flat uint8 array
    arr = np.frombuffer(raw_bytes, dtype=np.uint8)

    n_pairs = (tile_width * tile_height) // 2

    # Reshape to (N/2, 4) where each row is [Y0, U, Y1, V]
    yuyv = arr.reshape(n_pairs, 4)

    if color_profile == LEICA_COLOR_PROFILE:
        return _leica_1247_rgb(yuyv, tile_height, tile_width)

    # Extract planes as float32 for arithmetic
    Y0 = yuyv[:, 0].astype(np.float32)
    U = yuyv[:, 1].astype(np.float32)
    Y1 = yuyv[:, 2].astype(np.float32)
    V = yuyv[:, 3].astype(np.float32)

    # BT.601 full-range YCbCr -> RGB. Both pixels of a pair share the same
    # chroma, so compute the chroma terms once per pair (identical float32
    # arithmetic to evaluating each pixel separately) and write channels
    # straight into the preallocated uint8 output. Clipping before the
    # implicit float -> uint8 cast keeps the cast a plain truncation of an
    # in-range value, exactly as clip(...).astype(np.uint8) did.
    cb = U - 128.0
    cr = V - 128.0
    r_term = 1.402 * cr
    g_term = -0.344136 * cb - 0.714136 * cr
    b_term = 1.772 * cb

    # (n_pairs, 2, 3): [:, 0, :] is the first pixel of each pair, [:, 1, :]
    # the second, so the reshape below interleaves them correctly.
    rgb = np.empty((n_pairs, 2, 3), dtype=np.uint8)
    rgb[:, 0, 0] = np.clip(Y0 + r_term, 0, 255)
    rgb[:, 0, 1] = np.clip(Y0 + g_term, 0, 255)
    rgb[:, 0, 2] = np.clip(Y0 + b_term, 0, 255)
    rgb[:, 1, 0] = np.clip(Y1 + r_term, 0, 255)
    rgb[:, 1, 1] = np.clip(Y1 + g_term, 0, 255)
    rgb[:, 1, 2] = np.clip(Y1 + b_term, 0, 255)

    return rgb.reshape(tile_height, tile_width, 3)


def _leica_1247_rgb(pairs: np.ndarray, height: int, width: int) -> np.ndarray:
    """Native, unprofiled Leica 12.4.7 RGB for the verified packed YUYV profile."""
    u = pairs[:, 1].astype(np.int32) - 128
    v = pairs[:, 3].astype(np.int32) - 128
    terms = (409 * v, -100 * u - 208 * v, 516 * u)
    rgb = np.empty((pairs.shape[0] * 2, 3), dtype=np.uint8)
    for parity, y_col in enumerate((0, 2)):
        # Do not clamp Y before combining it with chroma; clip only final RGB.
        y = 298 * (pairs[:, y_col].astype(np.int32) - 16) + 128
        for channel, term in enumerate(terms):
            rgb[parity::2, channel] = np.clip((y + term) >> 8, 0, 255)
    return rgb.reshape(height, width, 3)
