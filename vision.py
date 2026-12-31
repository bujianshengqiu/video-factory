"""Local CLIP zero-shot tagging. Labels are suggestions, not factual claims."""

from functools import lru_cache
import numpy as np
from PIL import ImageOps, Image
from production import ROOT

LABELS = {
    "ocean sunset": "海上日落",
    "sandy beach": "沙滩",
    "mountains": "山脉",
    "forest": "森林",
    "blue sky and clouds": "蓝天白云",
    "river or lake": "河流湖泊",
    "flowers": "花卉",
    "farmland": "农田",
    "city skyline": "城市天际线",
    "street at night": "城市夜景",
    "buildings": "建筑",
    "highway": "公路",
    "car": "汽车",
    "airplane": "飞机",
    "train": "火车",
    "coffee beans": "咖啡豆",
    "cup of coffee": "咖啡杯",
    "tea": "茶饮",
    "food dish": "美食",
    "fruit": "水果",
    "kitchen": "厨房",
    "refrigerator": "冰箱",
    "glass jar": "玻璃罐",
    "doctor in a white coat": "医生",
    "hospital room": "医院",
    "medicine pills": "药片",
    "toothbrush": "牙刷",
    "dentist": "牙医",
    "laboratory": "实验室",
    "person talking to camera": "人物口播",
    "hands holding an object": "手部特写",
    "family": "家庭",
    "crowd": "人群",
    "office meeting": "办公会议",
    "computer": "电脑",
    "mobile phone": "手机",
    "camera": "相机",
    "open book": "书本",
    "person exercising": "运动健身",
    "bedroom": "卧室",
    "living room": "客厅",
    "dog": "狗",
    "cat": "猫",
    "factory machinery": "工厂设备",
    "cardboard boxes": "纸箱",
    "warehouse": "仓库",
    "abstract graphic design": "抽象图形",
    "text on a slide": "文字卡片",
    "illustrated landscape": "风景插画",
    "chart or diagram": "图表",
    "black screen": "黑屏",
}
DIR = ROOT / "models"


def normalize(x):
    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-8)


@lru_cache
def setup():
    import onnxruntime as ort
    from tokenizers import Tokenizer

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 3

    def load(kind):
        return ort.InferenceSession(
            str(DIR / f"clip_{kind}_model_quantized.onnx"),
            opts,
            providers=["CPUExecutionProvider"],
        )

    tokenizer = Tokenizer.from_file(str(DIR / "clip_tokenizer.json")).compile()
    text = load("text")
    vectors = []
    for label in LABELS:
        ids = tokenizer.encode("a photo of " + label).ids
        values = {
            "input_ids": np.asarray([ids], dtype=np.int64),
            "attention_mask": np.ones((1, len(ids)), dtype=np.int64),
        }
        vectors.append(
            text.run(None, {x.name: values[x.name] for x in text.get_inputs()})[0][0]
        )
    return load("vision"), normalize(np.array(vectors))


def classify(image):
    if not (DIR / "clip_vision_model_quantized.onnx").exists():
        return []
    model, words = setup()
    im = ImageOps.fit(image, (224, 224), method=Image.Resampling.BICUBIC)
    x = (np.asarray(im) / 255.0 - [0.48145466, 0.4578275, 0.40821073]) / [
        0.26862954,
        0.26130258,
        0.27577711,
    ]
    v = model.run(None, {"pixel_values": x.transpose(2, 0, 1)[None].astype("float32")})[
        0
    ]
    scores = words @ normalize(v[0])
    top = np.argsort(-scores)[:2]
    return [
        list(LABELS.values())[i]
        for i in top
        if scores[i] >= max(0.19, scores[top[0]] - 0.022)
    ]
