"""Validate raster branding uploads without using filenames supplied by callers."""

from io import BytesIO
from PIL import Image, UnidentifiedImageError

from src.branding.schemas import Logo

MAX_LOGO_BYTES = 4 * 1024 * 1024
MAX_LOGO_SIDE = 4096
MAX_LOGO_PIXELS = 12_000_000
_FORMATS = {
    "PNG": ("company_logo.png", "image/png"),
    "JPEG": ("company_logo.jpg", "image/jpeg"),
    "WEBP": ("company_logo.webp", "image/webp"),
}


def validate_logo(data: bytes, logo_id: str) -> Logo:
    if not data or len(data) > MAX_LOGO_BYTES:
        raise ValueError("Upload a logo between 1 byte and 4 MB.")
    try:
        with Image.open(BytesIO(data), formats=list(_FORMATS)) as image:
            if max(image.size) > MAX_LOGO_SIDE or image.width * image.height > MAX_LOGO_PIXELS:
                raise ValueError("Logo dimensions exceed 4096 pixels per side or 12 megapixels.")
            if getattr(image, "is_animated", False):
                raise ValueError("Upload a static PNG, JPEG, or WebP logo.")
            filename, media_type = _FORMATS[image.format]
            image.verify()
        with Image.open(BytesIO(data), formats=list(_FORMATS)) as image:
            image.load()
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("Upload a readable PNG, JPEG, or WebP image.") from exc
    return Logo(id=logo_id, filename=filename, media_type=media_type)
