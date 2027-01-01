"""Excel del resumen para nómina: una hoja con una fila por empleado y otra con cada jornada."""
import io
from copy import copy
from datetime import date, datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from backend.services.payroll import KINDS, reason_text, state_text

HEAD, WARN = PatternFill("solid", fgColor="1E3A5F"), PatternFill("solid", fgColor="FEF3C7")
LINE = Border(bottom=Side(style="thin", color="D9DEE5"))
HOURS = "0.00"
GROUPS = ("Ordinarias de día", "Ordinarias de noche", "Domingo o festivo de día", "Domingo o festivo de noche")


def _sheet(sheet, notes: list, headers: list, widths: list):
    for i, note in enumerate(notes, 1):
        sheet.cell(i, 1, note).font = Font(bold=i == 1, size=14 if i == 1 else 10, color="1E3A5F" if i == 1 else "475569")
    row = len(notes) + 2
    for column, (header, width) in enumerate(zip(headers, widths), 1):
        cell = sheet.cell(row, column, header)
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), HEAD
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        sheet.column_dimensions[get_column_letter(column)].width = width
    sheet.row_dimensions[row].height = 62
    sheet.freeze_panes = sheet.cell(row + 1, 3)
    sheet.print_title_rows = f"{row}:{row}"
    sheet.page_setup.orientation, sheet.page_setup.paperSize, sheet.page_setup.fitToHeight = "landscape", sheet.PAPERSIZE_LETTER, 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    return row


def _write(sheet, row: int, values: list, styles: dict, warn: bool = False, bold: bool = False):
    """styles: formato ya preparado de cada tipo de celda. Son miles de celdas y armarlo en cada una tardaba varios segundos."""
    for column, value in enumerate(values, 1):
        cell = sheet.cell(row, column, value)
        key = type(value), warn, bold
        if key in styles:
            cell._style = copy(styles[key])
        else:
            cell.border, cell.font = LINE, Font(bold=bold)
            if warn:
                cell.fill = WARN
            if isinstance(value, str):
                cell.alignment = Alignment(vertical="center", wrap_text=True, indent=1)
            elif isinstance(value, float):
                cell.number_format = HOURS
            elif isinstance(value, date):
                cell.number_format = "dd/mm/yyyy hh:mm" if isinstance(value, datetime) else "dd/mm/yyyy"
            styles[key] = copy(cell._style)
        if isinstance(value, str):
            cell.data_type = "s"  # un nombre nunca se interpreta como fórmula


def payroll_excel(data: dict, first: date, last: date) -> bytes:
    rule, rows, hours = data["rules"], data["rows"], lambda minutes: minutes / 60
    period = f"{first:%d/%m/%Y} a {last:%d/%m/%Y}"
    pending = sum(r["review"] > 0 for r in rows)
    notes = [
        f"Resumen para nómina: {period}",
        f"Horas en decimales (7,50 = 7 h 30 min). Noche: de {rule['night_start']} a {rule['night_end']}. Son horas marcadas, no valores en dinero ni horas extra autorizadas.",
        "Cada jornada cuenta completa en el día en que empieza. Las horas de un turno se reparten según el día y la hora en que se trabajaron.",
        f"«Más de {rule['weekly_hours']} h en la semana» es informativo: suma de lunes a domingo, en el período en que termina la semana.",
        f"ATENCIÓN: {pending} {'empleado tiene' if pending == 1 else 'empleados tienen'} jornadas por revisar. Sus horas están incompletas." if pending else "No hay jornadas por revisar.",
    ]
    book, styles = Workbook(), {}
    sheet = book.active
    sheet.title = "Resumen"
    row = _sheet(sheet, notes, ["Código", "Empleado", "Departamento", "Cargo", "Jornadas completas", *GROUPS, "Total de horas", f"Más de {rule['weekly_hours']} h en la semana",
                                "Jornadas por revisar", "Jornadas en curso", "Días con novedad o justificación", "Estado"], [14, 36, 22, 22, 11, 12, 12, 14, 14, 11, 14, 11, 11, 15, 24])
    if pending:
        sheet.cell(len(notes), 1).font = Font(bold=True, color="B45309")
    top = row + 1
    for r in rows:
        row += 1
        _write(sheet, row, [r["employee_code"], r["employee_name"], r["department"], r["position"], r["shifts"], *(hours(r[k]) for k in KINDS), hours(r["total"]), hours(r["over"]),
                            r["review"], r["open"], r["excused"], state_text(r)], styles, warn=r["review"] > 0)
    if rows:
        sheet.auto_filter.ref = f"A{top - 1}:O{row}"
    add = lambda key: sum(r[key] for r in rows)  # noqa: E731
    _write(sheet, row + 1, ["", "Total", "", "", add("shifts"), *(hours(add(k)) for k in KINDS), hours(add("total")), hours(add("over")), add("review"), add("open"), add("excused"), ""], styles, bold=True)

    sheet = book.create_sheet("Jornadas")
    row = _sheet(sheet, [f"Jornadas del período: {period}", "Cada entrada con su salida, para comprobar el resumen. Las que están por revisar no suman horas, o solo las del tramo que tiene sus dos marcaciones."],
                 ["Código", "Empleado", "Departamento", "Día", "Entrada", "Salida a almuerzo", "Regreso de almuerzo", "Salida", *GROUPS, "Total de horas", "Estado", "Observación"],
                 [14, 36, 22, 12, 17, 17, 17, 17, 12, 12, 14, 14, 11, 14, 46])
    top = row + 1
    minute = lambda t: t and t.replace(second=0, microsecond=0)  # noqa: E731
    for j in data["detail"]:
        row += 1
        emp, review = j["employee"], j["state"] == "review"
        note = reason_text(j) if review else "Turno confirmado a mano" if j["confirmed"] else ""
        _write(sheet, row, [emp["employee_code"], emp["employee_name"], emp["department"], j["date"], *(minute(j[k]) for k in ("start", "lunch_out", "lunch_in", "end")), *(hours(j[k]) for k in KINDS), hours(j["total"]),
                            {"ok": "Completa", "open": "En curso", "review": "Por revisar"}[j["state"]], note], styles, warn=review)
    if data["detail"]:
        sheet.auto_filter.ref = f"A{top - 1}:O{row}"
    output = io.BytesIO()
    book.save(output)
    return output.getvalue()
