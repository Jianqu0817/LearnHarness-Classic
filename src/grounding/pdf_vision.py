"""Render grounded PDF pages and reusable region snapshots."""

from __future__ import annotations

import hashlib
import json
import math
import re
import struct
import zlib
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import TYPE_CHECKING, Any, Iterator

from .document_store import GroundingDocument, GroundingService, SensitivePathGuard

if TYPE_CHECKING:
    import pypdfium2 as pdfium

PdfBounds = tuple[float, float, float, float]

# PDFium may not be called concurrently, even for different documents.
_PDFIUM_LOCK = Lock()
_MAX_DPI = 300
_MAX_BITMAP_EDGE = 4096
_MAX_BITMAP_PIXELS = 8_000_000
_RENDER_CACHE_VERSION = 2


def resolve_pdf_source(grounding: GroundingService, doc_id: str) -> tuple[GroundingDocument, Path]:
    # GroundingService can fall back to a JSON filename assembled from the ID.
    if not re.fullmatch(r"[A-Za-z0-9_-]+", doc_id):
        raise ValueError("无效的来源文档 ID。")
    document = grounding.get_document(doc_id)
    if document is None:
        raise FileNotFoundError(f"未找到来源文档：{doc_id}")
    if not document.source_path:
        raise ValueError("来源文档没有本地 PDF。")
    source_path = SensitivePathGuard.check_path(document.source_path)
    if source_path.suffix.lower() != ".pdf":
        raise ValueError("来源文档不是 PDF。")
    if not source_path.is_file():
        raise FileNotFoundError(f"来源 PDF 不存在：{doc_id}")
    return document, source_path


@contextmanager
def _open_pdf(source: Path | bytes) -> Iterator[pdfium.PdfDocument]:
    import pypdfium2 as pdfium

    try:
        with pdfium.PdfDocument(source) as pdf:
            yield pdf
    except pdfium.PdfiumError as exc:
        raise ValueError("无法读取或渲染来源 PDF。") from exc


def extract_pdf_text(source: Path | bytes, page: int | None = None) -> list[str]:
    """Extract one or all text layers with the renderer's already installed decoder."""
    from pypdfium2 import PdfiumError

    with _PDFIUM_LOCK, _open_pdf(source) as pdf:
        pages = [page - 1] if page is not None else range(len(pdf))
        texts = []
        for index in pages:
            try:
                with closing(pdf[index]) as pdf_page, closing(pdf_page.get_textpage()) as text_page:
                    texts.append(text_page.get_text_bounded())
            except PdfiumError:
                if page is not None:
                    raise
                # Some truncated PDFs still have readable pages. Preserve their original page numbers.
                texts.append("")
        return texts


def pdf_page_count(source: Path) -> int:
    with _PDFIUM_LOCK, _open_pdf(source) as pdf:
        return len(pdf)


def _png_chunk(kind: bytes, data: bytes | bytearray) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def _encode_png(bitmap: pdfium.PdfBitmap) -> bytes:
    # PDFium provides RGB bytes; its PIL adapter needs a separate dependency.
    pixels = memoryview(bitmap.buffer).cast("B")
    row_bytes = bitmap.width * 3
    encoder = zlib.compressobj()
    compressed = bytearray()
    for offset in range(0, bitmap.stride * bitmap.height, bitmap.stride):
        compressed.extend(encoder.compress(b"\0"))  # Unfiltered PNG scanline.
        compressed.extend(encoder.compress(pixels[offset : offset + row_bytes]))
    compressed.extend(encoder.flush())
    header = struct.pack(">IIBBBBB", bitmap.width, bitmap.height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", compressed)
        + _png_chunk(b"IEND", b"")
    )


def _render_scale(width: float, height: float, dpi: int) -> float:
    if not (math.isfinite(width) and math.isfinite(height) and width > 0 and height > 0):
        raise ValueError("PDF 页面尺寸无效。")
    scale = dpi / 72
    pixel_width, pixel_height = math.ceil(width * scale), math.ceil(height * scale)
    ratio = min(
        _MAX_BITMAP_EDGE / pixel_width,
        _MAX_BITMAP_EDGE / pixel_height,
        math.sqrt(_MAX_BITMAP_PIXELS / (pixel_width * pixel_height)),
    )
    if ratio >= 1:
        return scale
    # PDFium rounds dimensions upward. Round the budget downward before converting to its scale.
    width_limit = max(1, math.floor(pixel_width * ratio))
    height_limit = max(1, math.floor(pixel_height * ratio))
    return min((width_limit - 0.5) / width, (height_limit - 0.5) / height)


