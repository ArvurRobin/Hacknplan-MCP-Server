"""Makes an image small enough for Claude.

This is a small program of its own. When it ends, all of its memory is free again:

    python3 image_scaler.py 700000 < large.png > small.jpg

It needs Pillow. On Debian and Ubuntu: sudo apt install python3-pil
"""

import io
import sys

MAX_SIDE = 1568  # pixels, enough to read small text in a screenshot
MAX_PIXELS = 25_000_000  # larger images don't fit into the memory of the service
QUALITIES = (85, 70, 50)
BACKGROUND = (128, 128, 128)  # light and dark sprites are both visible on grey

EXIT_NOT_AN_IMAGE = 2
EXIT_PILLOW_MISSING = 3


def scale_down(data: bytes, max_bytes: int) -> bytes:
    """Convert an image to JPEG and make it smaller until it fits."""
    from PIL import Image, ImageOps

    image = Image.open(io.BytesIO(data))
    image.draft("RGB", (MAX_SIDE, MAX_SIDE))  # JPEG files can leave out detail early
    if image.width * image.height > MAX_PIXELS:
        raise ValueError("The image has too many pixels.")
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    upright = ImageOps.exif_transpose(image)  # photos are often stored sideways
    layer = upright.convert("RGBA")
    result = Image.new("RGB", layer.size, BACKGROUND)
    result.paste(layer, mask=layer)

    while True:
        for quality in QUALITIES:
            output = io.BytesIO()
            result.save(output, "JPEG", quality=quality)
            if output.tell() <= max_bytes:
                return output.getvalue()
        result = result.resize((max(1, result.width // 2), max(1, result.height // 2)))


def main() -> int:
    """Read an image from the input and write the smaller one to the output."""
    try:
        import PIL  # noqa: F401
    except ImportError:
        return EXIT_PILLOW_MISSING
    try:
        result = scale_down(sys.stdin.buffer.read(), int(sys.argv[1]))
    except (OSError, ValueError, SyntaxError):  # what Pillow raises for broken files
        return EXIT_NOT_AN_IMAGE
    sys.stdout.buffer.write(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
