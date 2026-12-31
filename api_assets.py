import os
import re
import shutil
from pathlib import Path

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import FileResponse

from library import CACHE, LIB, TYPES, catalog, index, search

router = APIRouter()


@router.get("/assets")
def assets(q: str = ""):
    rows = search(q[:160], catalog())
    state = "本机索引"
    if os.getenv("VF_PASS"):
        from backend import redis

        state = (redis.get("scan_state") or b"").decode()
    return dict(
        items=[
            {k: v for k, v in row.items() if k not in ("embedding", "visual_vector")}
            for row in rows
        ],
        state=state,
        vm=bool(os.getenv("VF_PASS")),
    )


@router.post("/scan")
def scan():
    if not os.getenv("VF_PASS"):
        return index()
    import backend

    if backend.redis.set("scanning", 1, nx=True, ex=1800):
        backend.redis.set("scan_state", "正在建库")
        backend.scan.delay()
    return True


@router.post("/upload")
def upload(file: UploadFile):
    name = file.filename or ""
    if (
        not re.fullmatch(r"[^<>:/\\|?*\x00-\x1f\"]{1,120}", name)
        or Path(name).suffix.lower() not in TYPES
    ):
        raise HTTPException(422, "需要图片或视频")
    if file.size and file.size > 500 * 1024**2:
        raise HTTPException(413, "素材超过 500 MB")
    try:
        with (LIB / name).open("xb") as out:
            shutil.copyfileobj(file.file, out)
    except FileExistsError:
        raise HTTPException(409, "同名文件已存在")
    return name


@router.get("/thumb/{uid}")
def thumb(uid: str):
    if not re.fullmatch("[0-9a-f]{64}", uid) or not (CACHE / (uid + ".jpg")).exists():
        raise HTTPException(404)
    return FileResponse(CACHE / (uid + ".jpg"))
