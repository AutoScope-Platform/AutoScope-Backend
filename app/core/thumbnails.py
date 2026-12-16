"""Card-size copies of listing photos, so lists download a small JPEG, not the 8 MB original."""

from __future__ import annotations

import io

from PIL import Image, ImageOps

# Wide enough for a full-width card on a high-density phone screen.
THUMB_MAX_SIDE = 640
THUMB_QUALITY = 78
# Refuse absurd images (decompression bombs) rather than spend memory on them.
Image.MAX_IMAGE_PIXELS = 60_000_000


def make_thumbnail(data: bytes) -> bytes | None:
    """A JPEG no larger than THUMB_MAX_SIDE on its longest side, or None if the photo
    cannot be read (the app then shows the original)."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            image = ImageOps.exif_transpose(image)  # phone photos carry their rotation in EXIF
            image.thumbnail((THUMB_MAX_SIDE, THUMB_MAX_SIDE), Image.Resampling.LANCZOS)
            if image.mode not in ("RGB", "L"):
                background = Image.new("RGB", image.size, (255, 255, 255))
                rgba = image.convert("RGBA")
                background.paste(rgba, mask=rgba.split()[-1])
                image = background
            out = io.BytesIO()
            image.save(out, "JPEG", quality=THUMB_QUALITY, optimize=True, progressive=True)
            return out.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
