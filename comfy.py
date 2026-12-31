"""Only submit a fixed text-to-image graph to the configured ComfyUI."""
import io,json,os,re,secrets,time
from urllib.request import Request,urlopen
from urllib.parse import urlencode
from urllib.error import HTTPError
from PIL import Image
from production import ROOT

URL=os.getenv("VF_COMFY_URL","http://127.0.0.1:8188").rstrip("/")
IMAGES=ROOT/"generated"
IMAGES.mkdir(exist_ok=True)

def call(path,data=None,timeout=15,raw=False):
    req=Request(URL+path,json.dumps(data).encode() if data is not None else None,headers={"Content-Type":"application/json"})
    try:
        with urlopen(req,timeout=timeout) as r:
            if raw:return r.read(25*1024*1024)
            return json.load(r)
    except HTTPError as e:
        raise RuntimeError(e.read(500).decode(errors="replace")) from e

def models():
    return call("/object_info/CheckpointLoaderSimple",timeout=4)["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"][0]

def graph(model,prompt,seed,negative):
    def node(kind,**inputs):return {"class_type":kind,"inputs":inputs}
    return {
        "1":node("CheckpointLoaderSimple",ckpt_name=model),
        "2":node("CLIPTextEncode",clip=["1",1],text=prompt),
        "3":node("CLIPTextEncode",clip=["1",1],text=negative),
        "4":node("EmptyLatentImage",width=576,height=480,batch_size=1),
        "5":node("KSampler",model=["1",0],seed=seed,steps=20,cfg=7.0,sampler_name="euler",scheduler="normal",positive=["2",0],negative=["3",0],latent_image=["4",0],denoise=1.0),
        "6":node("VAEDecode",samples=["5",0],vae=["1",2]),
        "7":node("SaveImage",images=["6",0],filename_prefix="VideoFactory/scene")
    }

def draw(model,prompt,negative,seed,progress):
    if model not in models():raise ValueError("检查点不可用，请刷新模型列表")
    if seed is None:seed=secrets.randbits(32)
    progress("已提交 ComfyUI")
    pid=call("/prompt",{"prompt":graph(model,prompt,seed,negative)})["prompt_id"]
    start=time.monotonic()
    while time.monotonic()-start<900:
        info=call("/history/"+pid).get(pid)
        if info:
            if info.get("status",{}).get("status_str")=="error":
                errors=[m[1].get("exception_message","") for m in info["status"]["messages"] if m[0]=="execution_error"]
                raise RuntimeError("ComfyUI 生成失败 "+str(errors)[:350])
            image=info["outputs"]["7"]["images"][0]
            data=call("/view?"+urlencode({k:image[k] for k in ("filename","subfolder","type")}),raw=True)
            name=secrets.token_hex(16)+".png"
            with Image.open(io.BytesIO(data)) as im:im.convert("RGB").save(IMAGES/name)
            return dict(name=name,seed=seed,model=model,prompt=prompt,negative=negative)
        progress(f"排队或生图中 · {int(time.monotonic()-start)} 秒")
        time.sleep(1)
    raise TimeoutError("ComfyUI 等待超过 15 分钟，请查看服务日志")

def image_path(name):
    if not re.fullmatch(r"[0-9a-f]{32}\.png",name):raise ValueError("无效生图编号")
    path=IMAGES/name
    if not path.is_file():raise ValueError("生图文件不存在")
    return path
