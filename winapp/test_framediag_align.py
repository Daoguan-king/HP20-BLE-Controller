"""诊断面板对齐回归（用户反馈 #2）：中英文下字节带与字段表的列必须对齐。"""
import os
os.environ.setdefault("HP20_LANG", "zh_CN")
import unittest

import framediag
import i18n


def _w(s: str) -> int:
    return framediag._disp_width(s)


class TestDiagAlignment(unittest.TestCase):
    def setUp(self):
        self._state = dict(i18n._state)

    def tearDown(self):
        i18n._state.clear()
        i18n._state.update(self._state)

    def test_byte_band_rows_same_width_both_languages(self):
        raw = bytes(range(1, 42))   # 两行（>32 字节）
        for lang in ("zh_CN", "en"):
            i18n.init(lang)
            lines = framediag.byte_band(raw)
            self.assertEqual(lines[0], i18n.t("diag.byte_band"))
            data = lines[1:]
            self.assertEqual(len(data), 4)
            for i in range(0, len(data), 2):
                self.assertEqual(_w(data[i]), _w(data[i + 1]),
                                 f"{lang}: 索引行/字节行宽度不一致（标签没补齐）")
            # 两行的「标签前缀」宽度必须一致（数字列起点相同）；行尾的字节数不同，宽度本就不同
            n1, n2 = 32, len(raw) - 32
            prefixes = [_w(data[0]) - 4 * n1, _w(data[1]) - 4 * n1,
                        _w(data[2]) - 4 * n2, _w(data[3]) - 4 * n2]
            self.assertEqual(len(set(prefixes)), 1,
                             f"{lang}: 两行的数字列起点不一致 {prefixes}")

    def test_field_table_columns_align_with_long_names(self):
        fields = [
            framediag.Field(0, 1, "device header dev_id|family<<8", "typA", b"\xAF", "decA"),
            framediag.Field(1, 2, "b", "typB", b"\x09\x02", "decB"),
            framediag.Field(3, 1, "command cmd", "typC", b"\x0A", "decC"),
        ]
        for lang in ("zh_CN", "en"):
            i18n.init(lang)
            lines = framediag.field_table(fields)
            self.assertEqual(lines[0], i18n.t("diag.field_parse"))
            head = lines[1]
            rows = lines[3:]
            self.assertEqual(len(rows), 3)
            head_cells = (i18n.t("diag.col_offset"), i18n.t("diag.col_len"),
                          i18n.t("diag.col_field"), i18n.t("diag.col_type"),
                          i18n.t("diag.col_raw"))
            row_cells = list(zip(*[(str(f.offset), str(f.length), f.name, f.type_text,
                                    " ".join(f"{b:02X}" for b in f.raw))
                                   for f in fields]))
            for col in range(5):
                positions = []
                for line, token in [(head, head_cells[col])] + list(zip(rows, row_cells[col])):
                    start = _w(line[:line.index(token)])
                    positions.append(start + _w(token) if col < 2 else start)
                self.assertEqual(len(set(positions)), 1,
                                 f"{lang}: 列 {col} 起点不一致 {positions}")

    def test_english_field_table_no_short_field_stays_in_column(self):
        """英文超长字段名（>26）不能把后面的列顶偏：修前会失败。"""
        i18n.init("en")
        fields = [framediag.Field(1, 2, "device header dev_id|family<<8", "u16le",
                                  b"\x09\x02", "HP20 (0x0209)")]
        lines = framediag.field_table(fields)
        head, row = lines[1], lines[3]
        type_tok = "u16le"
        self.assertEqual(_w(head[:head.index(i18n.t("diag.col_type"))]),
                         _w(row[:row.index(type_tok)]))


if __name__ == "__main__":
    unittest.main()
