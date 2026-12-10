"""Brand kits API (/api/brand).

GET    ""                       all kits + the default kit id
POST   ""                       create a kit {name}
PUT    /{kit_id}                update name / logo placement / caption colours
DELETE /{kit_id}                delete a kit and its uploaded files
POST   /{kit_id}/logo           upload a logo image (PNG/JPG/WebP, <= 5 MB)
POST   /{kit_id}/intro|outro    upload a short video (<= 15 s)
DELETE /{kit_id}/{slot}         remove the logo, intro or outro
GET    /{kit_id}/logo.png       the stored logo (for previews)
"""

import logging
import os
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from app.api.auth import current_user
from app.services import brand as store
from app.services.accounts import CurrentUser
from app.config import AUTH_ENABLED
from app.settings_store import load_server_settings, load_settings, save_settings, save_user_prefs

logger = logging.getLogger(__name__)
router = APIRouter(tags=["brand"])
CHUNK = 1024 * 1024


def _not_found():
    return HTTPException(status_code=404, detail="Brand kit not found")


def _own(kit_id: str, user: CurrentUser) -> None:
    """Someone else's kit behaves exactly like a missing one."""
    if store.get_kit(kit_id, user.id) is None:
        raise _not_found()


def _default_kit(user: CurrentUser):
    kid = load_settings().brand_kit_id
    return kid if store.get_kit(kid, user.id) else None


@router.get("")
def list_kits(user: CurrentUser = Depends(current_user)):
    return {"kits": store.list_kits(user.id), "default_kit_id": _default_kit(user),
            "max_bumper_seconds": store.MAX_BUMPER_SECONDS}


@router.post("")
def create_kit(body: dict, user: CurrentUser = Depends(current_user)):
    try:
        return store.create_kit(str(body.get("name") or "My brand"), user.id)
    except store.BrandError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put("/{kit_id}")
def update_kit(kit_id: str, body: dict, user: CurrentUser = Depends(current_user)):
    _own(kit_id, user)
    try:
        return store.update_kit(kit_id, body)
    except KeyError:
        raise _not_found()
    except (store.BrandError, TypeError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/{kit_id}")
def delete_kit(kit_id: str, user: CurrentUser = Depends(current_user)):
    _own(kit_id, user)
    try:
        store.delete_kit(kit_id)
    except KeyError:
        raise _not_found()
    # don't leave a dangling default (yours, or the server-wide starting one)
    if load_settings().brand_kit_id == kit_id and AUTH_ENABLED:
        save_user_prefs(user.id, {"brand_kit_id": None})
    server = load_server_settings()
    if server.brand_kit_id == kit_id:
        save_settings(server.model_copy(update={"brand_kit_id": None}))
    return {"deleted": kit_id}


@router.post("/{kit_id}/logo")
async def upload_logo(kit_id: str, file: UploadFile = File(...), user: CurrentUser = Depends(current_user)):
    _own(kit_id, user)
    data = await file.read(store.LOGO_MAX_BYTES + 1)
    await file.close()
    try:
        return await run_in_threadpool(store.save_logo, kit_id, data)
    except KeyError:
        raise _not_found()
    except store.BrandError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{kit_id}/{slot}")
async def upload_bumper(kit_id: str, slot: Literal["intro", "outro"], file: UploadFile = File(...),
                        user: CurrentUser = Depends(current_user)):
    _own(kit_id, user)
    ext = os.path.splitext(os.path.basename(file.filename or ""))[1].lower()
    if ext not in store.BUMPER_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Use an MP4, MOV, MKV or WebM video")
    part = store.bumper_part_path(kit_id, slot, ext)
    size = 0
    try:
        with open(part, "wb") as out:
            while chunk := await file.read(CHUNK):
                size += len(chunk)
                if size > store.BUMPER_MAX_BYTES:
                    raise HTTPException(status_code=413, detail="File too large (max 300 MB)")
                await run_in_threadpool(out.write, chunk)
        if size == 0:
            raise HTTPException(status_code=400, detail="The file is empty")
        return await run_in_threadpool(store.accept_bumper, kit_id, slot, part, ext)
    except KeyError:
        raise _not_found()
    except store.BrandError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        await file.close()
        if os.path.exists(part):               # rejected or failed: never keep the .part file
            os.remove(part)


@router.delete("/{kit_id}/{slot}")
def remove_item(kit_id: str, slot: Literal["logo", "intro", "outro"], user: CurrentUser = Depends(current_user)):
    _own(kit_id, user)
    try:
        return store.remove_slot(kit_id, slot)
    except KeyError:
        raise _not_found()


@router.get("/{kit_id}/logo.png")
def get_logo(kit_id: str, user: CurrentUser = Depends(current_user)):
    kit = store.get_kit(kit_id, user.id)
    path = store.file_path(kit.get("logo")) if kit else None
    if not path:
        raise HTTPException(status_code=404, detail="No logo")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-cache"})
