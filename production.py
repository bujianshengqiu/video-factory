import json
import os
import re
import shutil
import subprocess
import wave
from pathlib import Path
from urllib.request import Request, urlopen

import imageio_ffmpeg
import pythoncom
from win32com.client import Dispatch

from cards import card

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"
LIB = ROOT / "materials"
FF = imageio_ffmpeg.get_ffmpeg_exe()
DEMO = "手机拍照怎么构图"
LESSON = [
    (
        "先看主体",
        "拍夕阳时，你会把太阳放在正中间吗？",
        "试试换个位置，看看画面有什么变化。",
    ),
    ("打开九宫格", "打开手机相机里的网格线。", "两横两竖，把画面分成九个格子。"),
    ("试试交点", "让太阳落在左上方的交点附近。", "右边留出来的空间，就能装下远山。"),
    (
        "留意视线",
        "再找一条通向远处的小路，或者河流。",
        "让它从画面底部，把目光引向远方。",
    ),
    (
        "摆平地平线",
        "拍水面时，把远处的岸线对齐横线。",
        "按下快门前，再检查一下画面边缘。",
    ),
    (
        "换个位置再拍",
        "同一个地方，分别拍一张居中和偏左的照片。",
        "对比一下，你更喜欢哪一种？",
    ),
]


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)


