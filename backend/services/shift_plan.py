"""Cuadro de turnos del mes: una fila por empleado y una columna por día. Se llena en la pantalla o en Excel.

Guarda en la misma tabla que la programación semanal y los turnos rotativos, así que los tres muestran siempre lo mismo."""
import hashlib
import io
import json
import re
from collections import Counter
from datetime import date, timedelta
from typing import List, Optional

from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from sqlalchemy.orm import Session, selectinload

from backend.models import Department, Employee, EmployeeDailySchedule, EmployeeLeave, Holiday, Schedule, SystemConfig
from backend.services.attendance_processor import LEAVES, PLAN_FROM, _is_flexible
from backend.services.employee_data import BadFile, _code, _plain, read_sheet

OFF, CLEAR = "L", "-"  # descanso, y quitar lo programado
NOBODY = 0             # en lugar de un departamento: los que no tienen
MAX_CHANGES = 20_000
DAYS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")


def parse_month(text: str) -> date:
    try:
        return date.fromisoformat(f"{text}-01")
    except ValueError:
        raise BadFile("El mes no es válido.")


def month_days(first: date) -> list:
    return [day for day in (first + timedelta(days=n) for n in range(31)) if day.month == first.month]


def shift_codes(db: Session) -> List[dict]:
    """Turnos que se pueden programar, con una sigla corta y única: la inicial, y más letras si ya está tomada."""
    config, used, found = db.query(SystemConfig).first(), {OFF}, []
    for s in db.query(Schedule).order_by(Schedule.id):
        if _is_flexible(s, config):
            continue
        letters = re.sub(r"[^A-Z0-9]", "", _plain(s.name).upper()) or "T"
        options = [letters[:n] for n in range(1, min(len(letters), 3) + 1)] + [f"{letters[0]}{n}" for n in range(2, 100)]
        code = next((c for c in options if c not in used), str(s.id))
        used.add(code)
        found.append(dict(id=s.id, code=code, name=s.name, start=s.work_start_time, end=s.work_end_time))
    return found


def _people(db: Session, department_id: Optional[int]) -> List[Employee]:
    query = db.query(Employee).options(selectinload(Employee.position), selectinload(Employee.schedule)).filter(Employee.is_active == True)  # noqa: E712
    if department_id is not None:
        query = query.filter(Employee.department_id == (department_id or None))
    return sorted(query, key=lambda e: _plain(e.full_name))


def _saved(db: Session, ids: list, first: date, last: date) -> dict:
    return {(d.employee_id, d.date): d for d in db.query(EmployeeDailySchedule).filter(
        EmployeeDailySchedule.employee_id.in_(ids), EmployeeDailySchedule.date >= first, EmployeeDailySchedule.date <= last)}


def month_plan(db: Session, first: date, department_id: Optional[int]) -> dict:
    days, people, shifts = month_days(first), _people(db, department_id), shift_codes(db)
    known, ids = {s["id"] for s in shifts}, [e.id for e in people]
    plan, leaves = {id: {} for id in ids}, {id: {} for id in ids}
    for (id, day), d in _saved(db, ids, days[0], days[-1]).items():
        if d.is_off or d.schedule_id in known:
            plan[id][day.isoformat()] = 0 if d.is_off else d.schedule_id
    for leave in db.query(EmployeeLeave).filter(EmployeeLeave.employee_id.in_(ids), EmployeeLeave.start_date <= days[-1], EmployeeLeave.end_date >= days[0]):
        for day in days:
            if leave.start_date <= day <= leave.end_date:
                leaves[leave.employee_id][day.isoformat()] = LEAVES.get(leave.leave_type, "Novedad")
    return dict(
        shifts=shifts, editable_from=PLAN_FROM.isoformat(),
        holidays={h.date.isoformat(): h.name for h in db.query(Holiday).filter(Holiday.date >= days[0], Holiday.date <= days[-1], Holiday.is_active == True)},  # noqa: E712
        people=[dict(id=e.id, code=e.employee_code, name=e.full_name, position=e.position.name if e.position else None,
                     usual=dict(id=e.schedule_id, name=e.schedule.name, days=e.schedule.work_days) if e.schedule else None,
                     plan=plan[e.id], leaves=leaves[e.id]) for e in people])


