"""Phone access settings (decision 94). Reachable only on the Mac: the phone listener refuses /api/phone."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from ..services import phone

router = APIRouter(prefix="/api")


@router.get("/phone")
def phone_status() -> dict:
    return phone.status()


class PhoneBody(BaseModel):
    enabled: bool
    keep_awake: bool | None = None


@router.put("/phone")
def phone_update(body: PhoneBody, request: Request) -> dict:
    try:
        return phone.set_enabled(request.app, body.enabled, body.keep_awake)
    except RuntimeError as exc:                    # the Keychain refused the key
        raise HTTPException(500, str(exc)) from exc


@router.post("/phone/reset-key")
def phone_reset() -> dict:
    phone.reset_key()
    return phone.status()


@router.get("/phone/qr.svg")
def phone_qr(host: str | None = None) -> Response:
    url = phone.pair_url(host)
    if url is None:
        raise HTTPException(409, "Phone access is off.")
    return Response(phone.qr_svg(url), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


@router.get("/phone/link")
def phone_link(host: str | None = None) -> dict:
    """The pairing link itself (to send to the phone another way). It contains the key: treat it like a password."""
    url = phone.pair_url(host)
    if url is None:
        raise HTTPException(409, "Phone access is off.")
    return {"url": url}
