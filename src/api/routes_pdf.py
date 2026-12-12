"""Grounded PDF page, region, and snapshot endpoints."""

from __future__ import annotations

import re
from contextlib import contextmanager
from typing import TYPE_CHECKING, Annotated, Any, AsyncIterator, Iterator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StrictFloat

from ..grounding.document_store import SensitivePathError
from ..grounding.pdf_vision import PdfVisionService

if TYPE_CHECKING:
    from ..harness.runtime import LearningHarnessRuntime


class PdfCropRequest(BaseModel):
    page: Annotated[int, Field(strict=True, ge=1)]
    bbox: tuple[StrictFloat, StrictFloat, StrictFloat, StrictFloat]


@contextmanager
def _pdf_request() -> Iterator[None]:
    try:
        yield
    except SensitivePathError as exc:
        raise HTTPException(403, str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def create_pdf_router(rt: LearningHarnessRuntime) -> APIRouter:
    async def keep_data_until_response() -> AsyncIterator[None]:
        # A worker can finish rendering after a reset unless the request owns
        # the data until both disk writes and the response have finished.
        with rt.local_data_operation():
            yield

    router = APIRouter(prefix="/api/grounding", dependencies=[Depends(keep_data_until_response)])
    service = PdfVisionService(rt.grounding, rt.data_dir)

    @router.get("/{doc_id}/pdf/meta")
    def pdf_meta(doc_id: str) -> dict[str, Any]:
        with _pdf_request():
            return service.get_meta(doc_id)

    @router.get("/{doc_id}/pdf/pages/{page}", response_class=FileResponse)
    def pdf_page(doc_id: str, page: int) -> FileResponse:
        with _pdf_request():
            return FileResponse(service.render_page(doc_id, page), media_type="image/png")

    @router.post("/{doc_id}/pdf/crop")
    def pdf_crop(doc_id: str, request: PdfCropRequest) -> dict[str, Any]:
        with _pdf_request():
            return service.crop_region(doc_id, request.page, request.bbox)

    @router.get("/snapshots/{snapshot_id}.png", response_class=FileResponse)
    def snapshot_image(snapshot_id: str) -> FileResponse:
        if not re.fullmatch(r"[0-9a-fA-F]{64}", snapshot_id):
            raise HTTPException(422, "截图 ID 必须为 64 位十六进制字符。")
        snapshot = service.snapshots_dir / f"{snapshot_id.lower()}.png"
        if not snapshot.is_file():
            raise HTTPException(404, "未找到截图。")
        return FileResponse(snapshot, media_type="image/png")

    return router
