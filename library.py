import hashlib
import json
import os
import re
from functools import lru_cache

from PIL import Image, ImageOps, ImageStat

from vision import classify
from production import LIB, ROOT, run, save

CACHE = ROOT / "catalog"
CACHE.mkdir(exist_ok=True)
LIB.mkdir(exist_ok=True)
TYPES = {".jpg", ".png", ".jpeg", ".mov", ".mp4"}


@lru_cache
def encoder():
    import onnxruntime as ort
    from tokenizers import Tokenizer

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    model = ort.InferenceSession(
        str(ROOT / "models/bge.onnx"), opts, providers=["CPUExecutionProvider"]
    )
    tok = Tokenizer.from_file(str(ROOT / "models/tokenizer.json"))
    tok = tok.compile()
    return model, tok


def vector(text):
    if not (ROOT / "models/bge.onnx").exists():
        return []
    import numpy as np

    model, tok = encoder()
    ids = tok.encode(text[:160])
    data = {
        "input_ids": [ids.ids],
        "attention_mask": [ids.attention_mask],
        "token_type_ids": [ids.type_ids],
    }
    a = model.run(
        None,
        {k.name: np.asarray(data[k.name], dtype=np.int64) for k in model.get_inputs()},
    )[0]
    v = a[0, 0] if a.ndim == 3 else a[0]
    return (v / max(np.linalg.norm(v), 1e-8)).tolist()


def catalog():
    if os.getenv("VF_PASS"):
        from backend import db

        with db() as c:
            c.execute("SELECT info FROM assets")
            return [json.loads(r[0]) for r in c.fetchall()]
    f = CACHE / "index.json"
    return json.loads(f.read_text(encoding="utf8")) if f.exists() else []


def index():
    rows = {}
    for f in sorted(LIB.iterdir()):
        if f.suffix.lower() not in TYPES or not f.is_file() or f.is_symlink():
            continue
        with f.open("rb") as src:
            uid = hashlib.file_digest(src, "sha256").hexdigest()
        if uid in rows:
            rows[uid]["copies"].append(f.name)
            continue
        video = f.suffix.lower() in (".mp4", ".mov")
        cover = CACHE / (uid + ".jpg")
        if video:
            run(
                CACHE,
                "-i",
                f,
                "-vf",
                "thumbnail=24,scale=640:-2",
                "-frames:v",
                "1",
                cover,
            )
        with Image.open(cover if video else f) as source:
            im = ImageOps.exif_transpose(source).convert("RGB")
            im.thumbnail((640, 640))
        im.save(cover, quality=87)
        gray = im.convert("L")
        r, g, b = ImageStat.Stat(im).mean
        hue = (
            "中性色"
            if max(r, g, b) - min(r, g, b) < 15
            else ("暖色" if r > b else "冷色")
        )
        visual = classify(im)
        tags = [
            *filter(None, re.split(r"[ _，,、.-]+", f.stem)),
            "视频" if video else "图片",
            "横屏"
            if im.width > im.height
            else "竖屏"
            if im.width < im.height
            else "方形",
            hue,
            "明亮" if ImageStat.Stat(gray).mean[0] > 135 else "暗调",
        ]
        pixels = list(gray.resize((9, 8)).get_flattened_data())
        dh = sum((pixels[i] > pixels[i + 1]) << i for i in range(72) if i % 9 != 8)
        similar = next(
            (
                p["name"]
                for p in rows.values()
                if (dh ^ int(p["hash"], 16)).bit_count() <= 5
                and p["tags"][-2:] == tags[-2:]
            ),
            None,
        )
        rows[uid] = dict(
            id=uid,
            name=f.name,
            tags=list(dict.fromkeys(tags + visual)),
            visual=visual,
            hash=hex(dh),
            similar=similar,
            copies=[],
            embedding=vector(" ".join(tags[:-4])),
            visual_vector=vector(" ".join(visual)) if visual else [],
        )
    if os.getenv("VF_PASS"):
        from backend import db

        with db() as c:
            c.connection.begin()
            c.execute("DELETE FROM assets")
            for uid, row in rows.items():
                c.execute("INSERT INTO assets VALUES (%s,%s)", (uid, json.dumps(row)))
            c.connection.commit()
    save(CACHE / "index.json", list(rows.values()))
    return len(rows)


def search(text, rows):
    q = vector(text) if text and rows else []
    result = []
    for row in rows:
        tags = row["tags"]
        score = sum(1 for t in tags if t in text) + sum(
            1 for t in text.split() if t in " ".join(tags)
        )
        if q and row["embedding"]:
            score += max(
                sum(a * b for a, b in zip(q, v))
                for v in [row["embedding"], row.get("visual_vector", [])]
            )
        if not text or score >= 0.53:
            result.append(dict(row, score=round(score, 3)))
    return sorted(result, key=lambda r: -r["score"])


def pick(scene, rows, used):
    query = " ".join(
        [*scene.get("keywords", []), scene["heading"], scene.get("visual_prompt", "")]
    )
    for r in search(query, rows):
        if r["name"] in used or r["similar"] in used:
            continue
        f = LIB / r["name"]
        if f.is_file():
            used.add(f.name)
            return f
    return None