def _crop_margins(page: pdfium.PdfPage, bounds: PdfBounds, scale: float) -> PdfBounds:
    """Translate a top-left selection to PDFium's left/bottom/right/top margins."""
    x0, y0, x1, y1 = bounds
    width = math.ceil(page.get_width() * scale)
    height = math.ceil(page.get_height() * scale)
    left, right = math.floor(x0 * width), width - math.ceil(x1 * width)
    top, bottom = math.floor(y0 * height), height - math.ceil(y1 * height)

    # PDFium applies ceil(margin * scale); aim inside each chosen pixel to
    # avoid floating-point rounding adding a pixel to the margin.
    def to_points(pixels: int) -> float:
        return (pixels - 0.5) / scale if pixels else 0.0

    return to_points(left), to_points(bottom), to_points(right), to_points(top)


class PdfVisionService:
    """PDF metadata and one-based page rendering for grounded local sources."""

    def __init__(self, grounding: GroundingService, data_dir: Path) -> None:
        self.grounding = grounding
        self.snapshots_dir = Path(data_dir) / "snapshots"

    def get_meta(self, doc_id: str) -> dict[str, Any]:
        from pypdfium2 import PdfiumError

        document, source_path = resolve_pdf_source(self.grounding, doc_id)
        with _PDFIUM_LOCK, _open_pdf(source_path) as pdf:
            pages = []
            page_count = len(pdf)
            for index in range(page_count):
                try:
                    width, height = pdf.get_page_size(index)
                except PdfiumError:
                    continue  # A missing page cannot make every other page unviewable.
                pages.append({"page": index + 1, "width": width, "height": height})
        return {"doc_id": doc_id, "title": document.title, "page_count": page_count, "pages": pages}

    def render_page(self, doc_id: str, page: int, dpi: int = 150) -> Path:
        return self._render(doc_id, page, dpi, bounds=None)

    def crop_region(
        self, doc_id: str, page: int, bbox: PdfBounds, dpi: int = 200
    ) -> dict[str, Any]:
        if not isinstance(bbox, (list, tuple)) or len(bbox) != 4 or any(
            type(coordinate) not in (int, float) for coordinate in bbox
        ):
            raise ValueError("bbox 必须包含四个数值：[x0, y0, x1, y1]。")
        x0, y0, x1, y1 = bbox
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            raise ValueError("bbox 须满足 0 ≤ x0 < x1 ≤ 1 且 0 ≤ y0 < y1 ≤ 1。")
        bounds = (float(x0), float(y0), float(x1), float(y1))

        snapshot = self._render(doc_id, page, dpi, bounds=bounds)
        with snapshot.open("rb") as image:
            image.seek(16)  # The PNG IHDR stores width and height at byte 16.
            width, height = struct.unpack(">II", image.read(8))
        return {
            "snapshot_id": snapshot.stem,
            "image_url": f"/api/grounding/snapshots/{snapshot.name}",
            "page": page,
            "bbox": list(bounds),
            "width": width,
            "height": height,
        }

    def _render(self, doc_id: str, page: int, dpi: int, bounds: PdfBounds | None) -> Path:
        if type(page) is not int or page < 1:
            raise ValueError("页码必须是正整数。")
        if type(dpi) is not int or not 1 <= dpi <= _MAX_DPI:
            raise ValueError(f"DPI 必须为 1 到 {_MAX_DPI} 的整数。")
        _, source_path = resolve_pdf_source(self.grounding, doc_id)
        with _PDFIUM_LOCK:
            source = source_path.read_bytes()
            cache_key = hashlib.sha256(json.dumps([_RENDER_CACHE_VERSION, page, dpi, bounds]).encode() + b"\0")
            cache_key.update(source)
            snapshot = self.snapshots_dir / f"{cache_key.hexdigest()}.png"
            if snapshot.is_file():
                return snapshot

            with _open_pdf(source) as pdf:
                from pypdfium2.raw import FPDFBitmap_BGR

                if page > len(pdf):
                    raise ValueError(f"页码须介于 1 和 {len(pdf)} 之间。")
                pdf_page = pdf[page - 1]  # Closed with its parent PDF.
                scale = _render_scale(pdf_page.get_width(), pdf_page.get_height(), dpi)
                crop = _crop_margins(pdf_page, bounds, scale) if bounds is not None else (0, 0, 0, 0)
                bitmap = pdf_page.render(
                    scale=scale, crop=crop, force_bitmap_format=FPDFBitmap_BGR,
                    rev_byteorder=True, limit_image_cache=True,
                )
                try:
                    png = _encode_png(bitmap)
                finally:
                    bitmap.close()

            self.snapshots_dir.mkdir(parents=True, exist_ok=True)
            # A snapshot becomes visible only after its PNG is complete.
            with NamedTemporaryFile(dir=self.snapshots_dir, delete_on_close=False) as temporary:
                temporary.write(png)
                temporary.close()
                Path(temporary.name).replace(snapshot)
        return snapshot
