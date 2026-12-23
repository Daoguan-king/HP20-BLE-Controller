"""固件侧协议真相（docs/fw-protocol-truth.md）对应的回归测试。

每条都对应固件里的一条事实（注释给出地址），避免以后按"旧印象"改回去：
- 写命令应答是 1 字节状态码 0=成功 / 1=参数错（0x25B1A、0x3D88A、0x3EDE2、0x18B14）
- 0x03 的 index==3 是空操作（0x258F8-0x258FE）
- 0x09 读蓝牙名是两阶段：第 1 次不回帧（0x18976-0x189A0）
- 回流焊电源前提 100W/140W（更新日志 V1.7 + 固件 0x3DC3A）
- payload[5] 是常量 2（0x3CF4C/0x3D182）
"""
import os
os.environ.setdefault("HP20_LANG", "zh_CN")  # 测试断言中文文案；固定语言，避免随主机语言漂移
import unittest

import framing
import hp20_commands as hc
from test_device import DeviceCase


class TestWriteAck(DeviceCase):
    """写命令的成功判据必须是应答码 0，而不是"有应答"。"""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.device.open(handshake_delay=0)

    async def test_ack_zero_is_success(self):
        self.assertTrue(await self.device.set_thermostat(hc.TARGET_INDEX, 120))

    async def test_ack_one_is_failure(self):
        self.transport.reply_queue[hc.CMD_SET_THERMOSTAT] = [
            hc.response_frame(hc.CMD_SET_THERMOSTAT, b"\x01")]
        self.assertFalse(await self.device.set_thermostat(hc.TARGET_INDEX, 120))
        self.assertTrue(any("设备拒绝" in m for m in self.logs), self.logs)

    async def test_write_cmds_cover_the_five_setters(self):
        self.assertEqual(hc.WRITE_CMDS, frozenset((
            hc.CMD_SET_THERMOSTAT, hc.CMD_SET_PREHEAT, hc.CMD_SET_REFLOW,
            hc.CMD_SET_NAME, hc.CMD_SET_REPAIR)))
        self.assertEqual(hc.ACK_OK, 0)


class TestTwoStageName(DeviceCase):
    """0x09 第一次不回帧：单发一次必然超时，read_name 必须按固件语义连发两次。"""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.device.open(handshake_delay=0)

    async def test_two_stage_sends_twice_and_returns_name(self):
        self.assertEqual(await self.device.read_name(), "HP20")
        # 阶段 1 只写不等（固件不回帧），阶段 2 才等应答 —— 两帧都必须发出
        self.assertEqual(self.transport.cmds().count(hc.CMD_GET_NAME), 2)

    async def test_stage_two_silent_reports(self):
        self.transport.drop[hc.CMD_GET_NAME] = 2        # 两帧都不回（模组未就绪）
        self.assertIsNone(await self.device.read_name())
        self.assertTrue(any("阶段 2 无应答" in m for m in self.logs), self.logs)


class TestIndexThreeIsNoop(unittest.TestCase):
    """固件 0x258FC：index==3 直接走成功出口，写它等于什么都没做 —— 必须在发帧前拦住。"""

    def test_frame_rejects_index_three(self):
        with self.assertRaises(ValueError):
            hc.frame_set_thermostat(3, 200)

    def test_other_indices_still_work(self):
        for index in (0, 1, 2, 4):
            payload = framing.parse_frame(hc.frame_set_thermostat(index, 200)).payload
            self.assertEqual(hc.parse_set_thermostat(payload), (index, 200))


class TestReflowPowerGate(unittest.TestCase):
    """更新日志 V1.7：<100W 设备直接拒绝回流；<140W 只提示。"""

    def test_under_100_blocked(self):
        allowed, msg = hc.reflow_power_gate(65)
        self.assertFalse(allowed)
        self.assertIn("100", msg)

    def test_between_100_and_140_warns(self):
        allowed, msg = hc.reflow_power_gate(120)
        self.assertTrue(allowed)
        self.assertIn("140", msg)

    def test_140_and_above_clean(self):
        self.assertEqual(hc.reflow_power_gate(140), (True, ""))
        self.assertEqual(hc.reflow_power_gate(200), (True, ""))

    def test_unknown_power_does_not_block(self):
        self.assertEqual(hc.reflow_power_gate(None), (True, ""))


class TestCompoundStartHeating(DeviceCase):
    """HP-03/HP-04：0x05 + 0x03 必须是**一条复合事务**。

    - 中途插「停止加热」必须被忙拒（否则 0x05[3] 停热后 0x03 又把目标写回去 → 停止被撤销）
    - 0x03 失败时设备**已在按预设加热**，结果要能区分"部分成功"
    """

    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.device.open(handshake_delay=0)
        await self.device.read_presets()

    async def test_stop_is_busy_rejected_between_frames(self):
        import asyncio
        self.transport.reply_delay = 0.05          # 让 0x05 的应答慢一点，好插队
        task = asyncio.create_task(self.device.start_heating(1, 150))
        await asyncio.sleep(0.01)                 # 此时 0x05 已发出、正等应答
        self.assertFalse(await self.device.stop_heating(), "停止加热不该插进复合事务")
        self.assertGreaterEqual(self.device.stats.busy_rejects, 1)
        result = await task
        self.assertTrue(result)
        cmds = self.transport.cmds()
        # 只有复合事务自己的 0x05（启动）+ 0x03（自定义目标）；被拒的"停止"没有发出
        self.assertEqual(cmds.count(hc.CMD_SET_PREHEAT), 1, cmds)
        self.assertEqual(cmds.count(hc.CMD_SET_THERMOSTAT), 1, cmds)
        self.assertEqual(cmds[-1], hc.CMD_SET_THERMOSTAT, cmds)

    async def test_custom_failure_reports_partial(self):
        self.transport.reply_queue[hc.CMD_SET_THERMOSTAT] = [
            hc.response_frame(hc.CMD_SET_THERMOSTAT, b"\x01")]      # 设备拒绝 0x03
        result = await self.device.start_heating(1, 150)
        self.assertTrue(result, "挡位已选中：设备确实在按预设加热，不能整体判失败")
        self.assertTrue(result.partial)
        self.assertIn("自定义目标未下发", result.message)

    async def test_channel_failure_is_total(self):
        self.transport.reply_queue[hc.CMD_SET_PREHEAT] = [
            hc.response_frame(hc.CMD_SET_PREHEAT, b"\x01")]
        result = await self.device.start_heating(1, 150)
        self.assertFalse(result)
        self.assertFalse(result.partial)


if __name__ == "__main__":
    unittest.main()