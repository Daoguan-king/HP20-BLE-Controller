# HP20 BLE Controller (Windows)

**English** | [简体中文](README-zh.md)

An **unofficial** Windows desktop controller for the ALIENTEK / 正点原子 **HP20** heating platform, written in Python (bleak + Tkinter).

> **Disclaimer**
> This project is **not affiliated with, endorsed by, or sponsored by** 广州市星翼电子科技有限公司 (ALIENTEK / 正点原子).
> It contains no vendor code, firmware, manual text or artwork. Protocol information here consists of byte layouts,
> field meanings and timing facts obtained by interoperability analysis of publicly available hardware behaviour.
> Use at your own risk; for commercial use, consult a lawyer.

## Features

- BLE scan / connect / **automatic reconnect** / **cancelable connect** (three-stage: cached address → direct address → rescan)
- Live monitoring: single chart with **dual Y axes** (temperature left, power right), hover crosshair readout, time-based X axis
- Heating control: channel selection T1–T3, custom target temperature, **start / stop** (stop = T4 stop channel, same as the official app)
- Reflow profile and repair-parameter read/write, device name read/write, **reset to factory defaults**
- Raw frame console with pause/resume auto-scroll, and a **diagnostic panel** that decodes any frame byte-by-byte (also lets you pin any frame from the console)
- CSV logging (full 14-column / compact 3-column) and **lossless PNG/SVG chart export**
- Input validation everywhere (temperatures 40–350 ℃; per-field limits for reflow/repair taken from the device manual)
- **Multilingual UI**: follows the Windows preferred language automatically on first launch (Chinese → zh_CN, otherwise English); all text lives in `winapp/lang/zh_CN.json` / `en.json` (Minecraft-mod style key tables)

## Requirements

- Windows 10/11 with a Bluetooth LE adapter
- Python 3.12+ and `bleak` (for source runs): `pip install bleak`
- Optional: `pillow` for chart PNG export (falls back to SVG without it)

## Run

```powershell
python winapp\atk_hp20.py                       # GUI, scan and pick your device
python winapp\atk_hp20.py --address AA:BB:CC:DD:EE:FF
python winapp\atk_hp20.py --probe   AA:BB:CC:DD:EE:FF   # read-only self check (exit 0/1/2)
python winapp\atk_hp20.py --sim                          # built-in simulated device, no hardware
python winapp\atk_hp20.py --selftest                     # 44-step end-to-end self test
python -m unittest discover -s winapp -p "test_*.py"     # unit tests
```

## Languages (i18n)

All interface text comes from `winapp/lang/*.json` — dotted keys mapped to text (e.g. `"tab.monitor": " Monitor "`),
with `{name}` placeholders. Same idea as Minecraft mod lang files.

- **Default language**: on start-up the Windows preferred-language list (`GetUserPreferredUILanguages`) is read; `zh*` → `zh_CN`, anything else → `en`;
- **Switch in the GUI**: the **Language** combo box at the top-right of the main window offers Follow system / 简体中文 / English and rebuilds the interface in place; the choice is saved to `settings.json` (next to the exe) and used on the next start;
- **Force a language**: `--lang en` / `--lang zh_CN`, or the environment variable `HP20_LANG=en`; the GUI and the CLI output (`--selftest` / `--probe` / `--scan-only`) all follow it;
- **Override text**: put a `lang/en.json` next to the exe containing only the keys you want to change (key-wise overlay); `HP20_LANG_DIR` points at an extra directory;
- **Add a language**: copy `en.json`, translate it, save as `lang/<code>.json` and register the code in `SUPPORTED` / `normalize_lang` in `winapp/i18n.py`.

## Build a standalone exe

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

Runs tests and the self test first, then packages with PyInstaller into `dist\`
(`HP20上位机.exe` windowed + `hp20-cli.exe` console). See `packaging/README.md` for parameters and packaging pitfalls.

## Documentation

- `docs/hp20_protocol.md` — protocol spec (frame layout, commands, status fields, timing) — Chinese
- `docs/DELIVERY-zh.md` — full delivery notes: verified behaviour, known limitations, troubleshooting — Chinese
- `docs/fw-protocol-truth.md` — device-side protocol truth from analysis of the official V1.8 firmware (commands, reply header, fields, timing) — Chinese
- `protocol/*.json` — machine-readable command / field tables

## Status fields (summary)

| Offset | Meaning |
|---|---|
| `[0:2]` | current temperature (i16, ℃) |
| `[2]` | power **setpoint** (configuration value, not a measurement) |
| `[3:5]` | input voltage ×0.1 V |
| `[5]` | protocol constant `0x02` (hard-coded in firmware, not a state bit) |
| `[6]` | output power (W) |
| `W1=[7:9]` | `&0x3FF` target ℃; `>>10&3` channel/stage; `>>12&7` mode (0 idle / 1 reflow / 2 heat / 3 setup / 4 repair; the firmware never produces 8); bit15 always 0 |
| `W2=[9:11]` | heating timer `(T/60)<<6 \| (T%60)` (each minute = 64 units); bit13 = boolean flag, bit14 = ℃/℉; for `T≥9999` SS is forced to 0x3F → `0x29BF` (overflow, equivalent to "off") |

## December 2026: revised against the official V1.8 firmware

After obtaining the official V1.8 firmware we analysed it (see `docs/fw-protocol-truth.md`) and corrected what had been guessed from device behaviour:

- Write replies are a 1-byte status (0 = OK / 1 = failure); the app now checks it instead of just "a frame arrived";
- Reading the device name `0x09` is **two-stage**: the first call only triggers the AT command and gets no reply, the second returns the 20 bytes;
- `0x03 index=3` is a no-op in firmware and is no longer sent; target temperature uses index=4 only;
- Starting heating (0x05 channel + 0x03 custom target) is now **one compound transaction**: a concurrent "stop" is busy-rejected, so a stop can no longer be undone by the trailing 0x03; a failed custom target is reported as "heating at the channel preset, custom target not applied" instead of a plain failure;
- Reflow writes check the power precondition (<100 W refused, <140 W warned);
- Readouts are cleared on disconnect; only one connect flow can run at a time (ConnectionManager is the single source of truth);
- Status fields corrected per firmware: `[2]` is a power setpoint, `[5]` is a protocol constant, mode 8 does not exist, `0x29BF` is a timer overflow.
- **Multilingual UI (i18n)**: all interface text now lives in `winapp/lang/zh_CN.json` and `en.json`; the default language follows the Windows preferred-language list, so the first launch is already in your language (`--lang` / `HP20_LANG` override, `lang/*.json` next to the exe overlays individual keys).

## License

MIT for the code in this repository (see `LICENSE`). Third-party dependencies keep their own licenses
(bleak — MIT; Pillow — HPND; PyInstaller — GPL with bootloader exception; Tcl/Tk — BSD-style).
