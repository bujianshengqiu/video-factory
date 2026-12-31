# VideoFactory · AI 短视频工程化

[打开在线演示](https://bujianshengqiu.github.io/video-factory/) · [独立面试手册 · 岗位职责与回答](https://bujianshengqiu.github.io/video-factory/interview.html) · [拓展题文字版](面试拓展.md)

输入选题或导入分镜，生成中文配音、字幕和 1080 × 1920 视频。分镜编辑器支持替换素材、调整顺序、编辑旁白、浏览器本地草稿以及非覆盖式版本渲染。

**演示路径**　点击第 4 镜，切到修订版，观察标题变化。原片耗时 25.43 秒，修改后复用 5 个视频片段，重新合成用时 9.65 秒。以上是特定机器上的单次记录。Pages 只展示预先制作的样片和交互式讲解，无法在线执行生图或渲染。

![本地编辑器](docs/editor.png)

## 本地试用

Windows 11、Python 3.13 x64、微软雅黑和 Windows 中文桌面语音。双击 offline.cmd，依赖安装完成后访问 http://127.0.0.1:8765 。选择离线示例并提交。完成后在预览下方打开编辑器。也可用 Python 运行。

~~~powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python main.py --web
~~~

- 文案服务可选。仅在选择 AI 时将选题发送到 DeepSeek，使用环境变量 DEEPSEEK_API_KEY 与 VF_MODEL，可能产生费用。不要提交任何密钥或敏感信息。
- 上传获授权的图片或视频，或放入 materials 后建库。没有模型也可以试用关键词检索、语音与剪辑。可选 BGE 模型为 Xenova/bge-small-zh-v1.5 的 onnx/model_quantized.onnx，保存为 models/bge.onnx，并放入 BAAI/bge-small-zh-v1.5 的 tokenizer.json。CLIP 使用 Xenova/clip-vit-base-patch32 的 tokenizer.json、onnx/text_model_quantized.onnx 和 onnx/vision_model_quantized.onnx，文件名前加 clip_ 后放入 models。
- ComfyUI 仅预留固定工作流接口，默认地址 http://127.0.0.1:8188 ，可通过 VF_COMFY_URL 更换。检测到服务后才显示生图选项。本机未完成实际生图验证。
- 运行 python -m unittest -v 可执行测试。依赖本地渲染样本与模型的测试会在缺少文件时跳过。

## 工程路径

Vue 3 → FastAPI → 本地线程池或 Redis / Celery → Windows SAPI 与 FFmpeg。MySQL 保存任务进度和素材索引，文件保存在本机。未配置 VF_PASS 时默认使用本地文件队列。只在受信任的本机运行，未经身份认证的接口不要对外开放。

可选队列模式需要预先配置 MySQL 8（127.0.0.1:13326，库 videofactory、用户 vf，具备建表和读写权限）及 Redis（127.0.0.1:16399）。示例适配器读取同一环境变量 VF_PASS。设置后先运行 python -c "import backend;backend.init()"，然后在两个共享同一项目目录和环境变量的终端分别运行 python -m celery -A backend:celery worker -P solo -c 1 与 python main.py --web。仓库排除了实际部署脚本、凭据、模型、日志与个人运行目录。

本项目是工程原型。素材标签和模型结果需人工复核。飞书、CRM、智能客服和合规审核属于扩展设计。Vue 的许可见 Vue-LICENSE。
