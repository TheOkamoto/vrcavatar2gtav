"""Downscale a DDS atlas to a square PNG of the given side (the system Python has Pillow, Blender's does not).

    python shrink_image.py <atlas.dds> <out.png> <side>
"""
import sys

from PIL import Image


def resize_atlas(image: Image.Image, side: int) -> Image.Image:
    """Keep the two 4x4 VToon ID blocks at their original pixel size across BC3 encoding."""
    resized = image.resize((side, side), Image.Resampling.LANCZOS)
    if min(image.width, image.height, side) < 16 or side % 4:
        return resized

    # Only accept the builder's two solid, opaque blocks. A normal atlas is left alone.
    marker = image.crop((image.width - 8, image.height - 4, image.width, image.height))
    first = marker.crop((0, 0, 4, 4)).getcolors(maxcolors=1)
    second = marker.crop((4, 0, 8, 4)).getcolors(maxcolors=1)
    if first and second:
        red, green, blue, alpha = first[0][1]
        code, bright, bank, opacity = second[0][1]
        character = ((code + 8) // 16) % 16 + (16 if bank >= 32 else 0)
        if (red >= 210 and green <= 45 and blue >= 210 and bright >= 210 and bank <= 48
                and alpha == opacity == 255 and character):
            resized.paste(marker, (side - 8, side - 4))
    return resized


def main(argv: list) -> int:
    source, target, side = argv[0], argv[1], int(argv[2])
    image = Image.open(source).convert("RGBA")
    resize_atlas(image, side).save(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
