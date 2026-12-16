import io
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from copilot.cli import main


class GenerateCliTest(unittest.TestCase):
    def test_generate_uses_deepseek_with_automatic_references(self):
        # 老配置存在时，生成入口仍使用 DeepSeek 的官方地址和固定模型。
        env = {
            "COPILOT_API_BASE": "https://unused.example/v1",
            "COPILOT_MODEL": "unused-model",
            "COPILOT_API_KEY": " ",
            "DEEPSEEK_API_KEY": " deepseek-example-key ",
        }
        result = SimpleNamespace(stage=Mock(), job=SimpleNamespace(opers=[], actions=[]), warnings=[])
        with TemporaryDirectory() as directory, patch.dict(os.environ, env, clear=True), redirect_stdout(io.StringIO()):
            output = Path(directory) / "draft.json"
            with (
                patch("copilot.generate.generate_job", return_value=result) as generate,
                patch("copilot.generate.save_generated", return_value=output) as save,
            ):
                self.assertEqual(main(["generate", "1-7", "-o", str(output)]), 0)

        self.assertEqual(generate.call_args.args[0], "1-7")
        options = generate.call_args.kwargs
        self.assertEqual(options["base_url"], "https://api.deepseek.com")
        self.assertEqual(options["model"], "deepseek-flash")
        self.assertEqual(options["api_key"], "deepseek-example-key")
        self.assertEqual(options["reference_paths"], ())
        self.assertEqual(options["reference_ids"], ())
        save.assert_called_once_with(result, output)

    def test_generate_rejects_model_overrides(self):
        for option in ("--base-url", "--model"):
            with self.subTest(option=option), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as rejected:
                    main(["generate", "1-7", option, "other"])
                self.assertEqual(rejected.exception.code, 2)
