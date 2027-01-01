"""Excel del control del almuerzo: una hoja por empleado y otra con cada día, para Talento Humano."""
from datetime import date

from openpyxl import Workbook

from backend.services.lunch import STATES, by_employee
from backend.services.report_generator.payroll_excel import _sheet, _write
from backend.services.report_generator.sheet_rows import SheetRows


def lunch_excel(rows: list, first: date, last: date) -> bytes:
    period, people = f"{first:%d/%m/%Y} a {last:%d/%m/%Y}", by_employee(rows)
    book = Workbook()
    lines = SheetRows(book)
    sheet = book.active
    sheet.title = "Por empleado"
    row = top = _sheet(sheet, [
        f"Control del almuerzo: {period}",
        "Empleados de jornada partida, en los días en que marcaron. La tardanza se cuenta desde la hora de regreso de su horario.",
        "«No marcó el regreso» no prueba una tardanza: solo indica que falta la marcación. Los días justificados no cuentan en contra.",
    ], ["Código", "Empleado", "Departamento", "Días con marcaciones", "A tiempo", "Con tardanza", "Minutos de tardanza", "No marcó el regreso", "Por aclarar", "Días justificados"],
        [14, 36, 24, 15, 11, 12, 13, 13, 11, 14])
    for p in people:
        row += 1
        _write(lines, sheet, row, [p["employee_code"], p["employee_name"], p["department"], p["days"], p["ontime"], p["late"], p["late_minutes"], p["missing"], p["unclear"], p["justified"]])
    if people:
        sheet.auto_filter.ref = f"A{top}:J{row}"

    sheet = book.create_sheet("Por día")
    row = top = _sheet(sheet, [f"Almuerzo de cada día: {period}", "Las horas son las de las marcaciones. Una celda vacía es una marcación que no está."],
                       ["Código", "Empleado", "Departamento", "Día", "Salida a almuerzo", "Regreso de almuerzo", "Hora de regreso del horario", "Minutos de tardanza", "Estado", "Observación"],
                       [14, 36, 24, 12, 17, 17, 15, 13, 24, 58])
    for r in rows:
        row, s = row + 1, r["summary"]
        minute = [t and t.replace(second=0, microsecond=0) for t in (r["out"], r["back"])]
        _write(lines, sheet, row, [s["employee_code"], s["employee_name"], s["department"], date.fromisoformat(s["date"]), *minute, r["due"], r["late"], STATES[r["state"]], r["note"]],
               warn=r["state"] in ("late", "missing"))
    if rows:
        sheet.auto_filter.ref = f"A{top}:J{row}"
    return lines.save()
