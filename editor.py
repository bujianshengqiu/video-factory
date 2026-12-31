import json,re,uuid,shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

from fastapi import APIRouter,HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel,Field
import comfy
from production import ROOT,LIB,OUT,validate,save

router=APIRouter()
@router.get("/studio")
def studio():return FileResponse(ROOT/"studio.html")

pool=ThreadPoolExecutor(max_workers=1)
TASKS=comfy.IMAGES/"tasks"
TASKS.mkdir(exist_ok=True)

class Drawing(BaseModel):
    model:str=Field(min_length=1,max_length=200)
    prompt:str=Field(min_length=1,max_length=1400)
    negative:str=Field(default="blurry, low quality, text, watermark, logo",max_length=800)
    seed:int|None=Field(default=None,ge=0,le=4294967295)

class Shot(BaseModel):
    heading:str
    lines:list[str]
    keywords:list[str]=Field(default_factory=list,max_length=32)
    visual_prompt:str=Field(default="",max_length=1400)
    source:Literal["card","auto","library","generated"]="card"
    asset:str|None=None
    generation:Drawing|None=None

class Edition(BaseModel):
    scenes:list[Shot]=Field(min_length=1,max_length=16)
    duration:int=Field(ge=30,le=60)
    style:Literal["paper","night"]

def resolve(scene):
    mode=scene.get("source")
    name=scene.get("asset") or ""
    if mode=="generated":return comfy.image_path(name)
    if mode=="library":
        if not name or Path(name).name!=name or re.search(r'[/:\\]',name) or Path(name).suffix.lower() not in {".jpg",".png",".jpeg",".mp4",".mov"}:
            raise ValueError("无效素材")
        file=LIB/name
        if not file.is_file() or file.is_symlink():raise ValueError("找不到素材 "+name)
        return file
    return None

@router.get("/comfy")
def status():
    try:return {"models":comfy.models(),"online":True}
    except Exception:return {"models":[],"online":False}

def generate(task,data):
    def progress(message):save(task,{"status":"running","message":message})
    try:
        result=comfy.draw(**data.model_dump(),progress=progress)
        save(task,{"status":"done","result":result})
    except Exception as exc:
        save(task,{"status":"failed","message":str(exc)[:500]})

@router.post("/comfy")
def start(data:Drawing):
    uid=uuid.uuid4().hex
    task=TASKS/(uid+".json")
    save(task,{"status":"queued","message":"等待生图"})
    pool.submit(generate,task,data)
    return uid

@router.get("/comfy/task/{uid}")
def result(uid:str):
    if not re.fullmatch("[0-9a-f]{32}",uid):raise HTTPException(404)
    path=TASKS/(uid+".json")
    if not path.exists():raise HTTPException(404)
    return json.loads(path.read_text(encoding="utf8"))

@router.get("/generated/{name}")
def generated(name:str):
    try:return FileResponse(comfy.image_path(name))
    except ValueError:raise HTTPException(404)

def original(job):
    if not re.fullmatch(r"[0-9a-f-]+|demo",job) or not (OUT/job/"final.mp4").is_file():raise HTTPException(404)
    return OUT/job

@router.get("/shots/{job}/{i}")
def preview(job:str,i:int):
    file=original(job)/f"card{i}.jpg"
    if not file.is_file():raise HTTPException(404)
    return FileResponse(file)

@router.get("/edit/{job}")
def load(job:str):
    folder=original(job)
    cfg=json.loads((folder/"config.json").read_text(encoding="utf8"))
    scenes=json.loads((folder/"storyboard.json").read_text(encoding="utf8"))
    for s in scenes:
        if s.get("source")!="generated":s["source"]="library" if s.get("asset") else "card"
    return {"scenes":scenes,"duration":cfg["duration"],"style":cfg["style"],"topic":cfg["topic"]}

@router.post("/edit/{job}")
def publish(job:str,data:Edition):
    from main import create,enqueue,read
    parent=original(job)
    scenes=[s.model_dump(exclude_none=True) for s in data.scenes]
    try:
        validate({"scenes":scenes})
        for s in scenes:
            if s["source"] in ("library","generated"):resolve(s)
            else:s.pop("asset",None)
    except ValueError as exc:raise HTTPException(422,str(exc))
    script={"scenes":scenes,"copy":"".join(line for s in scenes for line in s["lines"]),"parent":job}
    cfg=read(parent/"config.json")
    folder=create(cfg["topic"],data.duration,data.style,False,script)
    save(folder/"config.json",dict(read(folder/"config.json"),revision_of=job))
    old=read(parent/"storyboard.json")
    audio={v:parent/f"line{i}.wav" for i,v in enumerate(line for s in old for line in s["lines"])}
    for i,line in enumerate(line for s in scenes for line in s["lines"]):
        if line in audio and audio[line].is_file():shutil.copyfile(audio[line],folder/f"line{i}.wav")
    report=read(folder/"report.json")
    save(folder/"report.json",dict(report,parent=job))
    enqueue(folder)
    return folder.name
