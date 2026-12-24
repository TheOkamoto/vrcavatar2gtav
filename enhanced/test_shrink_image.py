"""Regression tests for the VToon identifier in resized Enhanced atlases."""

import unittest as _unittest_guard

try:
    import PIL  # noqa: F401
except ImportError:  # the data files of the VToon need Pillow; a machine without it skips these tests instead of failing the suite
    raise _unittest_guard.SkipTest("Pillow is not installed")

import unittest

from PIL import Image

from enhanced.shrink_image import resize_atlas


class AtlasTagTest(unittest.TestCase):
    def test_two_blocks_survive_reduction(self):
        for character in range(1, 32):
            with self.subTest(character=character):
                image = Image.new("RGBA", (64, 64), "black")
                blue = 40 if character >= 16 else 16
                image.paste((255, 0, 255, 255), (56, 60, 60, 64))
                image.paste(((character % 16) * 16, 255, blue, 255), (60, 60, 64, 64))
                resized = resize_atlas(image, 32)
                self.assertEqual(resized.crop((24, 28, 32, 32)).tobytes(), image.crop((56, 60, 64, 64)).tobytes())

    def test_no_stamp_on_unmarked_texture(self):
        image = Image.new("RGBA", (64, 64), "black")
        image.paste((255, 0, 255, 255), (56, 60, 60, 64))
        image.paste((16, 255, 16, 255), (60, 60, 64, 64))
        image.putpixel((63, 63), (0, 0, 0, 0))
        reference = image.resize((32, 32), Image.Resampling.LANCZOS)
        self.assertEqual(resize_atlas(image, 32).tobytes(), reference.tobytes())
