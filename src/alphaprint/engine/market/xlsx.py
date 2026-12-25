"""Minimal .xlsx reader (zip + XML) so collectors can read NSE annexures without openpyxl.
Returns each sheet as a list of rows of strings; dates stay as Excel serial numbers."""

from __future__ import annotations

import io
import re
import zipfile
from datetime import date, timedelta

from lxml import etree

_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
       "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_COL = re.compile(r"([A-Z]+)(\d+)")


def _col_index(ref: str) -> int:
    letters = _COL.match(ref).group(1)
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _parse(data: bytes) -> etree._Element:
    return etree.fromstring(data, parser=etree.XMLParser(resolve_entities=False, no_network=True,
                                                         huge_tree=True))


def read_xlsx(content: bytes) -> dict[str, list[list[str]]]:
    """{sheet name: rows}. Cells are strings ('' when empty)."""
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        names = set(zf.namelist())
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            root = _parse(zf.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", _NS):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{_NS['m']}}}t")))
        wb = _parse(zf.read("xl/workbook.xml"))
        rels = _parse(zf.read("xl/_rels/workbook.xml.rels"))
        target = {r.get("Id"): r.get("Target") for r in rels}
        out: dict[str, list[list[str]]] = {}
        for sheet in wb.find("m:sheets", _NS):
            path = target[sheet.get(_REL)].lstrip("/")
            path = path if path.startswith("xl/") else f"xl/{path}"
            root = _parse(zf.read(path))
            rows: list[list[str]] = []
            for row in root.iter(f"{{{_NS['m']}}}row"):
                cells: dict[int, str] = {}
                for c in row.findall("m:c", _NS):
                    v = c.find("m:v", _NS)
                    t = c.get("t")
                    if t == "s" and v is not None:
                        val = shared[int(v.text)]
                    elif t == "inlineStr":
                        val = "".join(x.text or "" for x in c.iter(f"{{{_NS['m']}}}t"))
                    else:
                        val = v.text if v is not None and v.text is not None else ""
                    cells[_col_index(c.get("r"))] = val.strip()
                if cells:
                    rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
            out[sheet.get("name")] = rows
        return out


def excel_date(value: str) -> date | None:
    try:
        return date(1899, 12, 30) + timedelta(days=int(float(value)))
    except (TypeError, ValueError):
        return None