def save(db: Session, changes: list) -> tuple:
    """changes: (empleado, día, turno). Turno 0 es descanso y None quita lo programado. No confirma: lo hace quien llama.
    Devuelve cuántos días cambiaron de verdad y de cuántos empleados."""
    if not changes:
        return 0, 0
    if len(changes) > MAX_CHANGES:
        raise ValueError("Son demasiados cambios a la vez. Guarda el cuadro por departamentos.")
    wanted = {(id, day): shift for id, day, shift in changes}
    ids, days = {id for id, _ in wanted}, [day for _, day in wanted]
    if min(days) < PLAN_FROM:
        raise ValueError(f"El cuadro se puede llenar desde el {PLAN_FROM:%d/%m/%Y}.")
    if {id for (id,) in db.query(Employee.id).filter(Employee.id.in_(ids), Employee.is_active == True)} != ids:  # noqa: E712
        raise ValueError("Uno de los empleados ya no está activo. Recarga el cuadro.")
    if {shift for shift in wanted.values() if shift} - {s["id"] for s in shift_codes(db)}:
        raise ValueError("Uno de los turnos ya no existe. Recarga el cuadro.")
    saved, touched = _saved(db, list(ids), min(days), max(days)), []
    for (id, day), shift in wanted.items():
        now = saved.get((id, day))
        if shift is None:
            if not now:
                continue
            db.delete(now)
        elif not now:
            db.add(EmployeeDailySchedule(employee_id=id, date=day, schedule_id=shift or None, is_off=shift == 0))
        elif (0 if now.is_off else now.schedule_id) == shift:
            continue
        else:
            now.schedule_id, now.is_off = shift or None, shift == 0
        touched.append(id)
    return len(touched), len(set(touched))


# ── Excel ────────────────────────────────────────────────────────────────────

def template(db: Session, first: date, department_id: Optional[int]) -> bytes:
    """El cuadro del mes, con lo ya programado. Se llena con las siglas de la hoja «Turnos» y se vuelve a cargar."""
    data, days = month_plan(db, first, department_id), month_days(first)
    area = "Todos los departamentos" if department_id is None else "Sin departamento" if department_id == NOBODY else db.get(Department, department_id).name
    code_of = {0: OFF, **{s["id"]: s["code"] for s in data["shifts"]}}

    book = Workbook()
    sheet, shifts = book.active, book.create_sheet("Turnos")
    sheet.title = "Cuadro"
    sheet["A1"] = f"Cuadro de turnos {first:%Y-%m}"
    sheet["B1"] = f"{area}, {MONTHS[first.month - 1]} de {first.year}"
    sheet["A1"].font = sheet["B1"].font = Font(bold=True)
    sheet.append(["Código", "Empleado", "Cargo", *(day.day for day in days)])
    sheet.append([None, None, None, *(DAYS[day.weekday()] for day in days)])
    for p in data["people"]:
        sheet.append([p["code"], p["name"], p["position"], *(code_of.get(p["plan"].get(day.isoformat())) for day in days)])

    head, free, busy = (PatternFill("solid", fgColor=c) for c in ("1E3A5F", "FEF3C7", "EDE9FE"))
    middle, last_row = Alignment(horizontal="center"), len(data["people"]) + 3
    for cell in (*sheet[2], *sheet[3]):
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), head
        if cell.column > 3:
            cell.alignment = middle
    for row, p in zip(sheet.iter_rows(min_row=4), data["people"]):
        for cell in row[:3]:
            cell.font = Font(color="64748B")
            if cell.value is not None:
                cell.data_type = "s"  # un nombre nunca se interpreta como fórmula
        row[0].number_format = "@"  # el código es texto: así conserva los ceros
        for cell, day in zip(row[3:], days):
            cell.alignment = middle
            if day.isoformat() in p["leaves"]:
                cell.fill = busy
            elif day.weekday() == 6 or day.isoformat() in data["holidays"]:
                cell.fill = free
    for letter, width in (("A", 24), ("B", 36), ("C", 28)):
        sheet.column_dimensions[letter].width = width
    for n in range(len(days)):
        sheet.column_dimensions[get_column_letter(n + 4)].width = 5
    sheet.freeze_panes = "D4"
    sheet.page_setup.orientation, sheet.page_setup.fitToHeight, sheet.sheet_properties.pageSetUpPr.fitToPage = "landscape", 0, True
    sheet.print_title_rows = "2:3"

    shifts.append(["Sigla", "Turno", "Entrada", "Salida"])
    for s in data["shifts"]:
        shifts.append([s["code"], s["name"], s["start"], s["end"]])
        shifts.cell(shifts.max_row, 2).data_type = "s"
    shifts.append([OFF, "Descanso"])
    shifts.append([CLEAR, "Quitar lo programado"])
    for cell in shifts[1]:
        cell.font = Font(bold=True)
    for letter, width in (("A", 10), ("B", 36), ("C", 12), ("D", 12)):
        shifts.column_dimensions[letter].width = width

    if data["people"]:
        cells = f"D4:{get_column_letter(len(days) + 3)}{last_row}"
        rule = DataValidation(type="list", formula1=f"Turnos!$A$2:$A${shifts.max_row}", allow_blank=True, showErrorMessage=True,
                              errorTitle="Turno", error="Escribe una de las siglas de la hoja «Turnos».")
        sheet.add_data_validation(rule)
        rule.add(cells)
        sheet.conditional_formatting.add(cells, FormulaRule(formula=[f'D4="{OFF}"'], font=Font(color="94A3B8")))

    help = book.create_sheet("Instrucciones")
    for line in ("Escribe en cada día la sigla del turno. Las siglas y sus horas están en la hoja «Turnos».", f"{OFF} es descanso. Una celda vacía no cambia nada. Para quitar un turno ya guardado escribe {CLEAR}",
                 "No cambies el código ni el título: con ellos se sabe de quién es cada fila y de qué mes es el cuadro.",
                 "En amarillo, domingos y festivos. En morado, días con una novedad registrada: la novedad prevalece sobre el turno.", "Al cargarlo verás qué cambiaría antes de guardar."):
        help.append([line])
        help.cell(help.max_row, 1).alignment = Alignment(wrap_text=True)
    help.column_dimensions["A"].width = 90
    output = io.BytesIO()
    book.save(output)
    return output.getvalue()


