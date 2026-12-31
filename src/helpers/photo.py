import io
from PIL import Image, ImageOps

MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 25_000_000


def prepare_photo(raw, max_pixels=MAX_PIXELS):
    with Image.open(io.BytesIO(raw), formats=("JPEG", "PNG", "WEBP")) as image:
        if image.width * image.height > max_pixels:
            raise Image.DecompressionBombError()
        if getattr(image, "is_animated", False):
            raise ValueError("Animated image")
        image.thumbnail((1536, 1536))
        oriented = ImageOps.exif_transpose(image)
        # Flatten alpha against white and omit EXIF, location and other metadata.
        rgba = oriented.convert("RGBA")
        clean = Image.new("RGB", rgba.size, "white")
        clean.paste(rgba, mask=rgba.getchannel("A"))
        output = io.BytesIO()
        clean.save(output, format="JPEG", quality=88)
        return output.getvalue()


