from io import BytesIO
from struct import pack
from zlib import crc32

import pytest
from PIL import Image

from backend.receipts.image_processor import (
    ReceiptImageError,
    ReceiptImageLimitError,
    load_receipt_image,
    preprocess_receipt_image,
)


def encode(image, image_format="PNG", **save_options):
    with BytesIO() as stream:
        image.save(stream, format=image_format, **save_options)
        return stream.getvalue()


def test_loads_valid_png_from_bytes():
    encoded = encode(Image.new("RGB", (24, 12), "red"))
    receipt = load_receipt_image(encoded)

    assert receipt.size == (24, 12)
    assert receipt.mode == "RGB"
    assert receipt.getpixel((0, 0)) == (255, 0, 0)


@pytest.mark.parametrize("extension", [".jpeg", ".jpg", ".png"])
def test_loads_valid_jpeg_from_path_regardless_of_extension(tmp_path, extension):
    path = tmp_path / f"receipt{extension}"
    path.write_bytes(encode(Image.new("RGB", (15, 9)), "JPEG"))

    assert load_receipt_image(path).size == (15, 9)
    assert load_receipt_image(str(path)).mode == "RGB"


def test_rejects_empty_image_input(tmp_path):
    path = tmp_path / "empty.png"
    path.touch()
    for source in (b"", path, ""):
        with pytest.raises(ReceiptImageError, match="empty"):
            load_receipt_image(source)


def test_rejects_corrupted_image_input():
    with pytest.raises(ReceiptImageError, match="corrupted or unreadable"):
        load_receipt_image(b"Broken image data")


def test_rejects_truncated_jpeg():
    encoded = encode(Image.new("RGB", (60, 40)), "JPEG")
    with pytest.raises(ReceiptImageError, match="corrupted or unreadable"):
        load_receipt_image(encoded[:-2])


def test_rejects_png_with_corrupted_chunk_checksum():
    encoded = bytearray(encode(Image.new("RGB", (10, 10))))
    idat = encoded.index(b"IDAT")
    length = int.from_bytes(encoded[idat - 4:idat], "big")
    encoded[idat + 4 + length] ^= 1
    with pytest.raises(ReceiptImageError, match="corrupted or unreadable"):
        load_receipt_image(bytes(encoded))


def test_rejects_png_with_truncated_end_chunk():
    encoded = encode(Image.new("RGB", (10, 10)))
    with pytest.raises(ReceiptImageError, match="missing a valid end chunk"):
        load_receipt_image(encoded[:-1])


def test_rejects_unsupported_actual_format(tmp_path):
    path = tmp_path / "receipt.png"
    path.write_bytes(encode(Image.new("RGB", (10, 10)), "GIF"))
    with pytest.raises(ReceiptImageError, match="Unsupported receipt image format"):
        load_receipt_image(path)


def test_rejects_multi_frame_png():
    encoded = encode(
        Image.new("RGB", (10, 10), "red"),
        save_all=True,
        append_images=[Image.new("RGB", (10, 10), "blue")],
    )
    with pytest.raises(ReceiptImageError, match="Multi-frame"):
        load_receipt_image(encoded)


def test_rejects_file_size_over_limit_for_bytes_and_path(tmp_path):
    encoded = encode(Image.new("RGB", (10, 10)))
    path = tmp_path / "receipt.png"
    path.write_bytes(encoded)
    for source in (encoded, path):
        with pytest.raises(ReceiptImageLimitError, match="bytes"):
            load_receipt_image(source, max_file_bytes=len(encoded) - 1)
        assert load_receipt_image(source, max_file_bytes=len(encoded)).size == (10, 10)


