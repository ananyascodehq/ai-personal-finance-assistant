"""Local receipt text recognition using RapidOCR and ONNX Runtime."""

from collections.abc import Callable
from dataclasses import dataclass
from hashlib import file_digest
from pathlib import Path
from threading import Lock

from PIL import Image

# Default ONNX models and SHA-256 digests from RapidOCR 3.10.0's model manifest.
# The verified recognition model embeds its character dictionary.
_MODELS = (
    (
        "Det", "PP-OCRv6_det_small.onnx",
        "090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f",
    ),
    (
        "Cls", "ch_ppocr_mobile_v2.0_cls_mobile.onnx",
        "e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c",
    ),
    (
        "Rec", "PP-OCRv6_rec_small.onnx",
        "6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884",
    ),
)


class ReceiptOCRError(RuntimeError):
    """Raised when the receipt OCR engine fails to initialize or run."""


class ReceiptOCRModelError(ReceiptOCRError):
    """Raised when a required local model cannot be verified."""


@dataclass(frozen=True)
class OCRLine:
    """One detection with optional box coordinates and a recognition score.

    Coordinates are in pixels relative to the image passed to recognize().
    The score is RapidOCR's text recognition score.
    """

    text: str
    box: tuple[tuple[float, float], ...] | None = None
    score: float | None = None


@dataclass(frozen=True)
class OCRResult:
    """Recognized lines in RapidOCR's output order."""

    lines: tuple[OCRLine, ...] = ()

    @property
    def raw_text(self) -> str:
        """Join recognized texts with newlines."""
        return "\n".join(line.text for line in self.lines)


def _create_rapidocr(model_dir: Path | None):
    import rapidocr

    if model_dir is None:
        model_dir = Path(rapidocr.__file__).resolve().parent / "models"

    params = {"Global.log_level": "error"}
    for stage, filename, expected_digest in _MODELS:
        path = (model_dir / filename).resolve()
        try:
            with path.open("rb") as model_file:
                digest = file_digest(model_file, "sha256").hexdigest()
        except OSError:
            raise ReceiptOCRModelError(
                f"Required local OCR model is unreadable or missing: {filename}"
            ) from None
        if digest != expected_digest:
            raise ReceiptOCRModelError(f"Required local OCR model failed verification: {filename}")
        params[f"{stage}.model_path"] = str(path)
        params[f"{stage}.engine_type"] = rapidocr.EngineType.ONNXRUNTIME

    return rapidocr.RapidOCR(params=params)


class ReceiptOCREngine:
    """Reuse a lazily initialized RapidOCR engine with serialized inference.

    model_dir defaults to the installed RapidOCR package's models directory.
    Pass engine_factory to supply a compatible callable for testing.
    """

    def __init__(
        self,
        *,
        model_dir: str | Path | None = None,
        engine_factory: Callable[[], Callable[[Image.Image], object]] | None = None,
    ) -> None:
        self._model_dir = Path(model_dir) if model_dir is not None else None
        self._engine_factory = engine_factory
        self._engine: Callable[[Image.Image], object] | None = None
        self._lock = Lock()

    def recognize(self, image: Image.Image) -> OCRResult:
        """Recognize text in a prepared grayscale or RGB Pillow image."""
        if not isinstance(image, Image.Image) or image.mode not in {"L", "RGB"}:
            raise TypeError("Pass a preprocessed Pillow image in L or RGB mode.")

        with self._lock:
            if self._engine is None:
                try:
                    self._engine = (
                        _create_rapidocr(self._model_dir)
                        if self._engine_factory is None
                        else self._engine_factory()
                    )
                except ReceiptOCRModelError:
                    raise
                except Exception:
                    raise ReceiptOCRError("Could not initialize the receipt OCR engine.") from None

            try:
                return _read_output(self._engine(image))
            except Exception:
                raise ReceiptOCRError("Could not recognize text in the receipt image.") from None


def _read_output(output: object) -> OCRResult:
    texts = getattr(output, "txts", None)
    if texts is None or len(texts) == 0:
        return OCRResult()

    boxes = getattr(output, "boxes", None)
    scores = getattr(output, "scores", None)
    # Ignore a metadata sequence if it cannot be aligned one-to-one with texts.
    if boxes is None or len(boxes) != len(texts):
        boxes = (None,) * len(texts)
    if scores is None or len(scores) != len(texts):
        scores = (None,) * len(texts)

    lines = tuple(
        OCRLine(
            text=text,
            box=tuple((float(x), float(y)) for x, y in box) if box is not None else None,
            score=float(score) if score is not None else None,
        )
        for text, box, score in zip(texts, boxes, scores)
    )
    return OCRResult(lines)
