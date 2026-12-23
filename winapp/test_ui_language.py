"""界面语言切换回归（用户反馈 #4）：顶栏语言下拉 -> 保存偏好 -> 就地重建界面。"""
import os
os.environ.setdefault("HP20_LANG", "zh_CN")  # 测试断言中文文案；固定语言，避免随主机语言漂移
import json
import pathlib
import sys
import tempfile
import unittest

import i18n


def _app_or_skip(test):
    import tkinter as tk
    try:
        root = tk.Tk()
    except Exception as exc:  # noqa: BLE001
        test.skipTest(f"没有可用显示: {exc}")
        return None, None
    import atk_hp20 as app_mod
    opts = app_mod.build_parser().parse_args(["--sim"])
    original = app_mod.should_auto_connect
    app_mod.should_auto_connect = lambda _o: False
    try:
        app = app_mod.Hp20App(root, opts)
    finally:
        app_mod.should_auto_connect = original
    root.update()
    return root, app


class TestGuiLanguageSwitch(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_settings = i18n.settings_path
        i18n.settings_path = lambda: pathlib.Path(self._tmp.name) / "settings.json"
        self._state = dict(i18n._state)
        i18n.init("zh_CN")
        self.root, self.app = _app_or_skip(self)

    def tearDown(self):
        if getattr(self, "app", None) is not None:
            try:
                self.app._on_close()
            except Exception:  # noqa: BLE001
                pass
        i18n.settings_path = self._old_settings
        i18n._state.clear()
        i18n._state.update(self._state)
        # 模块级文案常量（MODE_NAMES / COMMAND_NAMES / ...）是全局的：测试切过语言必须重算回来
        if "atk_hp20" in sys.modules:
            sys.modules["atk_hp20"]._refresh_module_texts()
        self._tmp.cleanup()

    def _choose(self, code):
        self.app.lang_var.set(self.app._language_label(code))
        self.app._on_language_selected()
        self.root.update()

    def _settings(self) -> dict:
        p = pathlib.Path(self._tmp.name) / "settings.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}

    def test_switch_to_english_rebuilds_ui(self):
        self.assertEqual(str(self.app.connect_btn.cget("text")), "连接")
        self.app.raw_text.insert("end", "keep-me\n")
        self.app.diag_text.insert("end", "diag-keep\n")
        self.app.preset_vars[1].set("123")
        self.app.target_var.set("88")
        self.app.channel_var.set(2)
        self._choose("en")
        self.assertEqual(i18n.current_lang(), "en")
        self.assertEqual(i18n.saved_language(), "en")
        self.assertEqual(self._settings().get("language"), "en")
        self.assertEqual(str(self.app.connect_btn.cget("text")), "Connect")
        self.assertIn("keep-me", self.app.raw_text.get("1.0", "end"))
        self.assertIn("diag-keep", self.app.diag_text.get("1.0", "end"))
        self.assertEqual(self.app.preset_vars[1].get(), "123")
        self.assertEqual(self.app.target_var.get(), "88")
        self.assertEqual(int(self.app.channel_var.get()), 2)
        self.assertEqual(self.app.lang_var.get(), "English")
        self.assertEqual(str(self.app.lang_box.cget("state")), "readonly")

    def test_switch_back_to_chinese_and_auto(self):
        self._choose("en")
        self.assertEqual(i18n.current_lang(), "en")
        self._choose("zh_CN")
        self.assertEqual(i18n.current_lang(), "zh_CN")
        self.assertEqual(i18n.saved_language(), "zh_CN")
        self.assertEqual(str(self.app.connect_btn.cget("text")), "连接")
        self.assertIn("简体中文", list(self.app.lang_box.cget("values")))
        self._choose("auto")
        self.assertIsNone(i18n.saved_language())
        self.assertEqual(self._settings().get("language"), None)
        self.assertEqual(i18n.current_lang(), "zh_CN")   # 测试环境 HP20_LANG=zh_CN
        self.assertEqual(self.app.lang_var.get(), i18n.t("top.language_auto"))

    def test_button_widths_fit_both_languages(self):
        """截断回归：按钮/标签字符宽度 >= 所有可能文案的显示宽度（如 Cancel connect）。"""
        import atk_hp20 as app_mod
        for lang in ("zh_CN", "en"):
            self._choose(lang)
            pairs = (
                (self.app.connect_btn, ("top.connect", "top.cancel_connect")),
                (self.app.csv_btn, ("monitor.csv_start", "monitor.csv_stop")),
                (self.app.follow_btn, ("raw.pause_follow", "raw.resume_follow")),
                (self.app.parse_sel_btn, ("raw.parse_selected",)),
            )
            for btn, keys in pairs:
                width = int(btn.cget("width"))
                for key in keys:
                    self.assertGreaterEqual(width, app_mod._text_width(i18n.t(key)),
                                            f"{lang}: {key} 被截断")
            self.assertGreaterEqual(int(self.app.lang_box.cget("width")),
                                    max(app_mod._text_width(v)
                                        for v in self.app.lang_box.cget("values")))

    def test_module_text_constants_follow_switch(self):
        """运行期切语言必须连「import 时算好的」文案表一起换（诊断面板的命令名/模式名）。"""
        import re
        import framediag
        import framing
        import hp20_commands as hc
        payload = hc.build_realtime_payload(current_temp=40, supply_power_w=140,
                                            output_power_w=2, target_temp=40,
                                            channel_or_stage=0, mode=2, w2=0x29BF,
                                            input_voltage_raw=278, output_state_raw=2)
        raw = framing.build_frame(hc.CMD_REALTIME, payload, dev_id=0x09, family=0x02,
                                  header=framing.RESP_HEADER)
        self._choose("en")
        self.assertEqual(hc.MODE_NAMES[hc.MODE_HEATING], "Heating")
        self.assertEqual(hc.COMMAND_NAMES[hc.CMD_REALTIME], i18n.t("cmd.name.realtime"))
        text = "\n".join(framediag.render(raw))
        self.assertIsNone(re.search(r"[\u4e00-\u9fff]", text),
                          f"英文诊断里还有中文: {text}")
        self._choose("zh_CN")
        self.assertEqual(hc.MODE_NAMES[hc.MODE_HEATING], "加热")
        self.assertIn("加热", "\n".join(framediag.render(raw)))

    def test_connection_progress_is_not_clipped(self):
        """连接进度文案（含设备名/阶段/地址）不能像以前那样在顶栏里被截断。"""
        long_text = {
            "zh_CN": "①按地址查找并连接成功 HP20 模拟加热台 (AA:BB:CC:DD:EE:FF) … 12s",
            "en": "① Found and connected by address HP20 simulated heater (AA:BB:CC:DD:EE:FF) … 12s",
        }
        for lang in ("zh_CN", "en"):
            self._choose(lang)
            self.app.link_var.set(long_text[lang])
            self.root.update()
            label = self.app.link_label
            self.assertIsNot(label.master, self.app.device_box.master,
                             "连接进度不该挤在顶栏那一行里")
            self.assertGreaterEqual(label.winfo_width(), self.root.winfo_width() - 60,
                                    "状态行应占满整行宽度")
            wrap = int(str(label.cget("wraplength")))
            self.assertLessEqual(wrap, label.winfo_width() + 2,
                                 "换行宽度必须落在标签实际宽度内，否则仍会被截断")
            self.assertGreaterEqual(label.winfo_height() + 2, label.winfo_reqheight(),
                                    "换行后的高度要放得下全部文字")

    def test_diag_cancel_button_fits_english(self):
        self._choose("en")
        found = []
        def walk(w):
            for child in w.winfo_children():
                try:
                    if str(child.cget("text")) == "Cancel reconnect":
                        found.append(child)
                except Exception:  # noqa: BLE001
                    pass
                walk(child)
        walk(self.app.root)
        self.assertTrue(found, "找不到 Cancel reconnect 按钮")
        import atk_hp20 as app_mod
        for btn in found:
            self.assertGreaterEqual(int(btn.cget("width")),
                                    app_mod._text_width("Cancel reconnect"))


if __name__ == "__main__":
    unittest.main()
