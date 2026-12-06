"""Validate and prepare receipt images in memory using Pillow."""

from io import BytesIO
from math import isfinite
from os import PathLike
from pathlib import Path
from struct import error as StructError

from PIL import Image, ImageEnhance, ImageOps

DEFAULT_MAX_FILE_BYTES = 10 * 1024 * 1024
DEFAULT_MAX_PIXELS = 20_000_000
DEFAULT_MAX_SIDE = 2000
_PNG_END_CHUNK = b"\x00\x00\x00\x00IEND\xae\x42\x60\x82"


class ReceiptImageError(ValueError):
    """Raised when a receipt image cannot be read or is invalid."""


class ReceiptImageLimitError(ReceiptImageError):
    """Raised when a receipt image exceeds a file size or pixel limit."""


def load_receipt_image(
    source: bytes | str | PathLike[str],
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_pixels: int = DEFAULT_MAX_PIXELS,
) -> Image.Image:
    """Load a single-frame JPEG or PNG from bytes or a local file as RGB."""
    if type(max_file_bytes) is not int or max_file_bytes <= 0:
        raise ValueError("max_file_bytes must be a positive integer.")
    if type(max_pixels) is not int or max_pixels <= 0:
        raise ValueError("max_pixels must be a positive integer.")

    if isinstance(source, bytes):
        data = source
    elif isinstance(source, (str, PathLike)):
        if source == "":
            raise ReceiptImageError("The receipt image path is empty.")
        try:
            with Path(source).open("rb") as image_file:
                data = image_file.read(max_file_bytes + 1)
        except (OSError, ValueError):
            raise ReceiptImageError("Could not read the receipt image file.") from None
    else:
        raise ReceiptImageError("Provide receipt image bytes or a local file path.")

    if not data:
        raise ReceiptImageError("The receipt image is empty.")
    if len(data) > max_file_bytes:
        raise ReceiptImageLimitError(f"The receipt image exceeds {max_file_bytes} bytes.")

    try:
        with BytesIO(data) as stream:
            with Image.open(stream) as image:
                if image.format not in {"JPEG", "PNG"}:
                    raise ReceiptImageError("Unsupported receipt image format. Use JPEG or PNG.")
                _check_dimensions(image, max_pixels)
                if getattr(image, "n_frames", 1) != 1:
                    raise ReceiptImageError("Multi-frame receipt images are unsupported.")
                image.verify()
                # Pillow verifies earlier chunk checksums and stops at the IEND header.
                if image.format == "PNG" and data[stream.tell() - 8:] != _PNG_END_CHUNK:
                    raise ReceiptImageError("The receipt PNG is missing a valid end chunk.")

            stream.seek(0)
            with Image.open(stream) as image:
                return _oriented_rgb(image)
    except ReceiptImageError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ReceiptImageLimitError("The receipt image exceeds Pillow's safe pixel limit.") from None
    except (OSError, SyntaxError, ValueError, OverflowError, EOFError, StructError):
        raise ReceiptImageError("The receipt image is corrupted or unreadable.") from None


def _check_dimensions(image: Image.Image, max_pixels: int) -> None:
    width, height = image.size
    if width <= 0 or height <= 0:
        raise ReceiptImageError("Receipt image dimensions must be positive.")
    pixels = width * height
    if pixels > max_pixels:
        raise ReceiptImageLimitError(f"The receipt image exceeds {max_pixels} decoded pixels.")
    if Image.MAX_IMAGE_PIXELS is not None and pixels > Image.MAX_IMAGE_PIXELS:
        raise ReceiptImageLimitError("The receipt image exceeds Pillow's safe pixel limit.")


def _oriented_rgb(image: Image.Image) -> Image.Image:
    oriented = ImageOps.exif_transpose(image)
    if "A" in oriented.getbands() or "transparency" in oriented.info:
        rgba = oriented.convert("RGBA")
        background = Image.new("RGB", rgba.size, "white")
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return oriented if oriented.mode == "RGB" else oriented.convert("RGB")


def preprocess_receipt_image(
    image: Image.Image,
    *,
    max_side: int = DEFAULT_MAX_SIDE,
    grayscale: bool = True,
    contrast_factor: float = 1.15,
) -> Image.Image:
    """Return an independent Pillow image ready for RapidOCR (mode L or RGB).

    Use load_receipt_image first for untrusted encoded images. Set the contrast
    factor to 1.0 to leave contrast as-is.
    """
    if type(max_side) is not int or max_side <= 0:
        raise ValueError("max_side must be a positive integer.")
    if not isfinite(contrast_factor) or contrast_factor <= 0:
        raise ValueError("contrast_factor must be positive and finite.")
    if min(image.size) <= 0:
        raise ReceiptImageError("Receipt image dimensions must be positive.")

    processed = _oriented_rgb(image)
    processed.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    if grayscale:
        processed = ImageOps.grayscale(processed)
    if contrast_factor != 1.0:
        processed = ImageEnhance.Contrast(processed).enhance(contrast_factor)
    return processed
