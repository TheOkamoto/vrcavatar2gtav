"""Downscale a DDS atlas to a square PNG of the given side (the system Python has Pillow, Blender's does not).

    python shrink_image.py <atlas.dds> <out.png> <side>
"""
import sys

from PIL import Image


def main(argv: list) -> int:
    source, target, side = argv[0], argv[1], int(argv[2])
    image = Image.open(source).convert("RGBA")
    image.resize((side, side), Image.LANCZOS).save(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