def test_checks_decoded_pixel_limit_before_loading_pixels(monkeypatch):
    encoded = encode(Image.new("RGB", (10, 20)))

    def unexpected_load(*args, **kwargs):
        pytest.fail("The oversized receipt must be rejected before decoding.")

    monkeypatch.setattr("PIL.PngImagePlugin.PngImageFile.load", unexpected_load)
    with pytest.raises(ReceiptImageLimitError, match="decoded pixels"):
        load_receipt_image(encoded, max_pixels=199)


def test_rejects_invalid_dimensions():
    encoded = encode(Image.new("RGB", (10, 20)))
    chunk = b"IHDR" + pack(">I", 0) + encoded[20:29]
    invalid = encoded[:12] + chunk + pack(">I", crc32(chunk)) + encoded[33:]
    with pytest.raises(ReceiptImageError):
        load_receipt_image(invalid)


@pytest.mark.parametrize("pillow_limit", [40, 75])
@pytest.mark.filterwarnings("error::PIL.Image.DecompressionBombWarning")
def test_handles_pillow_bomb_error_and_warning(monkeypatch, pillow_limit):
    encoded = encode(Image.new("RGB", (10, 10)))
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", pillow_limit)

    with pytest.raises(ReceiptImageLimitError, match="Pillow's safe pixel limit"):
        load_receipt_image(encoded, max_pixels=1000)
    assert Image.MAX_IMAGE_PIXELS == pillow_limit


@pytest.mark.parametrize("mode, pixel", [("L", 64), ("RGBA", (64, 64, 64, 255))])
def test_normalizes_valid_image_modes(mode, pixel):
    receipt = load_receipt_image(encode(Image.new(mode, (4, 4), pixel)))
    assert receipt.mode == "RGB"
    assert receipt.getpixel((0, 0)) == (64, 64, 64)


def test_composites_transparency_on_white():
    rgba = Image.new("RGBA", (3, 1))
    rgba.putdata([(0, 0, 0, 0), (0, 0, 0, 128), (0, 0, 0, 255)])
    receipt = load_receipt_image(encode(rgba))
    assert [receipt.getpixel((x, 0)) for x in range(3)] == [
        (255, 255, 255), (127, 127, 127), (0, 0, 0)
    ]


def test_composites_palette_transparency_on_white():
    palette_image = Image.new("P", (4, 4), 0)
    receipt = load_receipt_image(encode(palette_image, transparency=0))
    assert receipt.getpixel((0, 0)) == (255, 255, 255)


def test_applies_exif_orientation_on_load():
    image = Image.new("RGB", (40, 20), "blue")
    image.paste("red", (0, 0, 20, 20))
    image.getexif()[274] = 6
    receipt = load_receipt_image(encode(image, "JPEG", exif=image.getexif()))

    assert receipt.size == (20, 40)
    assert receipt.getpixel((10, 10))[0] > 240
    assert receipt.getpixel((10, 30))[2] > 240
    assert 274 not in receipt.getexif()


def test_preprocessing_resizes_and_enhances_grayscale_deterministically():
    original = Image.new("RGB", (400, 200), (120, 120, 120))
    original.paste((180, 180, 180), (200, 0, 400, 200))
    processed = preprocess_receipt_image(original, max_side=100)

    assert processed.size == (100, 50)
    assert processed.mode == "L"
    assert 0 < processed.getpixel((20, 25)) < 120
    assert 180 < processed.getpixel((80, 25)) < 255
    assert processed.tobytes() == preprocess_receipt_image(original, max_side=100).tobytes()


def test_preprocessing_applies_exif_and_preserves_original():
    original = Image.new("RGB", (40, 20), "red")
    original.getexif()[274] = 6
    original_pixels = original.tobytes()

    processed = preprocess_receipt_image(original, grayscale=False, contrast_factor=1.0)

    assert processed.mode == "RGB"
    assert processed.size == (20, 40)
    assert 274 not in processed.getexif()
    processed.paste("black", (0, 0, *processed.size))
    assert original.size == (40, 20)
    assert original.getexif()[274] == 6
    assert original.tobytes() == original_pixels
