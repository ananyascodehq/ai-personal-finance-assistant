import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Lock
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image

from backend.receipts.image_processor import load_receipt_image, preprocess_receipt_image
from backend.receipts.ocr_engine import (
    OCRLine,
    OCRResult,
    ReceiptOCREngine,
    ReceiptOCRError,
    ReceiptOCRModelError,
)

ROOT = Path(__file__).resolve().parent.parent
GROCERY_RECEIPT = ROOT / "data" / "test_receipts" / "grocery.png"


@pytest.fixture
def prepared_image():
    return Image.new("L", (100, 60), 255)


def test_wraps_successful_result_and_preserves_order_and_metadata(prepared_image):
    boxes = np.array([
        [[5, 30], [70, 30], [70, 40], [5, 40]],
        [[5, 10], [50, 10], [50, 20], [5, 20]],
    ], dtype=np.float32)
    infer = Mock(return_value=SimpleNamespace(
        txts=("TOTAL", "950.00"), boxes=boxes, scores=(0.875, 0.75),
    ))
    engine = ReceiptOCREngine(engine_factory=lambda: infer)

    result = engine.recognize(prepared_image)

    infer.assert_called_once_with(prepared_image)
    assert result.lines == (
        OCRLine("TOTAL", ((5.0, 30.0), (70.0, 30.0), (70.0, 40.0), (5.0, 40.0)), 0.875),
        OCRLine("950.00", ((5.0, 10.0), (50.0, 10.0), (50.0, 20.0), (5.0, 20.0)), 0.75),
    )
    assert result.raw_text == "TOTAL\n950.00"


@pytest.mark.parametrize("output", [None, SimpleNamespace(txts=None), SimpleNamespace(txts=())])
def test_handles_empty_output(prepared_image, output):
    engine = ReceiptOCREngine(engine_factory=lambda: Mock(return_value=output))
    result = engine.recognize(prepared_image)

    assert result == OCRResult()
    assert result.raw_text == ""


@pytest.mark.parametrize("metadata", [{}, {"boxes": None, "scores": None}])
def test_missing_optional_metadata_is_none(prepared_image, metadata):
    output = SimpleNamespace(txts=("ALDER KITE MARKET",), **metadata)
    engine = ReceiptOCREngine(engine_factory=lambda: Mock(return_value=output))

    assert engine.recognize(prepared_image).lines == (OCRLine("ALDER KITE MARKET"),)


def test_keeps_aligned_metadata_and_omits_mismatched_metadata(prepared_image):
    output = SimpleNamespace(txts=("TOTAL", "950.00"), boxes=[[(2, 3)]], scores=(0.0, None))
    engine = ReceiptOCREngine(engine_factory=lambda: Mock(return_value=output))

    assert engine.recognize(prepared_image).lines == (
        OCRLine("TOTAL", score=0.0),
        OCRLine("950.00"),
    )


def test_import_does_not_load_rapidocr():
    subprocess.run(
        [sys.executable, "-c", (
            "import sys; from backend.receipts.ocr_engine import ReceiptOCREngine; "
            "ReceiptOCREngine(); assert 'rapidocr' not in sys.modules"
        )],
        cwd=ROOT,
        check=True,
    )


def test_initializes_lazily_and_reuses_engine(prepared_image):
    infer = Mock(return_value=SimpleNamespace(txts=("Milk",)))
    factory = Mock(return_value=infer)
    engine = ReceiptOCREngine(engine_factory=factory)
    factory.assert_not_called()

    assert engine.recognize(prepared_image).raw_text == "Milk"
    assert engine.recognize(prepared_image).raw_text == "Milk"

    factory.assert_called_once_with()
    assert infer.call_count == 2


def test_serializes_concurrent_calls_to_one_engine(prepared_image):
    ready = Barrier(3)
    inference_lock = Lock()

    def infer(image):
        assert inference_lock.acquire(blocking=False)
        try:
            return SimpleNamespace(txts=("Milk",))
        finally:
            inference_lock.release()

    factory = Mock(return_value=infer)
    engine = ReceiptOCREngine(engine_factory=factory)

    def recognize():
        ready.wait(timeout=5)
        return engine.recognize(prepared_image).raw_text

    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(recognize) for _ in range(3)]
        assert [future.result() for future in futures] == ["Milk"] * 3
    factory.assert_called_once_with()


def test_handles_initialization_failure_and_can_retry(prepared_image):
    infer = Mock(return_value=SimpleNamespace(txts=("Milk",)))
    factory = Mock(side_effect=[RuntimeError("engine detail"), infer])
    engine = ReceiptOCREngine(engine_factory=factory)

    with pytest.raises(ReceiptOCRError, match=r"^Could not initialize the receipt OCR engine\.$"):
        engine.recognize(prepared_image)
    assert engine.recognize(prepared_image).raw_text == "Milk"
    assert factory.call_count == 2


def test_handles_inference_failure(prepared_image):
    infer = Mock(side_effect=RuntimeError("engine detail"))
    engine = ReceiptOCREngine(engine_factory=lambda: infer)

    with pytest.raises(ReceiptOCRError, match=r"^Could not recognize text in the receipt image\.$"):
        engine.recognize(prepared_image)


def test_rejects_missing_or_changed_models_before_engine_construction(prepared_image, tmp_path, monkeypatch):
    import rapidocr

    constructor = Mock()
    monkeypatch.setattr(rapidocr, "RapidOCR", constructor, raising=False)
    engine = ReceiptOCREngine(model_dir=tmp_path)

    with pytest.raises(ReceiptOCRModelError, match="unreadable or missing"):
        engine.recognize(prepared_image)
    (tmp_path / "PP-OCRv6_det_small.onnx").write_bytes(b"unverified model")
    with pytest.raises(ReceiptOCRModelError, match="failed verification"):
        engine.recognize(prepared_image)
    constructor.assert_not_called()


@pytest.mark.skipif(
    os.environ.get("RUN_RECEIPT_OCR_SMOKE") != "1",
    reason="Set RUN_RECEIPT_OCR_SMOKE=1 to run the local RapidOCR integration test.",
)
def test_real_ocr_grocery_receipt(monkeypatch):
    from rapidocr.utils.download_file import DownloadFile

    def unexpected_download(*args, **kwargs):
        pytest.fail("Receipt OCR must use local models and resources.")

    monkeypatch.setattr(DownloadFile, "run", unexpected_download)
    image = preprocess_receipt_image(load_receipt_image(GROCERY_RECEIPT))
    result = ReceiptOCREngine().recognize(image)

    assert "ALDER KITE MARKET" in result.raw_text
    assert "05/12/2026" in result.raw_text
    assert re.search(r"\bTOTAL\s+950\.00\b", result.raw_text)
    assert all(line.box is not None and line.score is not None for line in result.lines)
