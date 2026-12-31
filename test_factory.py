import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import main
import production as vf


class FactoryTests(unittest.TestCase):
    def test_script(self):
        scenes = vf.validate(vf.plan(vf.DEMO, 45, False))
        self.assertEqual(len(scenes), 6)
        for key, value in [
            ("lines", ["{bad}"]),
            ("heading", ""),
            ("keywords", "invalid"),
        ]:
            with self.assertRaises(ValueError):
                vf.validate({"scenes": [{**scenes[0], key: value}]})

    def test_batch(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(main, "OUT", Path(tmp)),
            patch.object(main, "enqueue") as submit,
        ):
            ids = main.submit(
                main.Batch(
                    topics=[f"选题{i}" for i in range(10)],
                    style="night",
                    duration=40,
                    ai=True,
                )
            )
            self.assertEqual(len(set(ids)), 10)
            self.assertEqual(submit.call_count, 10)
            self.assertEqual(len(main.jobs()), 10)

    def test_retry(self):
        with TemporaryDirectory() as tmp, patch.object(main, "OUT", Path(tmp)):
            job = main.create(vf.DEMO, 45, "night", False)

            def renderer(folder, cfg, progress):
                vf.save(folder / "script.json", {})

            with patch.object(main, "render", side_effect=RuntimeError("test failure")):
                self.assertEqual(main.enqueue(job).result()["status"], "failed")
            with patch.object(main, "render", renderer):
                result = main.enqueue(job).result()
                self.assertEqual((result["status"], result["attempt"]), ("done", 2))

    @unittest.skipUnless((vf.OUT / "demo/final.mp4").exists(), "需要离线样片")
    @patch("library.catalog", return_value=[])
    def test_media(self, _catalog):
        demo = vf.OUT / "demo"
        self.assertEqual(
            json.loads((demo / "storyboard.json").read_text(encoding="utf8"))[-1][
                "end"
            ],
            45,
        )
        with TemporaryDirectory() as tmp, patch.object(vf, "LIB", Path(tmp)):
            folder = Path(tmp)
            shutil.copy(demo / "clip0.mp4", folder / "海面.mp4")
            shutil.copy(demo / "cover.jpg", folder / "月亮.jpg")
            script = vf.plan(vf.DEMO, 45, False)
            for scene in script["scenes"]:
                scene["keywords"] = ["测试"]
            script["scenes"][0]["keywords"] = ["海面"]
            script["scenes"][1]["keywords"] = ["月亮"]
            for f in demo.glob("line*.wav"):
                shutil.copy(f, folder / f.name)
            vf.render(
                folder,
                {
                    "topic": "合成测试",
                    "style": "night",
                    "duration": 45,
                    "script": script,
                    "ai": False,
                },
                print,
            )
            meta = next(vf.imageio_ffmpeg.read_frames(str(folder / "final.mp4")))
            self.assertEqual(meta["size"], (1080, 1920))
            self.assertEqual(meta["audio_codec"], "aac")
            self.assertAlmostEqual(meta["duration"], 45, delta=0.1)
            scenes = main.read(folder / "storyboard.json")
            self.assertEqual([s["asset"] for s in scenes[:2]], ["海面.mp4", "月亮.jpg"])


class CatalogTests(unittest.TestCase):
    @unittest.skipUnless((vf.ROOT/"catalog/sample.mp4").exists() and (vf.ROOT/"models/bge.onnx").exists(),"需本地模型与测试素材")
    def test_index_and_retrieval(self):
        import library

        with (
            TemporaryDirectory() as tmp,
            patch.object(library, "LIB", Path(tmp)),
            patch.object(library, "CACHE", Path(tmp) / "cache"),
        ):
            library.CACHE.mkdir()
            for name in ("海景_晚霞.mp4", "重复.mp4"):
                shutil.copy(vf.ROOT / "catalog/sample.mp4", Path(tmp) / name)
            self.assertEqual(library.index(), 1)
            rows = library.catalog()
            self.assertEqual(len(rows[0]["copies"]), 1)
            self.assertEqual(len(rows[0]["embedding"]), 512)
            self.assertTrue(rows[0]["visual"])
            self.assertTrue(library.search("海边日落", rows))
            self.assertFalse(library.search("厨房咖啡豆", rows))
            used = set()
            scene = {"heading": "海边日落"}
            self.assertTrue(library.pick(scene, rows, used))
            self.assertIsNone(library.pick(scene, rows, used))
