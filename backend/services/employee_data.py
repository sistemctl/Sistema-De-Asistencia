"""Completar departamento, cargo y horario con un Excel: se descarga con listas para elegir, se llena y se vuelve a cargar.

Nunca crea ni elimina empleados, y una celda vacía no borra nada. Primero se muestra qué cambiaría; solo se guarda al confirmar."""
import hashlib
import io
import json
import re
import unicodedata
import zipfile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from backend.models import Department, Employee, Position, Schedule

FIELDS = {"department_id": ("Departamento", Department, "el departamento"), "position_id": ("Cargo", Position, "el cargo"), "schedule_id": ("Horario", Schedule, "el horario")}
MAX_ROWS, MAX_BYTES, MAX_OPEN = 5000, 5 * 1024 * 1024, 60 * 1024 * 1024


class BadFile(ValueError):
    """El archivo no se puede leer. El mensaje se muestra tal cual."""


def _plain(text) -> str:
    """Sin tildes, mayúsculas ni espacios de más: «Auxiliar  Enfermería» es lo mismo que «AUXILIAR ENFERMERIA»."""
    text = unicodedata.normalize("NFD", str(text if text is not None else ""))
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).lower().split())


def _code(value) -> str:
    """Excel convierte en número los códigos al editarlos."""
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value if value is not None else "").strip()


def template(db: Session, everyone: bool = False) -> bytes:
    """Excel con los empleados activos a los que les falta algún dato (o todos), con sus datos actuales."""
    query = db.query(Employee).options(*(selectinload(getattr(Employee, f[:-3])) for f in FIELDS)).filter(Employee.is_active == True)  # noqa: E712
    if not everyone:
        query = query.filter(or_(*(getattr(Employee, field).is_(None) for field in FIELDS)))
    people = sorted(query, key=lambda e: _plain(e.full_name))

    book = Workbook()
    sheet, lists = book.active, book.create_sheet("Listas")
    sheet.title = "Empleados"
    sheet.append(["Código", "Empleado", *(name for name, *_ in FIELDS.values())])
    for emp in people:
        sheet.append([emp.employee_code, emp.full_name, *(getattr(emp, f[:-3]).name if getattr(emp, f) else None for f in FIELDS)])
    for column, width in zip("ABCDE", (16, 40, 34, 44, 30)):
        sheet.column_dimensions[column].width = width
    head, empty = PatternFill("solid", fgColor="1E3A5F"), PatternFill("solid", fgColor="FEF3C7")
    for cell in (*sheet[1], ):
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), head
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            if cell.value is not None:
                cell.data_type = "s"  # un nombre nunca se interpreta como fórmula
            elif cell.column > 2:
                cell.fill = empty
        row[0].number_format = "@"  # el código es texto: así conserva los ceros
        row[0].font = row[1].font = Font(color="64748B")
    sheet.freeze_panes, sheet.auto_filter.ref = "C2", f"A1:E{max(len(people) + 1, 1)}"

    for column, (name, model, _) in enumerate(FIELDS.values(), 1):
        names, letter = [n for (n,) in db.query(model.name).order_by(model.name)], get_column_letter(column)
        for row, value in enumerate((name, *names), 1):
            lists.cell(row, column, value).data_type = "s"
        lists.cell(1, column).font = Font(bold=True)
        lists.column_dimensions[letter].width = 44
        if names and people:
            rule = DataValidation(type="list", formula1=f"Listas!${letter}$2:${letter}${len(names) + 1}", allow_blank=True, showErrorMessage=True,
                                  errorTitle=name, error="Elige una opción de la lista. Si falta, créala primero en Departamentos y cargos o en Horarios.")
            sheet.add_data_validation(rule)
            rule.add(f"{get_column_letter(column + 2)}2:{get_column_letter(column + 2)}{len(people) + 1}")
    help = book.create_sheet("Instrucciones")
    for line in ("Llena las celdas amarillas de la hoja «Empleados» eligiendo de la lista.", "No cambies el código: con él se busca a cada empleado.",
                 "Una celda vacía no borra el dato que ya tiene el sistema.", "Puedes dejar empleados sin llenar y cargar el archivo varias veces.",
                 "Al cargarlo verás qué cambiaría antes de guardar."):
        help.append([line])
    help.column_dimensions["A"].width = 90
    for cell in help["A"]:
        cell.alignment = Alignment(wrap_text=True)
    output = io.BytesIO()
    book.save(output)
    return output.getvalue()


