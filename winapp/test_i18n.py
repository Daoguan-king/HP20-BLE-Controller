"""i18n 自检：两份 lang 表键集/占位符一致、代码里用到的键都存在、语言探测与回退。"""
import io
import json
import os
import pathlib
import re
import string
import tempfile
import unittest

import i18n

HERE = pathlib.Path(__file__).resolve().parent
LANG_DIR = HERE / "lang"
CJK = re.compile(r"[\u4e00-\u9fff]")


def _load(lang: str) -> dict:
    return json.loads((LANG_DIR / f"{lang}.json").read_text(encoding="utf-8"))


def _fields(text: str) -> set:
    out = set()
    for _lit, field, _spec, _conv in string.Formatter().parse(text):
        if field:
            out.add(field.split(".")[0].split("[")[0])
    return out


class TestCatalogs(unittest.TestCase):
    def setUp(self):
        self.zh = _load("zh_CN")
        self.en = _load("en")

    def test_same_keys_both_languages(self):
        self.assertEqual(set(self.zh), set(self.en))

    def test_values_non_empty_strings(self):
        for lang, cat in (("zh_CN", self.zh), ("en", self.en)):
            for key, val in cat.items():
                self.assertIsInstance(val, str, key)
                self.assertTrue(val.strip(), f"{lang}:{key} 是空串")

    def test_placeholders_match(self):
        for key in self.zh:
            self.assertEqual(_fields(self.zh[key]), _fields(self.en[key]),
                             f"占位符不一致: {key}")

    def test_english_has_no_cjk(self):
        bad = [k for k, v in self.en.items() if CJK.search(v)]
        self.assertEqual(bad, [], f"英文表里混进了中文: {bad[:5]}")

    def test_unknown_placeholders_do_not_raise(self):
        # 模板里没有的 kw 被忽略：t() 只在给 kw 时 format，多余参数不该炸
        i18n.init("zh_CN")
        self.assertEqual(i18n.t("bar.csv_idle", unused=1), "CSV: 未记录")


class TestKeysUsedInCode(unittest.TestCase):
    def _scan(self):
        import ast
        keys = set()
        for path in sorted(HERE.glob("*.py")):
            if path.name.startswith("test_") or path.name == "i18n.py":
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr == "t" and isinstance(node.func.value, ast.Name)
                        and node.func.value.id == "i18n" and node.args):
                    arg = node.args[0]
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        keys.add(arg.value)
        return keys

    def test_every_literal_t_key_exists(self):
        zh, en = _load("zh_CN"), _load("en")
        used = self._scan()
        self.assertGreater(len(used), 300)
        self.assertEqual(sorted(k for k in used if k not in zh), [])
        self.assertEqual(sorted(k for k in used if k not in en), [])

    def test_dynamic_key_tables_exist(self):
        import hp20_commands as hc
        zh, en = _load("zh_CN"), _load("en")
        dynamic = set(hc.FIELD_KEYS.values())
        dynamic |= {f"group.repair.{s}" for s in ("debond", "delam", "lam", "reball")}
        dynamic |= {f"csv.col.{s}" for s in (
            "time", "iso", "cur_temp", "tgt_temp", "power", "supply", "pct", "voltage",
            "mode", "mode_name", "channel", "output_state", "w2", "timer")}
        dynamic |= {f"repair.label.{s}.{k}" for s in ("debond", "delam", "lam", "reball")
                    for k in ("temp", "time")}
        for key in sorted(dynamic):
            self.assertIn(key, zh)
            self.assertIn(key, en)


