"""HTTP API for Phase 6: the document library, full-text search, and the AI assistant.
Every route sits behind the session-token guard in app.py."""
from __future__ import annotations

import subprocess

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from ..db import sqlite
from ..providers import llm
from ..services import (
    assistant,
    company,
    concall,
    document_sources,
    documents,
    guidance,
    guidance_grid,
    nl_screen,
)

router = APIRouter(prefix="/api")


def _isin(ident: str) -> str:
    isin = company.resolve_id(ident)
    if not isin:
        raise HTTPException(404, f"No security matches '{ident}'.")
    return isin


def _doc_error(exc: documents.DocumentError) -> HTTPException:
    return HTTPException(400, str(exc))


# ----------------------------------------------------------------------------- library

@router.get("/documents")
def documents_list(isin: str | None = None, doc_type: str | None = None) -> dict:
    return documents.listing(company.resolve_id(isin) if isin else None, doc_type if doc_type in documents.DOC_TYPES else None)


@router.post("/documents/upload")
async def documents_upload(file: UploadFile = File(...), isin: str | None = Form(None), doc_type: str | None = Form(None)) -> dict:
    data = await file.read()
    try:
        return documents.add(data, file.filename or "document.pdf", isin=company.resolve_id(isin) if isin else None,
                             doc_type=doc_type if doc_type in documents.DOC_TYPES else None)
    except documents.DocumentError as exc:
        raise _doc_error(exc) from exc


@router.get("/documents/search")
def documents_search(q: str = Query("", max_length=300), isin: str | None = None, doc_type: str | None = None,
                     doc_id: str | None = None, limit: int = 40) -> dict:
    return documents.search(q, company.resolve_id(isin) if isin else None, doc_type if doc_type in documents.DOC_TYPES else None,
                            doc_id, limit)


@router.get("/documents/{doc_id}")
def documents_one(doc_id: str) -> dict:
    doc = documents.get(doc_id)
    if doc is None:
        raise HTTPException(404, "That document is not in the library.")
    return doc


class DocPatch(BaseModel):
    isin: str | None = None
    doc_type: str | None = None
    title: str | None = Field(None, max_length=200)
    period_end: str | None = None
    period_type: str | None = None


@router.patch("/documents/{doc_id}")
def documents_update(doc_id: str, body: DocPatch) -> dict:
    changes = body.model_dump(exclude_unset=True)
    if changes.get("isin"):
        changes["isin"] = _isin(changes["isin"])
    try:
        return documents.update(doc_id, changes)
    except documents.DocumentError as exc:
        raise _doc_error(exc) from exc


@router.delete("/documents/{doc_id}")
def documents_delete(doc_id: str) -> dict:
    if not documents.delete(doc_id):
        raise HTTPException(404, "That document is not in the library.")
    return {"deleted": True}


@router.get("/documents/{doc_id}/pages/{number}")
def documents_page(doc_id: str, number: int) -> dict:
    try:
        return documents.page(doc_id, number)
    except documents.DocumentError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/documents/{doc_id}/pages/{number}/image")
def documents_page_image(doc_id: str, number: int, scale: float = 1.6) -> Response:
    try:
        png = documents.page_image(doc_id, number, scale)
    except documents.DocumentError as exc:
        raise HTTPException(404, str(exc)) from exc
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@router.get("/documents/{doc_id}/file")
def documents_file(doc_id: str) -> FileResponse:
    try:
        path, doc = documents.file_path(doc_id)
    except documents.DocumentError as exc:
        raise HTTPException(404, str(exc)) from exc
    return FileResponse(path, media_type="application/pdf", filename=doc.get("filename") or path.name)