def read_sheet(content: bytes, name: str, max_rows: int) -> tuple:
    """El libro y las filas con datos de esa hoja (o de la primera): número de fila y valores."""
    if len(content) > MAX_BYTES:
        raise BadFile("El archivo supera los 5 MB.")
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as packed:
            if sum(i.file_size for i in packed.infolist()) > MAX_OPEN:
                raise BadFile("El archivo es demasiado grande.")
        book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        sheet = book[name] if name in book.sheetnames else book.worksheets[0]
        return book, [(n, row) for n, row in enumerate(sheet.iter_rows(values_only=True, max_row=max_rows, max_col=60), 1) if any(v not in (None, "") for v in row)]
    except BadFile:
        raise
    except Exception:
        raise BadFile("No se pudo leer el archivo. Debe ser un Excel (.xlsx), como el que se descarga aquí.")


def _rows(content: bytes) -> tuple:
    """Encabezados encontrados y filas del archivo."""
    _, rows = read_sheet(content, "Empleados", MAX_ROWS + 10)
    for at, (_, row) in enumerate(rows[:10]):
        names = [_plain(v) for v in row]
        if "codigo" in names:
            if len(rows) - at - 1 > MAX_ROWS:
                raise BadFile(f"El archivo tiene más de {MAX_ROWS} filas.")
            return {name: names.index(name) for name in names if name}, rows[at + 1:]
    raise BadFile("El archivo no tiene la columna «Código». Usa el Excel que se descarga aquí.")


def review(db: Session, content: bytes) -> dict:
    """Qué cambiaría al cargar el archivo, sin guardar nada. signature: identifica exactamente esos cambios."""
    columns, rows = _rows(content)
    wanted = {field: columns[_plain(name)] for field, (name, *_) in FIELDS.items() if _plain(name) in columns}
    if not wanted:
        raise BadFile("El archivo no tiene ninguna de las columnas «Departamento», «Cargo» u «Horario».")
    people = {e.employee_code: e for e in db.query(Employee).options(*(selectinload(getattr(Employee, f[:-3])) for f in FIELDS))}
    options = {}
    for field in wanted:
        found = list(db.query(FIELDS[field][1].id, FIELDS[field][1].name))
        options[field] = ({name: id for id, name in found}, {_plain(name): id for id, name in found}, {id: name for id, name in found})

    changes, errors, seen, same = [], [], {}, 0
    for number, row in rows:
        value = lambda at: row[at] if at is not None and at < len(row) else None  # noqa: E731, B023
        code, name = _code(value(columns["codigo"])), " ".join(str(value(columns.get("empleado")) or "").split())
        problem = lambda text: errors.append(dict(row=number, code=code, name=name, problem=text))  # noqa: E731, B023
        emp = people.get(code)
        if not code:
            problem("Falta el código.")
        elif not emp:
            problem("Ningún empleado tiene ese código.")
        elif code in seen:
            problem(f"El código está repetido: ya aparece en la fila {seen[code]}.")
        elif name and sorted(_plain(name).split()) != sorted(_plain(emp.full_name).split()):
            problem(f"El código es de {emp.full_name}, no de ese empleado. ¿Se ordenó solo una columna?")
        elif not emp.is_active:
            problem("El empleado está inactivo.")
        else:
            seen[code] = number
            fields, wrong = [], False
            for field, at in wanted.items():
                text = re.sub(r"\s+", " ", str(value(at) if value(at) is not None else "")).strip()
                if not text:
                    continue
                exact, plain, names = options[field]
                new, old = exact.get(text, plain.get(_plain(text))), getattr(emp, field)
                if new is None:
                    wrong = True
                    problem(f"No existe {FIELDS[field][2]} «{text}».")
                elif new != old:
                    fields.append(dict(field=field, label=FIELDS[field][0], old=names.get(old), new=names[new], id=new))
            if fields:
                changes.append(dict(employee_id=emp.id, code=code, name=emp.full_name, fields=fields))
            elif not wrong:
                same += 1
            continue
        seen.setdefault(code, number)
    signature = hashlib.sha256(json.dumps([[c["employee_id"], [[f["field"], f["old"], f["id"]] for f in c["fields"]]] for c in changes]).encode()).hexdigest()
    return dict(changes=changes, errors=errors, same=same, rows=len(rows), signature=signature)