def plan(topic, duration, ai):
    if not ai:
        if topic != DEMO:
            raise ValueError("自定义选题需启用 AI 或导入脚本")
        return {
            "scenes": [
                {"heading": h, "lines": [a, b], "keywords": [h, "夕阳"]}
                for h, a, b in LESSON
            ]
        }
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise ValueError("未配置 DEEPSEEK_API_KEY")
    instruction = (
        "写中文短视频分镜，只返回 JSON 对象，格式为 "
        '{"scenes":[{"heading":"短标题","lines":["第一句","第二句"],"keywords":["素材关键词","同义词"],"visual_prompt":"详细描述主体、环境、构图、光线和运动的中文画面提示词"}]}。'
        f"共{round(duration / 7)}个镜头，每镜两句各约15字，标题不超过9字。开头提出具体问题，结尾给出可操作建议。"
    )
    payload = {
        "model": os.getenv("VF_MODEL", "deepseek-flash"),
        "thinking": {"type": "disabled"},
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": instruction},
            {"role": "user", "content": topic},
        ],
    }
    req = Request(
        "https://api.deepseek.com/chat/completions",
        json.dumps(payload).encode(),
        {"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    with urlopen(req, timeout=90) as response:
        data = json.load(response)
    result = json.loads(data["choices"][0]["message"]["content"])
    return {
        "scenes": result["scenes"],
        "copy": "".join(line for s in result["scenes"] for line in s["lines"]),
        "usage": data.get("usage"),
        "model": payload["model"],
    }


def validate(script):
    scenes = script["scenes"]
    if not 1 <= len(scenes) <= 16:
        raise ValueError("需要 1 到 16 个分镜")
    for s in scenes:
        keys = s.get("keywords", [])
        if not isinstance(keys, list) or not all(
            isinstance(k, str) and len(k) <= 32 for k in keys
        ):
            raise ValueError("素材关键词必须是短字符串列表")
        if (
            not isinstance(s["heading"], str)
            or not isinstance(s["lines"], list)
            or not 1 <= len(s["lines"]) <= 4
            or not 1 <= len(s["heading"]) <= 12
        ):
            raise ValueError("每镜需 1 至 4 句，标题最长 12 字")
        for line in [s["heading"], *s["lines"]]:
            if (
                not isinstance(line, str)
                or not line.strip()
                or len(line) > 32
                or re.search(r"[{}\\\x00-\x1f]", line)
            ):
                raise ValueError("文本过长或包含特殊字符，请修改脚本")
    return scenes


def speak(lines, folder):
    pythoncom.CoInitialize()
    try:
        voice = Dispatch("SAPI.SpVoice")
        voice.Voice = voice.GetVoices("Language=804").Item(0)
        for i, line in enumerate(lines):
            path = folder / f"line{i}.wav"
            if not path.exists():
                tmp = folder / "recording.wav"
                stream = Dispatch("SAPI.SpFileStream")
                stream.Open(str(tmp), 3)
                try:
                    voice.AudioOutputStream = stream
                    voice.Speak(line, 16)
                finally:
                    stream.Close()
                tmp.replace(path)
            with wave.open(str(path)) as w:
                yield w.getparams(), w.readframes(w.getnframes())
    finally:
        stream = voice = None  # Release SAPI references before COM teardown
        pythoncom.CoUninitialize()


def run(folder, *args):
    p = subprocess.run(
        [FF, "-nostdin", "-loglevel", "error", "-y", *map(str, args)],
        check=False,
        cwd=folder,
        capture_output=True,
        timeout=300,
    )
    if p.returncode:
        raise RuntimeError(p.stderr.decode(errors="replace")[-900:])


def stamp(t):
    cs = round(t * 100)
    return f"0:{cs // 6000:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def match(scene):
    keys = scene.get("keywords", [])
    files = sorted(
        p
        for p in LIB.glob("*")
        if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".mp4", ".mov"}
    )
    scored = [(sum(bool(k) and k in p.stem for k in keys), p) for p in files]
    return max((pair for pair in scored if pair[0]), default=(0, None))[1]


def render(folder, cfg, progress):
    topic, seconds, style = cfg["topic"], cfg["duration"], cfg["style"]
    script = folder / "script.json"
    progress("生成分镜")
    if not script.exists():
        data = cfg.get("script") or plan(topic, seconds, cfg["ai"])
        validate(data)
        save(script, data)
    scenes = validate(json.loads(script.read_text(encoding="utf8")))
    progress("合成中文配音")
    lines = [line for s in scenes for line in s["lines"]]
    lengths = []
    records = list(speak(lines, folder))
    with wave.open(str(folder / "raw.wav"), "wb") as dst:
        for params, pcm in records:
            if not lengths:
                dst.setparams(params)
            dst.writeframes(pcm)
            lengths.append(params.nframes / params.framerate)
    speed = sum(lengths) / seconds
    if not 0.55 <= speed <= 1.65:
        raise ValueError(f"原声 {sum(lengths):.1f} 秒，请调整文案长度或目标时长")
    run(
        folder,
        "-i",
        "raw.wav",
        "-af",
        f"atempo={speed},apad",
        "-t",
        seconds,
        "voice.mp3",
    )
    ass = """[Script Info]
PlayResX: 1080
PlayResY: 1920
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Microsoft YaHei,62,COLOR,0,0,0,-1,0,0,0,100,100,0,0,1,0,0,2,65,65,247,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""".replace("COLOR", "&H00EDFAFF" if style == "night" else "&H00332F16")
    t = 0
    durations = iter(lengths)
    from library import catalog, pick

    rows = catalog()
    used = set()
    clips = []
    parent=cfg.get("revision_of")
    if parent:
        old_folder=OUT/parent
        previous=json.loads((old_folder/"storyboard.json").read_text(encoding="utf8"))
        original_style=json.loads((old_folder/"config.json").read_text(encoding="utf8"))["style"]
    
    for i, s in enumerate(scenes):
        progress(f"渲染镜头 {i + 1}/{len(scenes)}")
        start = t
        for line in s["lines"]:
            end = t + next(durations) / speed
            if len(line) > 16:
                mid = (len(line) + 1) // 2
                breaks = [
                    j + 1
                    for j, c in enumerate(line)
                    if c in "，。？！、" and max(4, len(line) - 16) <= j + 1 <= 16
                ]
                if breaks:
                    mid = min(breaks, key=lambda n: abs(n - mid))
                line = line[:mid] + r"\N" + line[mid:]
            ass += f"Dialogue: 0,{stamp(t)},{stamp(end)},Default,,0,0,0,,{line}\n"
            t = end
        frames = round(t * 25) - round(start * 25)
        from editor import resolve
        if s.get("source","auto")=="auto":
            asset=pick(s,rows,used) if rows else match(s)
        else:
            asset=resolve(s)
            if asset:used.add(asset.name)
        video = asset and asset.suffix.lower() in {".mov", ".mp4"}
        s.update(
            start=round(start, 3), end=round(t, 3), asset=asset.name if asset else None
        )
        clip = f"clip{i}.mp4"
        clips.append("file " + clip)
        if (folder / clip).exists():
            continue
        if parent and len(scenes)==len(previous) and original_style==style:
            old=previous[i]
            same=all(s.get(key)==old.get(key) for key in ("heading","keywords","asset"))
            old_frames=round(old["end"]*25)-round(old["start"]*25)
            if same and frames==old_frames and (old_folder/clip).exists():
                shutil.copyfile(old_folder/clip,folder/clip)
                shutil.copyfile(old_folder/f"card{i}.jpg",folder/f"card{i}.jpg")
                if i==0:shutil.copyfile(old_folder/"cover.jpg",folder/"cover.jpg")
                s["reused_clip"]=True
                continue
        photo = asset
        if video:
            photo = folder / f"still{i}.jpg"
            run(folder, "-i", asset, "-frames:v", 1, photo)
        jpg = f"card{i}.jpg"
        card(folder / jpg, topic, s, i, len(scenes), style, photo, topic == DEMO)
        if not i:
            shutil.copyfile(folder / jpg, folder / "cover.jpg")
        args = ["-i", jpg]
        if video:
            args += ["-stream_loop", "-1", "-i", asset]
            filt = "[1:v]scale=924:756:force_original_aspect_ratio=increase,crop=924:756,setsar=1[fg];[0:v][fg]overlay=78:558"
        else:
            filt = f"zoompan=z='1+0.024*on/{frames}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d={frames}:s=1080x1920:fps=25"
        filt += f",fade=in:d=0.16,fade=out:st={max(0, frames / 25 - 0.16)}:d=0.16"
        run(
            folder,
            *args,
            "-filter_complex",
            filt,
            "-frames:v",
            frames,
            "-an",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-threads",
            4,
            "-crf",
            17,
            "temp.mp4",
        )
        (folder / "temp.mp4").replace(folder / clip)
    save(folder / "storyboard.json", scenes)
    (folder / "subtitle.ass").write_text(ass, encoding="utf-8-sig")
    (folder / "list.txt").write_text("\n".join(clips), encoding="ascii")
    progress("合并画面和字幕")
    run(
        folder,
        "-f",
        "concat",
        "-i",
        "list.txt",
        "-i",
        "voice.mp3",
        "-vf",
        "ass=subtitle.ass",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-threads",
        4,
        "-crf",
        19,
        "-c:a",
        "aac",
        "-movflags",
        "+faststart",
        "draft.mp4",
    )
    (folder / "draft.mp4").replace(folder / "final.mp4")
