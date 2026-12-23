"""非 GUI 端到端自检（--selftest）：在进程内模拟设备上跑通协议 / 时序 / CSV / 重连。

原来整段住在 atk_hp20.py 里（_selftest_async，252 行，全项目最长函数，也是圈复杂度 80
的主要来源）。搬出后行为、输出格式、44 项检查内容与退出码全部保持不变；
唯一的耦合 link_button_states 由调用方注入，避免 selftest <-> atk_hp20 循环导入。
"""
from __future__ import annotations

import asyncio
import os
import tempfile
import time

import framing
import hp20_commands as hc
import i18n
from connection import STATE_CONNECTED, ConnectionManager
from hp20_device import Hp20Device
from logs import make_recorder
from sim_device import SimTransport


async def run_selftest(opts, link_button_states) -> int:
    checks: list[tuple[str, bool, str]] = []

    def check(label: str, ok: bool, info: str = "") -> bool:
        checks.append((label, bool(ok), info))
        print(f"  [{len(checks)}] {label:<24} {'PASS' if ok else 'FAIL'}  {info}")
        return ok

    frames: list[tuple[str, bytes]] = []
    statuses: list[hc.RealtimeStatus] = []
    logs: list[str] = []
    conn_events: list[ConnectEvent] = []
    transport = SimTransport(latency=0.01, tick_dt=0.02)
    device = Hp20Device(transport, dev_id=opts.dev_id, family=opts.family,
                        timeout=opts.timeout, tick=0.005, write_gap=opts.gap,
                        poll_interval=0.05, retries=opts.retries)
    device.on_frame = lambda d, b: frames.append((d, b))
    device.on_status = statuses.append
    device.on_system = logs.append
    manager = ConnectionManager(transport, device, scan_timeout=1.0,
                                max_retries=2, backoff=(0.05, 0.1))
    manager.on_event = conn_events.append
    csv_path = os.path.join(tempfile.mkdtemp(prefix="hp20_selftest_"), "curve.csv")
    recorder = make_recorder("full", csv_path)
    compact_path = os.path.join(os.path.dirname(csv_path), "compact.csv")
    compact = make_recorder("compact", compact_path)
    ok_all = True

    print(i18n.t("selftest.title"))
    try:
        ok_all &= check(i18n.t("selftest.scan_connect"), await manager.connect(), manager.state_text())
        info = device.info
        ok_all &= check(i18n.t("selftest.identify"), bool(info and info.is_hp20),
                        f"{info.device_type} 0x{info.dev_header:04X}" if info else i18n.t("selftest.none"))
        ident_tx = next((raw for d, raw in frames
                         if d == "TX" and framing.parse_frame(raw).cmd == hc.CMD_IDENTIFY), b"")
        ok_all &= check(i18n.t("selftest.identify_frame"), framing.to_hex(ident_tx) == "AF 09 02 00 00 46",
                        framing.to_hex(ident_tx) or i18n.t("selftest.none"))
        ident_rx = next((raw for d, raw in frames
                         if d == "RX" and framing.parse_frame(raw).cmd == hc.CMD_IDENTIFY), b"")
        ok_all &= check(i18n.t("selftest.identify_header"), bool(ident_rx) and
                        framing.parse_frame(ident_rx).dev_header == 0xFFFF,
                        framing.to_hex(ident_rx) or i18n.t("selftest.none"))

        presets = await device.read_presets()
        ok_all &= check(i18n.t("selftest.read_presets"), presets is not None, str(presets))
        # ---- 开始加热：先 0x05 选挡位（设备会把目标设成挡位预设），自定义目标在其后覆盖
        mark = len(frames)
        ok_all &= check(i18n.t("selftest.heat_preset_only"), bool(await device.start_heating(0)),
                        i18n.t("selftest.t1_preset"))
        preset_tx = [framing.to_hex(raw) for d, raw in frames[mark:]
                     if d == "TX" and framing.parse_frame(raw).cmd in (hc.CMD_SET_THERMOSTAT,
                                                                      hc.CMD_SET_PREHEAT)]
        ok_all &= check(i18n.t("selftest.heat_preset_only_0x05"), preset_tx == ["AF 09 02 05 01 00 40"],
                        " → ".join(preset_tx) or i18n.t("selftest.none"))
        mark = len(frames)
        ok_all &= check(i18n.t("selftest.heat_custom"), bool(await device.start_heating(0, 60)),
                        i18n.t("selftest.t1_override"))
        combo = [framing.to_hex(raw) for d, raw in frames[mark:]
                 if d == "TX" and framing.parse_frame(raw).cmd in (hc.CMD_SET_THERMOSTAT,
                                                                  hc.CMD_SET_PREHEAT)]
        ok_all &= check(i18n.t("selftest.heat_custom_order"),
                        combo == ["AF 09 02 05 01 00 40", "AF 09 02 03 03 04 3C 00 00"],
                        " → ".join(combo) or i18n.t("selftest.none"))
        ack = next((raw for d, raw in frames
                    if d == "RX" and framing.parse_frame(raw).cmd == hc.CMD_SET_THERMOSTAT), b"")
        ok_all &= check(i18n.t("selftest.write_ack_payload"), bool(ack) and len(
            framing.parse_frame(ack).payload) >= hc.ACK_MIN_PAYLOAD,
                        framing.to_hex(ack) or i18n.t("selftest.none"))

        t0 = time.monotonic()
        last = None
        while time.monotonic() - t0 < 2.0:
            await asyncio.sleep(0.03)
            cur = device.status
            if cur is not None and cur is not last:
                last = cur
                recorder.record(cur)
                compact.record(cur)
        st = device.status
        ok_all &= check(i18n.t("selftest.read_realtime"), st is not None and len(statuses) > 3,
                        i18n.t("selftest.n_frames", n=len(statuses)))
        first_temp = statuses[0].current_temp if statuses else 0
        ok_all &= check(i18n.t("selftest.temp_from_payload"), bool(st and st.current_temp > first_temp),
                        f"{first_temp}℃ → {st.current_temp}℃" if st else i18n.t("selftest.none"))
        ok_all &= check(i18n.t("selftest.voltage_field"),
                        bool(st and st.voltage_text == "27.8V"),
                        f"raw={st.input_voltage_raw} -> {st.voltage_text}" if st else i18n.t("selftest.none"))
        ok_all &= check(i18n.t("selftest.target_field"), bool(st and st.target_temp == 60),
                        f"target={st.target_temp}" if st else i18n.t("selftest.none"))
        ok_all &= check(i18n.t("selftest.mode_map"), bool(st and st.mode in (0, 1, 2, 3, 4, 8)),
                        f"mode={st.mode} {st.mode_name}·{st.slot_text}" if st else i18n.t("selftest.none"))
        ok_all &= check(i18n.t("selftest.output_state_byte"),
                        bool(st and st.output_state_text in (
                            i18n.t("state.idle"), i18n.t("state.heating"))),
                        st.output_state_text if st else i18n.t("selftest.none"))
        ok_all &= check(i18n.t("selftest.timer_pack"),
                        bool(st and (st.timer_text == "OFF" or ":" in st.timer_text)),
                        f"{st.timer_text}  W2=0x{st.w2:04X}={st.w2}s" if st else i18n.t("selftest.none"))
        ok_all &= check(i18n.t("selftest.timer_label"),
                        bool(st and st.timer_label in (
                            i18n.t("timer.heating"), i18n.t("timer.sleep"))),
                        f"{st.timer_label} {st.timer_text}" if st else i18n.t("selftest.none"))
        ok_all &= check(i18n.t("selftest.power_percent"),
                        bool(st and 0 <= st.power_percent <= 100),
                        st.power_percent_text if st else i18n.t("selftest.none"))
        ok_all &= check(i18n.t("selftest.no_fan_field"),
                        bool(st and not hasattr(st, "fan_on") and not hasattr(st, "fan_text")),
                        i18n.t("selftest.no_fan_info"))
        ok_all &= check(i18n.t("selftest.power_fields"),
                        bool(st and st.supply_power_w == 140
                             and st.output_power_w >= 0),
                        i18n.t("selftest.power_info", out=st.power_text, sup=st.supply_text) if st else i18n.t("selftest.none"))

        # ---- L 阶段 bug：W2 每秒在变，轮询绝不能补读 0x04/0x0C
        mark_poll = len(frames)
        await asyncio.sleep(1.6)
        poll_cmds = [framing.parse_frame(raw).cmd for d, raw in frames[mark_poll:]
                     if d == "TX"]
        hit = [c for c in poll_cmds if c in (hc.CMD_GET_THERMOSTAT, hc.CMD_GET_REPAIR)]
        ok_all &= check(i18n.t("selftest.poll_no_param_reads"), not hit,
                        i18n.t("selftest.poll_ok", n=len(poll_cmds)) if not hit
                        else i18n.t("selftest.poll_bad", hit=hit))

        # ---- 停止加热（默认路径）：0x05 [3] 选 T4 停止通道
        mark = len(frames)
        ok_all &= check(i18n.t("selftest.stop_heating"), await device.stop_heating(), "0x05 [3]")
        stop_tx = [framing.to_hex(raw) for d, raw in frames[mark:]
                   if d == "TX" and framing.parse_frame(raw).cmd == hc.CMD_SET_PREHEAT]
        ok_all &= check(i18n.t("selftest.stop_frame"), stop_tx[:1] == ["AF 09 02 05 01 03 3D"],
                        stop_tx[0] if stop_tx else i18n.t("selftest.none"))
        await asyncio.sleep(0.6)
        stopped = device.status
        ok_all &= check(i18n.t("selftest.stop_state"),
                        bool(stopped and stopped.output_power_w == 0
                             and stopped.target_temp == 0),
                        stopped.summary() if stopped else i18n.t("selftest.none"))
        ok_all &= check(i18n.t("selftest.stop_fallback"),
                        framing.to_hex(hc.frame_stop_by_target())
                        == "AF 09 02 03 03 04 00 00 3C",
                        "0x03 index=4 temp=0")

        curve = [120, 20, 150, 30, 200, 15, 80, 40]
        ok_all &= check(i18n.t("selftest.write_reflow"), await device.write_reflow(curve))
        ok_all &= check(i18n.t("selftest.read_reflow"), await device.read_reflow() == curve, str(curve))
        params = [100, 10, 130, 20, 160, 30, 190, 40]
        ok_all &= check(i18n.t("selftest.write_repair"), await device.write_repair(params))
        ok_all &= check(i18n.t("selftest.read_repair"), await device.read_repair() == params)
        ok_all &= check(i18n.t("selftest.read_name"), await device.read_name() == "HP20",
                        str(device.device_name))

        # ---- 断线自动重连（用户实测「经常断开」的核心用例）
        before = len(statuses)
        transport.simulate_disconnect(i18n.t("selftest.sim_disconnect"))
        await asyncio.sleep(0.05)
        saw_reconnect = False
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            if manager.state == STATE_CONNECTED and len(statuses) > before + 2:
                saw_reconnect = True
                break
            await asyncio.sleep(0.05)
        ok_all &= check(i18n.t("selftest.reconnect"), saw_reconnect,
                        i18n.t("selftest.reconnect_info", state=manager.state_text(), n=len(statuses) - before))
        ok_all &= check(i18n.t("selftest.reconnect_handshake"), sum(
            1 for e in conn_events if e.kind.endswith("connect_ok") or e.kind == "connect_ok") >= 2,
                        f"{[e.kind for e in conn_events][-6:]}")
        ok_all &= check(i18n.t("selftest.reconnect_events"), len(manager.recent(20)) >= 3,
                        i18n.t("selftest.n_events", n=len(manager.recent(20))))
    finally:
        rows = recorder.close()
        try:
            await manager.disconnect()
        except Exception:  # noqa: BLE001
            pass

    ok_all &= check(i18n.t("selftest.disconnect"), not transport.is_connected)
    compact_rows = compact.close()
    pct_col = i18n.t("csv.col.pct")
    ok_all &= check(i18n.t("selftest.csv_power_col"), pct_col in recorder.header and rows > 0,
                    i18n.t("selftest.csv_power_info", col=pct_col, rows=rows))
    if rows > 0:
        with open(csv_path, encoding="utf-8-sig") as fh:
            head = fh.readline().strip()
            body = fh.readline().strip()
        ok_all &= check(i18n.t("selftest.csv_data_row"), "," in body and body.split(",")[2] != "",
                        body[:60] + "…")
        ok_all &= check(i18n.t("selftest.csv_header_fields"),
                        pct_col in head and i18n.t("csv.col.cur_temp") in head,
                        head[:60] + "…")
        with open(csv_path, "rb") as fh:
            bom = fh.read(3)
        ok_all &= check(i18n.t("selftest.csv_bom"), bom == b"\xef\xbb\xbf",
                        "EF BB BF")
        with open(compact_path, encoding="utf-8-sig") as fh:
            chead = fh.readline().strip()
            cbody = fh.readline().strip()
        expect_chead = ",".join(i18n.t(k) for k in (
            "csv.col.compact_time", "csv.col.compact_v", "csv.col.compact_a"))
        ok_all &= check(i18n.t("selftest.compact_csv_header"), chead == expect_chead,
                        i18n.t("selftest.compact_info", head=chead, rows=compact_rows))
        ok_all &= check(i18n.t("selftest.compact_csv_row"), cbody.count(",") == 2 and ":" in cbody,
                        cbody or i18n.t("selftest.none"))

    print("\n" + i18n.t("selftest.key_frames"))
    wanted = {hc.CMD_IDENTIFY, hc.CMD_GET_THERMOSTAT, hc.CMD_SET_THERMOSTAT,
              hc.CMD_SET_PREHEAT, hc.CMD_REALTIME}
    seen: set[tuple[str, int]] = set()
    shown = 0
    for direction, raw in frames:
        try:
            cmd = framing.parse_frame(raw).cmd
        except ValueError:
            continue
        if cmd in wanted and (direction, cmd) not in seen:
            seen.add((direction, cmd))
            print(f"  {direction} {framing.to_hex(raw)}")
            shown += 1
        if shown >= 8:
            break
    print("\n" + i18n.t("selftest.conn_events"))
    for event in manager.recent(20):
        print("  " + event.format())

    tx = sum(1 for d, _ in frames if d == "TX")
    rx = sum(1 for d, _ in frames if d == "RX")
    print("\n" + i18n.t("selftest.stats", tx=tx, rx=rx, dev=device.stats))
    if logs:
        print(i18n.t("selftest.last_msg", msg=logs[-1]))
    # ---- M 阶段：计时判据放宽（设备上报值可能大于面板设置值）
    ok_all &= check(i18n.t("selftest.timer_format"),
                    hc.format_timer(1600) == "25:00"
                    and hc.format_timer(1280) == "20:00"
                    and hc.format_timer(1229) == "19:13"
                    and hc.format_timer(0x29BF) == "OFF",
                    f"1600->{hc.format_timer(1600)} 1280->{hc.format_timer(1280)} "
                    f"1229->{hc.format_timer(1229)} 0x29BF->{hc.format_timer(0x29BF)}")

    # ---- M 阶段：连接总预算（三段全失败也不许闷头重试）
    budget_mgr = ConnectionManager(transport, device, address="AA:BB:CC:DD:EE:FF",
                                   scan_timeout=0.4, find_timeout=0.4,
                                   connect_timeout=0.4, max_retries=3,
                                   backoff=(0.1, 0.2, 0.4), total_budget=0.9)
    budget_events: list = []
    budget_mgr.on_event = budget_events.append
    b_start = time.monotonic()
    budget_ok = await budget_mgr.connect()
    b_spent = time.monotonic() - b_start
    hint_ok = (any(e.kind == "give_up" and bool(e.detail) for e in budget_events)
               and getattr(budget_mgr, "budget_exhausted", False))
    ok_all &= check(i18n.t("selftest.connect_budget"),
                    (not budget_ok) and b_spent <= 1.3 and hint_ok,
                    i18n.t("selftest.budget_info", spent=b_spent, hint=i18n.t("selftest.hint_present") if hint_ok else i18n.t("selftest.hint_missing")))

    ok_all &= check(i18n.t("selftest.link_button_states"),
                    link_button_states(False) == ("normal", "disabled")
                    and link_button_states(False, True) == ("normal", "disabled")
                    and link_button_states(True) == ("disabled", "normal"),
                    i18n.t("selftest.linkbtn_info"))
    passed = sum(1 for _, ok, _ in checks if ok)

    print(i18n.t("selftest.result", status="PASS" if ok_all else "FAIL", passed=passed, total=len(checks)))
    return 0 if ok_all else 1
