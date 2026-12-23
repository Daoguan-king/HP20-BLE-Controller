"""轻量 i18n（Minecraft 模组风格）：lang/zh_CN.json、lang/en.json —— 键 → 文案。

- 键：点分命名空间（app.title / tab.monitor / msg.scan_done ...）；值可用 {name} 占位符。
- 文案查找顺序：当前语言 → en（回退） → 键名本身（并记入 missing）。
- 当前语言：显式传给 init() 的参数 > 环境变量 HP20_LANG > 界面里保存的偏好（settings.json）> 系统首选 UI 语言 > en。
- lang 目录查找顺序：HP20_LANG_DIR > <exe>/lang > 打包内 _MEIPASS/lang > 源码目录 lang/。
"""
from __future__ import annotations

import json
import locale
import os
import sys
from pathlib import Path

SUPPORTED = ("zh_CN", "en")
DEFAULT_LANGUAGE = "en"

_state = {"lang": None, "catalog": {}, "fallback": {}, "missing": []}


def normalize_lang(tag) -> str | None:
    """把 zh-CN / zh_Hans / en-US 这类标签归一成受支持的语言码；不认识返回 None。"""
    if not tag:
        return None
    text = str(tag).strip().lower().replace("-", "_")
    if text.startswith("zh"):
        return "zh_CN"
    if text.startswith("en"):
        return "en"
    return None


def _fill(buf, size) -> list[str]:
    raw = "".join(buf[i] for i in range(size)).split("\0")
    return [s for s in raw if s]


def _win_preferred_languages() -> list[str]:
    """Windows：GetUserPreferredUILanguages（设置 → 时间和语言 → 首选语言 那张表）。"""
    if sys.platform != "win32":
        return []
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:  # noqa: BLE001
        return []
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        fn = kernel32.GetUserPreferredUILanguages
        fn.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.ULONG),
                       wintypes.LPWSTR, ctypes.POINTER(wintypes.ULONG)]
        fn.restype = wintypes.BOOL
        num = wintypes.ULONG(0)
        size = wintypes.ULONG(0)
        if not fn(0x8, ctypes.byref(num), None, ctypes.byref(size)) or size.value == 0:
            return []
        buf = (wintypes.WCHAR * size.value)()
        if not fn(0x8, ctypes.byref(num), buf, ctypes.byref(size)):
            return []
        return [s for s in "".join(buf).split("\0") if s]
    except Exception:  # noqa: BLE001
        return []


def _win_default_ui_language() -> str | None:
    """Windows：GetUserDefaultUILanguage（首选列表拿不到时的兜底）。"""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        langid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
    except Exception:  # noqa: BLE001
        return None
    primary = langid & 0x3FF
    if primary == 0x04:
        return "zh_CN"
    if primary == 0x09:
        return "en"
    return None


def detect_language() -> str:
    """系统首选语言 → 受支持语言码（拿不到或不支持时回退 en）。"""
    env = os.environ.get("HP20_LANG")
    if env:
        code = normalize_lang(env)
        if code:
            return code
    for tag in _win_preferred_languages():
        code = normalize_lang(tag)
        if code:
            return code
    code = normalize_lang(_win_default_ui_language())
    if code:
        return code
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        code = normalize_lang(os.environ.get(name))
        if code:
            return code
    try:
        code = normalize_lang(locale.getlocale()[0])
        if code:
            return code
    except Exception:  # noqa: BLE001
        pass
    return DEFAULT_LANGUAGE


def lang_dirs() -> list[Path]:
    out: list[Path] = []
    env = os.environ.get("HP20_LANG_DIR")
    if env:
        out.append(Path(env))
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        out.append(Path(meipass) / "lang")
    if getattr(sys, "frozen", False):
        out.append(Path(sys.executable).resolve().parent / "lang")
    out.append(Path(__file__).resolve().parent / "lang")
    seen: list[Path] = []
    for p in out:
        if p not in seen:
            seen.append(p)
    return seen


def _load_file(lang: str) -> dict[str, str]:
    """合并所有 lang 目录里的 <lang>.json：优先级低的先读，高的按键覆盖（可只写想改的键）。"""
    out: dict[str, str] = {}
    for base in reversed(lang_dirs()):
        path = base / f"{lang}.json"
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(data, dict):
            continue
        out.update({str(k): str(v) for k, v in data.items()
                    if isinstance(k, str) and isinstance(v, str) and not k.startswith("__")})
    return out


def settings_path() -> Path:
    """界面偏好文件的位置：打包后与 exe 同级，源码运行在项目根目录。"""
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
    else:
        base = Path(__file__).resolve().parent.parent
    return base / "settings.json"


def saved_language() -> str | None:
    """界面里上次手动选定的语言；没有/损坏/不认识返回 None（= 跟随系统）。"""
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8-sig"))
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(data, dict):
        return None
    return normalize_lang(data.get("language"))


def save_language(lang) -> None:
    """保存界面选定的语言；lang=None 表示「跟随系统」（删掉该项）。写失败不打断界面。"""
    code = normalize_lang(lang)
    path = settings_path()
    data: dict = {}
    try:
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8-sig"))
            except Exception:  # noqa: BLE001  坏文件：直接覆盖
                loaded = {}
            if isinstance(loaded, dict):
                data = loaded
        if code:
            data["language"] = code
        else:
            data.pop("language", None)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def init(lang=None) -> str:
    """选定并加载语言；返回最终语言码。重复调用可切换语言。"""
    code = (normalize_lang(lang) or normalize_lang(os.environ.get("HP20_LANG"))
            or saved_language() or detect_language())
    _state["lang"] = code
    _state["catalog"] = _load_file(code)
    _state["fallback"] = _load_file("en") if code != "en" else {}
    _state["missing"] = []
    return code


def current_lang() -> str:
    if _state["lang"] is None:
        init()
    return _state["lang"]


def has(key: str) -> bool:
    if _state["lang"] is None:
        init()
    return key in _state["catalog"] or key in _state["fallback"]


def t(key: str, **kw) -> str:
    """翻译一个键；带占位符时用 .format(**kw) 填充。缺键回退 en，再回退键名本身。"""
    if _state["lang"] is None:
        init()
    text = _state["catalog"].get(key)
    if text is None:
        text = _state["fallback"].get(key)
    if text is None:
        if key not in _state["missing"]:
            _state["missing"].append(key)
        return key
    if kw:
        try:
            return text.format(**kw)
        except (KeyError, IndexError, ValueError):
            return text
    return text


def catalog(lang: str | None = None) -> dict[str, str]:
    """某个语言的完整键表（不传则当前语言）；测试与校验用。"""
    if lang is None:
        if _state["lang"] is None:
            init()
        return dict(_state["catalog"])
    return _load_file(normalize_lang(lang) or DEFAULT_LANGUAGE)


def missing_keys() -> list[str]:
    """自上次 init() 以来查不到（返回了键名本身）的键。"""
    return list(_state["missing"])