def review(db: Session, content: bytes) -> dict:
    """Qué cambiaría al cargar el archivo, sin guardar nada. signature: identifica exactamente esos cambios."""
    book, rows = read_sheet(content, "Cuadro", 5000)
    title = next((re.search(r"cuadro de turnos (\d{4}-\d{2})", _plain(v)) for _, row in rows[:3] for v in row if "cuadro de turnos" in _plain(v)), None)
    start = next((at for at, (_, row) in enumerate(rows[:10]) if _plain(row[0]) == "codigo"), None)
    if not title or start is None:
        raise BadFile("El archivo no es un cuadro de turnos. Usa el Excel que se descarga aquí y no cambies su título.")
    first = parse_month(title[1])
    days, columns = {day.day: day for day in month_days(first)}, {}
    for at, value in enumerate(rows[start][1]):
        if at > 1 and re.fullmatch(r"\d{1,2}", _code(value)) and int(_code(value)) in days:
            columns[at] = days[int(_code(value))]

    # Las siglas se leen como estaban al descargarlo: crear o eliminar un horario después puede cambiarlas
    shifts = shift_codes(db)
    by_name, now = {_plain(s["name"]): s["id"] for s in shifts}, {s["id"]: s["name"] for s in shifts}
    meaning = {_plain(s["code"]): (s["id"], s["name"]) for s in shifts}
    if "Turnos" in book.sheetnames:
        listed = [(_plain(r[0]), r[1]) for r in book["Turnos"].iter_rows(min_row=2, max_row=500, max_col=2, values_only=True) if len(r) > 1 and r[0] and r[1]]
        meaning = {code: (by_name.get(_plain(name)), name) for code, name in listed} or meaning
    meaning |= {_plain(OFF): (0, "Descanso"), CLEAR: (None, "Sin programar")}

    people = {e.employee_code: e for e in db.query(Employee)}
    saved = _saved(db, [e.id for e in people.values()], days[1], max(days.values()))
    changes, found, errors, seen = [], [], [], {}
    for number, row in rows[start + 1:]:
        code, name = _code(row[0]), " ".join(str(row[1] if len(row) > 1 and row[1] is not None else "").split())
        if not code and not name:
            continue  # la fila de los días de la semana
        problem = lambda text: errors.append(dict(row=number, code=code, name=name, problem=text))  # noqa: E731, B023
        emp = people.get(code)
        if not emp:
            problem("Ningún empleado tiene ese código." if code else "Falta el código.")
        elif code in seen:
            problem(f"El código está repetido: ya aparece en la fila {seen[code]}.")
        elif name and sorted(_plain(name).split()) != sorted(_plain(emp.full_name).split()):
            problem(f"El código es de {emp.full_name}, no de ese empleado. ¿Se ordenó solo una columna?")
        elif not emp.is_active:
            problem("El empleado está inactivo.")
        else:
            count, removed, wrong = Counter(), 0, {}
            for at, day in columns.items():
                text = _plain(row[at]) if at < len(row) else ""
                if not text:
                    continue
                old = saved.get((emp.id, day))
                before = None if not old else 0 if old.is_off else old.schedule_id
                if text not in meaning and _plain(text) not in by_name:
                    wrong.setdefault(f"La sigla «{str(row[at]).strip()}» no existe", []).append(day.day)
                    continue
                shift, label = meaning.get(text) or (by_name[text], now[by_name[text]])
                if shift is None and text != CLEAR:
                    wrong.setdefault(f"El turno «{label}» ya no existe", []).append(day.day)
                elif shift != before:
                    if day < PLAN_FROM:
                        wrong.setdefault(f"El cuadro se puede llenar desde el {PLAN_FROM:%d/%m/%Y}", []).append(day.day)
                        continue
                    changes.append((emp.id, day, shift))
                    count[label] += shift is not None
                    removed += shift is None
            for text, at in wrong.items():
                problem(f"{text} (día{'s' if len(at) > 1 else ''} {', '.join(map(str, at))}).")
            if +count or removed:
                found.append(dict(code=code, name=emp.full_name, days=sum(count.values()) + removed, removed=removed, shifts=[dict(name=n, days=c) for n, c in count.most_common() if c]))
        seen.setdefault(code, number)
    signature = hashlib.sha256(json.dumps([(id, day.isoformat(), shift) for id, day, shift in changes]).encode()).hexdigest()
    return dict(month=f"{first:%Y-%m}", people=found, days=len(changes), errors=errors, signature=signature, changes=changes)
