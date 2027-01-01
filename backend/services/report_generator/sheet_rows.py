"""Escribe muchas filas en un Excel sin crear un objeto por celda: un mes de marcaciones pasa de varios segundos a menos de uno.

openpyxl prepara el libro (títulos, anchos, colores) y aquí se agregan las filas al archivo ya guardado, con esos mismos formatos.
"""
import io
import re
import zipfile
from datetime import date
from functools import lru_cache
from xml.sax.saxutils import escape

from openpyxl.cell import Cell
from openpyxl.utils import get_column_letter
from openpyxl.utils.datetime import to_excel

_ILLEGAL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")  # no se pueden guardar en un Excel


class SheetRows:
    def __init__(self, book):
        self.book, self._rows, self._styles = book, {}, {}

    def style(self, key, prepare) -> int:
        """Número del formato. prepare(celda) le da letra, borde y demás; se llama solo la primera vez que aparece key."""
        if key not in self._styles:
            sample = Cell(self.book.worksheets[0], row=1, column=1)
            prepare(sample)
            self._styles[key] = sample.style_id
        return self._styles[key]

    def add(self, sheet, number: int, values: list, styles: list):
        """Agrega una fila. Van en orden y debajo de lo que la hoja ya tiene. Un texto siempre es texto: nunca se interpreta como fórmula."""
        self._rows.setdefault(sheet.title, []).append((number, values, styles))

    def save(self) -> bytes:
        ready, result = io.BytesIO(), io.BytesIO()
        self.book.save(ready)
        pages = {f"xl/worksheets/sheet{n}.xml": self._rows.get(sheet.title) for n, sheet in enumerate(self.book.worksheets, 1)}
        with zipfile.ZipFile(ready) as source, zipfile.ZipFile(result, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as target:
            for name in source.namelist():
                content = source.read(name)
                if pages.get(name):
                    content = _fill(content.decode(), pages[name]).encode()
                target.writestr(name, content)
        return result.getvalue()


@lru_cache(maxsize=4096)  # los nombres, las fechas y los estados se repiten en muchas filas
def _text(value: str) -> str:
    return f't="inlineStr"><is><t xml:space="preserve">{escape(_ILLEGAL.sub("", value))}</t></is></c>'


def _fill(xml: str, rows: list) -> str:
    letters, parts = [get_column_letter(n) for n in range(1, max(len(values) for _, values, _ in rows) + 1)], []
    for number, values, styles in rows:
        parts.append(f'<row r="{number}">')
        for letter, value, style in zip(letters, values, styles):
            if value is None or value == "":
                parts.append(f'<c r="{letter}{number}" s="{style}"/>')
            elif isinstance(value, str):
                parts.append(f'<c r="{letter}{number}" s="{style}" {_text(value)}')
            else:
                parts.append(f'<c r="{letter}{number}" s="{style}"><v>{to_excel(value) if isinstance(value, date) else value}</v></c>')
        parts.append("</row>")
    xml = re.sub(r'<dimension ref="[^"]*"', f'<dimension ref="A1:{letters[-1]}{rows[-1][0]}"', xml, count=1)
    full, count = re.subn(r"</sheetData>|<sheetData\s*/>", lambda m: ("" if m[0].startswith("</") else "<sheetData>") + "".join(parts) + "</sheetData>", xml, count=1)
    if not count:
        raise ValueError("El Excel no tiene dónde agregar las filas")
    return full
