import argparse
import json
import os
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from api_assets import router
from editor import router as edit_router
from production import DEMO, OUT, ROOT, render, save

if os.getenv("VF_PASS"):
    import backend
else:
    backend = None

OUT.mkdir(exist_ok=True)
pool = ThreadPoolExecutor(max_workers=1)
lock = Lock()
active = set()


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def create(topic, duration, style, ai, script=None):
    if not 1 <= len(topic.strip()) <= 32 or not 30 <= duration <= 60:
        raise ValueError("标题长度 1～32，时长 30～60 秒")
    folder = OUT / (time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8])
    folder.mkdir()
    cfg = {
        "topic": topic,
        "duration": duration,
        "style": style,
        "ai": ai,
        "script": script,
    }
    save(folder / "config.json", cfg)
    save(
        folder / "report.json",
        {"id": folder.name, "topic": topic, "status": "queued", "stage": "排队中"},
    )
    return folder


def estimate(usage):
    """Estimated CNY for one completion, using operator-supplied rates per million."""
    if not usage:
        return None
    try:
        input_rate = float(os.environ["VF_INPUT_CNY"])
        output_rate = float(os.environ["VF_OUTPUT_CNY"])
        return round(
            (
                usage["prompt_tokens"] * input_rate
                + usage["completion_tokens"] * output_rate
            )
            / 1_000_000,
            8,
        )
    except (KeyError, ValueError, TypeError):
        return None


def work(folder):
    cfg = read(folder / "config.json")
    start = time.monotonic()
    report = read(folder / "report.json")
    report.update(
        attempt=report.get("attempt", 0) + 1, cost_cny=None if cfg["ai"] else 0
    )

    def update(stage, status="running"):
        report.update(
            stage=stage, status=status, elapsed=round(time.monotonic() - start, 2)
        )
        save(folder / "report.json", report)
        if backend:
            backend.put(report)

    try:
        render(folder, cfg, update)
        report["usage"] = read(folder / "script.json").get("usage")
        if cfg["ai"] or report["usage"]:
            report["cost_cny"] = estimate(report["usage"])
        update("待人工审核", "done")
    except Exception as e:  # noqa: BLE001 - isolate each job from the rest of the batch
        update(str(e)[:900], "failed")
    finally:
        with lock:
            active.discard(folder.name)
    return report


def enqueue(folder):
    if backend:
        return backend.queue(folder)
    with lock:
        if folder.name in active:
            raise HTTPException(409, "任务正在运行")
        active.add(folder.name)
        return pool.submit(work, folder)


app = FastAPI(docs_url=None, redoc_url=None)
app.include_router(router)
app.include_router(edit_router)


@app.get("/vue.js")
def vue():
    return FileResponse(ROOT / "vue.js", media_type="application/javascript")


app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@app.middleware("http")
async def local(request, call_next):
    if request.method == "POST" and (
        request.headers.get("x-vf") != "local"
        or request.headers.get("sec-fetch-site") == "cross-site"
    ):
        from fastapi.responses import Response

        return Response(status_code=403)
    return await call_next(request)


class Batch(BaseModel):
    topics: list[str] = Field(min_length=1, max_length=10)
    duration: int = Field(ge=30, le=60)
    style: Literal["paper", "night"]
    ai: bool = False
    script: dict | None = None


@app.get("/")
def page():
    return FileResponse(ROOT / "index.html")


@app.get("/jobs")
def jobs():
    if backend:
        return backend.jobs()
    result = []
    for path in sorted(OUT.glob("*/report.json"), reverse=True):
        row = read(path)
        if row["status"] in ("running", "queued") and row["id"] not in active:
            row.update(status="failed", stage="任务已中断，可继续")
        result.append(row)
    return result


@app.post("/jobs")
def submit(batch: Batch):
    if any(not 1 <= len(t.strip()) <= 32 for t in batch.topics):
        raise HTTPException(422, "每个选题限 1～32 字")
    if not batch.ai and not batch.script and batch.topics != [DEMO]:
        raise HTTPException(422, "自定义选题需要启用 AI 或导入分镜")
    if batch.script and (batch.ai or len(batch.topics) != 1):
        raise HTTPException(422, "导入脚本请关闭 AI 并只填一个标题")
    ids = []
    for topic in batch.topics:
        folder = create(
            topic.strip(), batch.duration, batch.style, batch.ai, batch.script
        )
        enqueue(folder)
        ids.append(folder.name)
    return ids


def locate(job):
    if (
        not re.fullmatch(r"[0-9a-f-]+|demo", job)
        or not (OUT / job / "config.json").is_file()
    ):
        raise HTTPException(404)
    return OUT / job


@app.post("/retry/{job}")
def retry(job: str):
    folder = locate(job)
    if read(folder / "report.json")["status"] == "done":
        raise HTTPException(409, "已完成")
    enqueue(folder)
    return job


@app.get("/files/{job}/{name}")
def files(job: str, name: str):
    if name not in (
        "final.mp4",
        "cover.jpg",
        "storyboard.json",
        "report.json",
        "subtitle.ass",
        "script.json",
    ):
        raise HTTPException(404)
    path = locate(job) / name
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--topic", default=DEMO)
    group.add_argument("--batch", help="UTF-8 txt，每行一个选题")
    group.add_argument("--retry")
    group.add_argument("--web", action="store_true")
    parser.add_argument("--script")
    parser.add_argument("--ai", action="store_true")
    parser.add_argument("--duration", type=int, default=45)
    parser.add_argument("--style", choices=["paper", "night"], default="paper")
    args = parser.parse_args()
    if args.web:
        import uvicorn

        uvicorn.run(app, host="127.0.0.1", port=8765)
    else:
        from pathlib import Path

        if args.retry:
            folders = [locate(args.retry)]
        else:
            topics = (
                [args.topic]
                if not args.batch
                else [
                    s.strip()
                    for s in Path(args.batch)
                    .read_text(encoding="utf-8-sig")
                    .splitlines()
                    if s.strip()
                ]
            )
            if not 1 <= len(topics) <= 10 or (args.script and (args.ai or args.batch)):
                parser.error("每批 1～10 条。脚本仅支持单条离线任务")
            folders = [
                create(
                    t,
                    args.duration,
                    args.style,
                    args.ai,
                    read(Path(args.script)) if args.script else None,
                )
                for t in topics
            ]
        failed = False
        for folder in folders:
            print(folder, flush=True)
            result = work(folder)
            print(result, flush=True)
            failed |= result["status"] != "done"
        raise SystemExit(int(failed))