@router.post("/documents/{doc_id}/open")
def documents_open(doc_id: str) -> dict:
    """Open the stored PDF in the Mac's default PDF viewer (Preview)."""
    try:
        path, _ = documents.file_path(doc_id)
    except documents.DocumentError as exc:
        raise HTTPException(404, str(exc)) from exc
    try:
        subprocess.run(["/usr/bin/open", str(path)], check=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as exc:
        raise HTTPException(500, "The PDF could not be opened on this Mac.") from exc
    return {"opened": True}


@router.get("/documents/{doc_id}/summary")
def documents_summary(doc_id: str) -> dict:
    try:
        out = concall.view(doc_id)
    except documents.DocumentError as exc:
        raise HTTPException(404, str(exc)) from exc
    out["job"] = assistant.running("concall", doc_id=doc_id)
    return out


@router.post("/documents/{doc_id}/summary")
def documents_summarise(doc_id: str) -> dict:
    doc = documents.get(doc_id)
    if doc is None:
        raise HTTPException(404, "That document is not in the library.")
    if doc["status"] != "ready":
        raise HTTPException(400, "This document has no readable text, so it cannot be summarised.")
    already = assistant.running("concall", doc_id=doc_id)
    if already:
        return already
    return assistant.start("concall", lambda progress: concall.summarise(doc_id, progress), doc_id=doc_id)


@router.get("/company/{ident}/documents")
def company_documents(ident: str, refresh: bool = False) -> dict:
    isin = _isin(ident)
    return {"library": documents.listing(isin)["documents"], "exchange": document_sources.available(isin, refresh_annual=refresh)}


class FetchBody(BaseModel):
    keys: list[str] = Field(default_factory=list, max_length=40)


@router.post("/company/{ident}/documents/fetch")
def company_documents_fetch(ident: str, body: FetchBody) -> dict:
    if not body.keys:
        raise HTTPException(400, "Choose at least one filing to fetch.")
    return document_sources.fetch(_isin(ident), body.keys)


# ----------------------------------------------------------------------------- concall guidance

@router.get("/guidance")
def guidance_companies() -> dict:
    return {"companies": guidance.companies()}


@router.get("/guidance/grid")
def guidance_table_many(list: str = Query("read", max_length=40)) -> dict:
    try:
        return guidance_grid.grid(list)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


class QueueBody(BaseModel):
    source: str | None = Field(None, max_length=40)              # a list key, as in /guidance/grid
    companies: list[str] | None = Field(None, max_length=200)
    quarters: int = Field(5, ge=2, le=8)


@router.post("/guidance/queue")
def guidance_queue(body: QueueBody) -> dict:
    """Read a list's companies, or the ones named, in the background."""
    try:
        isins = [_isin(c) for c in body.companies] if body.companies else guidance_grid.members(body.source or "")
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    if not isins:
        raise HTTPException(400, "There is no company in this list.")
    return guidance_grid.start(isins, body.quarters)


@router.post("/guidance/queue/stop")
def guidance_queue_stop() -> dict:
    return {"stopping": guidance_grid.stop()}


@router.put("/guidance/shortlist/{ident}")
def guidance_star(ident: str) -> dict:
    return {"shortlist": guidance_grid.star(_isin(ident), True)}


@router.delete("/guidance/shortlist/{ident}")
def guidance_unstar(ident: str) -> dict:
    return {"shortlist": guidance_grid.star(_isin(ident), False)}


@router.get("/guidance/{ident}")
def guidance_table(ident: str, quarters: int = Query(5, ge=2, le=8)) -> dict:
    isin = _isin(ident)
    return {**guidance.table(isin, quarters), "job": assistant.running("guidance", isin=isin)}


@router.post("/guidance/{ident}")
def guidance_build(ident: str, quarters: int = Query(5, ge=2, le=8)) -> dict:
    isin = _isin(ident)
    return assistant.running("guidance", isin=isin) or assistant.start(
        "guidance", lambda progress: guidance.build(isin, quarters, progress), isin=isin)


# ----------------------------------------------------------------------------- AI assistant

@router.get("/ai/status")
def ai_status() -> dict:
    return llm.engine().status()


@router.post("/ai/start")
def ai_start() -> dict:
    return llm.engine().status(start=True)


class ModelBody(BaseModel):
    model: str = Field(..., min_length=2, max_length=80, pattern=r"^[A-Za-z0-9._:/\-]+$")


@router.put("/ai/model")
def ai_model(body: ModelBody) -> dict:
    sqlite.set_setting("ai_model", body.model)
    return llm.engine().status()


@router.post("/ai/pull")
def ai_pull(body: ModelBody) -> dict:
    try:
        return llm.engine().pull(body.model)
    except llm.LLMUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc


class AskBody(BaseModel):
    question: str = Field(..., min_length=1, max_length=800)
    isin: str | None = None
    doc_id: str | None = None
    mode: str = "auto"


@router.post("/ai/ask")
def ai_ask(body: AskBody) -> dict:
    isin = _isin(body.isin) if body.isin else None
    return assistant.start("ask", lambda progress: assistant.answer(body.question, isin, body.doc_id, body.mode, progress), isin=isin,
                           doc_id=body.doc_id)


class SwotBody(BaseModel):
    isin: str


@router.post("/ai/swot")
def ai_swot(body: SwotBody) -> dict:
    isin = _isin(body.isin)
    return assistant.start("swot", lambda progress: assistant.swot(isin, progress), isin=isin)


@router.get("/ai/jobs/{job_id}")
def ai_job(job_id: str) -> dict:
    j = assistant.job(job_id)
    if j is None:
        raise HTTPException(404, "That request is no longer in memory. Ask again.")
    return j


class ScreenBody(BaseModel):
    text: str = Field(..., min_length=1, max_length=600)


@router.post("/ai/screen")
def ai_screen(body: ScreenBody) -> dict:
    """Plain English -> a screener query. The query is returned, never run."""
    try:
        return nl_screen.translate(body.text)
    except llm.LLMUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("/ai/history")
def ai_history() -> dict:
    return {"items": assistant.history()}


@router.get("/ai/history/{item_id}")
def ai_history_item(item_id: int) -> dict:
    item = assistant.history_item(item_id)
    if item is None:
        raise HTTPException(404, "That answer is no longer stored.")
    return item


@router.delete("/ai/history")
def ai_history_clear() -> dict:
    return {"deleted": assistant.clear_history()}