class TestLanguageDetection(unittest.TestCase):
    def setUp(self):
        self._env = os.environ.get("HP20_LANG")
        self._state = dict(i18n._state)
        self._dir = os.environ.get("HP20_LANG_DIR")

    def tearDown(self):
        for name, val in (("HP20_LANG", self._env), ("HP20_LANG_DIR", self._dir)):
            if val is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = val
        i18n._state.clear()
        i18n._state.update(self._state)

    def test_normalize(self):
        self.assertEqual(i18n.normalize_lang("zh-CN"), "zh_CN")
        self.assertEqual(i18n.normalize_lang("zh-Hans-CN"), "zh_CN")
        self.assertEqual(i18n.normalize_lang("en-US"), "en")
        self.assertEqual(i18n.normalize_lang("en"), "en")
        self.assertIsNone(i18n.normalize_lang("fr-FR"))
        self.assertIsNone(i18n.normalize_lang(""))

    def test_env_override_detected(self):
        os.environ["HP20_LANG"] = "en"
        self.assertEqual(i18n.detect_language(), "en")
        os.environ["HP20_LANG"] = "zh-CN"
        self.assertEqual(i18n.detect_language(), "zh_CN")
        os.environ.pop("HP20_LANG")
        self.assertIn(i18n.detect_language(), i18n.SUPPORTED)

    def test_init_switches_catalog(self):
        self.assertEqual(i18n.init("en"), "en")
        self.assertEqual(i18n.t("mode.heating"), "Heating")
        self.assertEqual(i18n.init("zh_CN"), "zh_CN")
        self.assertEqual(i18n.t("mode.heating"), "加热")
        self.assertEqual(i18n.current_lang(), "zh_CN")

    def test_missing_key_falls_back_to_english_then_key(self):
        i18n.init("zh_CN")
        i18n._state["catalog"].pop("mode.heating")
        self.assertEqual(i18n.t("mode.heating"), "Heating")
        self.assertEqual(i18n.t("no.such.key.at.all"), "no.such.key.at.all")
        self.assertIn("no.such.key.at.all", i18n.missing_keys())

    def test_lang_dir_env_override(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        (tmp / "en.json").write_text(json.dumps({"app.title": "CUSTOM TITLE"}), encoding="utf-8")
        os.environ["HP20_LANG_DIR"] = str(tmp)
        i18n.init("en")
        self.assertEqual(i18n.t("app.title"), "CUSTOM TITLE")
        self.assertEqual(i18n.t("top.scan"), "Scan")     # 该键不在覆盖文件里 -> 回退到包内 en

    def test_bundled_lang_files_found(self):
        dirs = i18n.lang_dirs()
        self.assertTrue(any((d / "zh_CN.json").is_file() for d in dirs))
        self.assertTrue(any((d / "en.json").is_file() for d in dirs))

    def test_saved_language_roundtrip_and_precedence(self):
        """界面手动选的偏好：存 settings.json；显式参数 > 环境变量 > 保存的偏好 > 系统检测。"""
        old = i18n.settings_path
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "settings.json"
            i18n.settings_path = lambda: path
            try:
                self.assertIsNone(i18n.saved_language())
                i18n.save_language("en")
                self.assertEqual(i18n.saved_language(), "en")
                os.environ.pop("HP20_LANG", None)
                self.assertEqual(i18n.init(), "en")          # 保存的偏好生效
                i18n.save_language("zh_CN")
                self.assertEqual(i18n.init(), "zh_CN")
                os.environ["HP20_LANG"] = "en"
                self.assertEqual(i18n.init(), "en")          # 环境变量压过偏好
                self.assertEqual(i18n.init("zh_CN"), "zh_CN")  # 显式参数压过环境变量
                os.environ.pop("HP20_LANG", None)
                i18n.save_language(None)                    # 跟随系统：删掉偏好
                self.assertIsNone(i18n.saved_language())
                self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {})
                self.assertIn(i18n.init(), i18n.SUPPORTED)
            finally:
                i18n.settings_path = old
                i18n.init("zh_CN")

    def test_saved_language_ignores_corrupt_file(self):
        old = i18n.settings_path
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "settings.json"
            i18n.settings_path = lambda: path
            try:
                path.write_text("{not json", encoding="utf-8")
                self.assertIsNone(i18n.saved_language())
                i18n.save_language("en")                     # 能覆盖坏文件
                self.assertEqual(i18n.saved_language(), "en")
            finally:
                i18n.settings_path = old
                i18n.init("zh_CN")


if __name__ == "__main__":
    unittest.main()
