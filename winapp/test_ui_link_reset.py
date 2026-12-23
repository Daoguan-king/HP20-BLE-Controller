"""HP-01 / HP-02 回归测试（Lead 审计 P0）。

HP-01：「自定义目标」曾经走 _int_or_none，绕过 40–350℃ 校验，pack_i16(-1)=0xFFFB 原样下发。
HP-02：断开/掉线只清功率条，大字读数与 diag 保留上一帧，界面会显示"设备还热着"。
"""
import os
os.environ.setdefault("HP20_LANG", "zh_CN")  # 测试断言中文文案；固定语言，避免随主机语言漂移
import unittest

import hp20_commands as hc


def status(supply=140, output=11, mode=2, state=0x02, temp=62, target=60):
    return hc.parse_realtime(hc.build_realtime_payload(
        current_temp=temp, supply_power_w=supply, output_power_w=output,
        target_temp=target, channel_or_stage=0, mode=mode, w2=0x04B2,
        input_voltage_raw=200, output_state_raw=state))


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


class TestDisconnectClearsReadouts(unittest.TestCase):
    def setUp(self):
        self.root, self.app = _app_or_skip(self)
        self.submitted = []
        if self.app is not None:
            self.app._submit = lambda fn, *a, **kw: self.submitted.append((fn, a, kw)) or True

    def tearDown(self):
        if getattr(self, "app", None) is not None:
            try:
                self.app._on_close()
            except Exception:  # noqa: BLE001
                pass

    def test_link_down_clears_all_readouts(self):
        self.app._on_status(status())
        self.root.update()
        self.assertEqual(self.app.cur_var.get(), "62 ℃")
        self.assertIn("加热", self.app.mode_var.get())

        self.app._set_link(False, "未连接")
        self.root.update()
        self.assertEqual(self.app.cur_var.get(), "--.-")
        self.assertEqual(self.app.tgt_var.get(), "--.-")
        self.assertEqual(self.app.mode_var.get(), "未连接")
        self.assertNotIn("62", self.app.heat_var.get())
        self.assertNotIn("62", self.app.diag_var.get())
        self.assertEqual(self.app.link_var.get(), "未连接")

    def test_link_up_does_not_touch_readouts(self):
        self.app._on_status(status())
        self.root.update()
        self.app._set_link(True, "已连接")
        self.assertEqual(self.app.cur_var.get(), "62 ℃")


    def test_rescan_connect_blocked_while_connecting(self):
        """HP-05：连接流程在跑时不能再起一套（否则 conn._task 只留最后一个，取消只能取消一套）。"""
        self.app._connecting = True
        self.submitted.clear()
        self.app._on_rescan_connect()
        self.assertEqual(self.submitted, [])
        self.assertTrue(self.app.tip_var.get())

    def test_auto_connect_blocked_while_connecting(self):
        self.app._connecting = True
        self.submitted.clear()
        self.app._auto_connect()
        self.assertEqual(self.submitted, [])

    def test_apply_scan_does_not_clear_connecting(self):
        """扫描只是连接流程的一段：它不该把 _connecting 清掉，否则按钮会骗人。"""
        self.app._connecting = True
        self.app._apply_scan([])
        self.assertTrue(self.app._connecting)

    def test_rescan_connect_marks_connecting(self):
        self.app._connecting = False
        self.app.conn.state = "idle"
        self.submitted.clear()
        self.app._on_rescan_connect()
        self.assertEqual(len(self.submitted), 1)
        self.assertTrue(self.app._connecting)

    def test_custom_target_rejects_out_of_range(self):
        self.app.custom_target_var.set(True)
        for bad in ("-1", "5000", "39", "abc"):
            self.submitted.clear()
            self.app.target_var.set(bad)
            self.app._on_start_heating()
            self.assertEqual(self.submitted, [], f"{bad!r} 不该发帧")
            self.assertTrue(self.app.tip_var.get(), "应给出提示")

    def test_custom_target_accepts_valid_value(self):
        self.app.custom_target_var.set(True)
        self.app.target_var.set("88")
        self.submitted.clear()
        self.app._on_start_heating()
        self.assertEqual(len(self.submitted), 1, "合法值必须下发")
        fn, args, _kw = self.submitted[0]
        self.assertEqual(args, (0, 88))     # channel, target_c


if __name__ == "__main__":
    unittest.main()