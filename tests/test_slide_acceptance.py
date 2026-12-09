"""Drylab-inspired acceptance checks on fabricated image data only."""

from xml.etree import ElementTree as ET

import numpy as np
import pytest
import tifffile
from ome_types import validate_xml

from svs_to_ometiff import ConvertConfig, convert, verify_ometiff
from tests.helpers import expected_rgb_from_luma, write_synthetic_33007_svs

OME_NAMESPACE = "http://www.openmicroscopy.org/Schemas/OME/2016-06"


@pytest.fixture
def converted_slide(tmp_path):
    source = tmp_path / "synthetic.svs"
    output = tmp_path / "synthetic.ome.tiff"
    write_synthetic_33007_svs(
        source, width=64, height=48, description="Aperio synthetic|MPP = 0.5|AppMag = 20"
    )
    convert(
        ConvertConfig(
            input_svs=str(source),
            output_ometiff=str(output),
            temp_dir=str(tmp_path / "scratch"),
            tile_size=16,
            num_levels=3,
            compression="zlib",
            verbose=False,
        )
    )
    return source, output


def test_slide_schema_pixels_and_pyramid(converted_slide):
    source, output = converted_slide
    with tifffile.TiffFile(output) as tif:
        xml = tif.ome_metadata
        assert xml is not None
        root = ET.fromstring(xml)
        assert root.tag == f"{{{OME_NAMESPACE}}}OME"
        validate_xml(xml.encode("utf-8"))
        pixels = root.find(f".//{{{OME_NAMESPACE}}}Pixels")
        assert pixels is not None
        for axis in ("X", "Y"):
            assert float(pixels.attrib[f"PhysicalSize{axis}"]) == 0.5
            assert pixels.attrib[f"PhysicalSize{axis}Unit"] == "\u00b5m"
        np.testing.assert_array_equal(tif.pages[0].asarray(), expected_rgb_from_luma(64, 48))

    result = verify_ometiff(
        str(output), source_path=str(source), min_levels=3, expected_tile_size=16, deep=True
    )
    assert result["pass"], result["errors"]
    assert result["decoded_tiles_per_level"] == [12, 4, 1]


def test_schema_rejects_the_legacy_um_unit(converted_slide):
    _, output = converted_slide
    with tifffile.TiffFile(output) as tif:
        xml = tif.ome_metadata
        assert xml is not None
        root = ET.fromstring(xml)
        pixels = root.find(f".//{{{OME_NAMESPACE}}}Pixels")
        assert pixels is not None
        assert pixels.attrib["PhysicalSizeXUnit"] != "um"
        pixels.set("PhysicalSizeXUnit", "um")
    with pytest.raises(ValueError, match="PhysicalSizeXUnit"):
        validate_xml(ET.tostring(root, encoding="utf-8"))
