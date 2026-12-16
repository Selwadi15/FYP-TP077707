"""Decode and validate an uploaded photo, and save a copy without EXIF when SAVE_UPLOADS is on."""

import io
import uuid
from pathlib import Path

from PIL import Image, UnidentifiedImageError

ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}      # decided from the decoded bytes, not from the file name or header


class ImageError(ValueError):
    pass


def decode_upload(data, max_pixels):
    """Bytes -> a fully decoded PIL image. Raises ImageError for anything that is not a normal JPEG, PNG or WebP."""
    if not data:
        raise ImageError("empty file")
    try:
        img = Image.open(io.BytesIO(data))
        if img.format not in ALLOWED_FORMATS:
            raise ImageError("only JPEG, PNG and WebP images are accepted")
        if img.width * img.height > max_pixels:
            raise ImageError("image has too many pixels")
        img.load()                                  # decode now so a corrupt file fails here
    except ImageError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise ImageError("the file could not be decoded as an image")
    return img


def save_without_exif(img_rgb, directory):
    """Write the pixels to a new JPEG with a random name, so there is no EXIF. Returns the path."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{uuid.uuid4().hex}.jpg"
    clean = Image.new("RGB", img_rgb.size)
    clean.paste(img_rgb)
    clean.save(path, "JPEG", quality=90)
    return str(path)
