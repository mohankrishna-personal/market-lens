"""Excel template routes: upload with a preview, corrections, default, download, and the filled export.
Behind the same token guard as every other /api route."""
from __future__ import annotations

import json

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..services import excel_template as xt
from ..services.company import resolve_id

router = APIRouter(prefix="/api")


def _run(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except xt.NotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except xt.TemplateError as exc:
        raise HTTPException(422, str(exc)) from exc


async def _upload(file: UploadFile) -> bytes:
    data = await file.read(xt.MAX_UPLOAD + 1)
    if len(data) > xt.MAX_UPLOAD:
        raise HTTPException(413, "This file is larger than 25 MB. A template should hold your layout, not years of raw data.")
    if not data:
        raise HTTPException(422, "The file is empty.")
    return data


def _overrides(text: str | None) -> dict | None:
    if not text:
        return None
    try:
        value = json.loads(text)
    except ValueError as exc:
        raise HTTPException(422, "The corrections sent with the file could not be read.") from exc
    if not isinstance(value, dict):
        raise HTTPException(422, "The corrections sent with the file could not be read.")
    return value


def _attachment(data: bytes, filename: str, media: str) -> Response:
    return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/templates")
def templates_list() -> dict:
    return {"templates": xt.list_templates(), "max_templates": xt.MAX_TEMPLATES, "max_upload_mb": xt.MAX_UPLOAD // (1024 * 1024),
            "info_sheet": xt.INFO_SHEET, "sheet_names": ["Data Sheet", "Data", "ML Data"]}


@router.post("/templates/preview")
async def templates_preview(file: UploadFile = File(...), sheet: str | None = Form(default=None),
                            overrides: str | None = Form(default=None)) -> dict:
    """What this workbook would do as a template. Nothing is stored."""
    data = await _upload(file)
    return _run(xt.preview, data, file.filename or "template.xlsx", sheet or None, _overrides(overrides))


@router.post("/templates")
async def templates_create(file: UploadFile = File(...), name: str | None = Form(default=None),
                           sheet: str | None = Form(default=None), overrides: str | None = Form(default=None),
                           make_default: bool = Form(default=False)) -> dict:
    data = await _upload(file)
    return _run(xt.create, data, file.filename or "template.xlsx", name, sheet or None, _overrides(overrides), make_default)


@router.get("/templates/{tid}")
def templates_detail(tid: int) -> dict:
    return _run(xt.detail, tid)


class TemplateUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    sheet: str | None = Field(default=None, max_length=64)
    rows: dict[str, str | None] | None = None            # row number -> line item | "clear" | null (leave alone) | "auto"
    kinds: dict[str, str] | None = None                  # header row number -> "A" | "Q" | "auto"


@router.put("/templates/{tid}")
def templates_update(tid: int, body: TemplateUpdate) -> dict:
    if body.name is not None and not body.name.strip():
        raise HTTPException(422, "Give the template a name.")
    return _run(xt.update, tid, body.name, body.sheet, body.rows, body.kinds)


class DefaultBody(BaseModel):
    default: bool = True


@router.post("/templates/{tid}/default")
def templates_default(tid: int, body: DefaultBody | None = None) -> dict:
    return {"templates": _run(xt.set_default, tid, body.default if body else True)}


@router.delete("/templates/{tid}")
def templates_delete(tid: int) -> dict:
    _run(xt.delete, tid)
    return {"deleted": True, "templates": xt.list_templates()}


@router.get("/templates/{tid}/file")
def templates_file(tid: int) -> Response:
    """The workbook exactly as it was uploaded."""
    return _attachment(*_run(xt.original, tid))


@router.get("/company/{ident}/export-template/{tid}.xlsx")
def company_export_template(ident: str, tid: int, basis: str | None = None) -> Response:
    """The template filled with this company's figures (the standard export's sibling)."""
    isin = resolve_id(ident)
    if not isin:
        raise HTTPException(404, f"No security matches '{ident}'.")
    return _attachment(*_run(xt.export, tid, isin, basis if basis in ("C", "S") else None))
