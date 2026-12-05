from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from calcaudit.models import OCRStatus


@dataclass
class OCRResult:
    text: str
    confidence: float
    status: OCRStatus


class OCRAdapter(ABC):
    """Pluggable local OCR backend interface for scanned PDF pages."""

    @abstractmethod
    def ocr_image_bytes(self, image_bytes: bytes) -> OCRResult:
        """Run OCR on raw PNG/JPEG page image bytes."""


class LocalStubOCRAdapter(OCRAdapter):
    """Offline default OCR adapter.

    Attempts local pytesseract if installed; otherwise returns SKIPPED_NO_BACKEND
    so the page is honestly flagged as 'not_verified'.
    """

    def __init__(self, allow_tesseract: bool = True) -> None:
        self.allow_tesseract = allow_tesseract

    def ocr_image_bytes(self, image_bytes: bytes) -> OCRResult:
        if self.allow_tesseract:
            try:
                import io
                import pytesseract
                from PIL import Image

                img = Image.open(io.BytesIO(image_bytes))
                text = pytesseract.image_to_string(img)
                conf = 0.80 if text.strip() else 0.0
                return OCRResult(text=text, confidence=conf, status=OCRStatus.COMPLETED)
            except Exception:
                pass
        return OCRResult(text="", confidence=0.0, status=OCRStatus.SKIPPED_NO_BACKEND)
