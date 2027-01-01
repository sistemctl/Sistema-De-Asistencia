"""
Generador de reportes Excel.
"""
from datetime import datetime
from typing import Optional
from sqlalchemy.orm import Session
from backend.models import AttendanceRecord, Employee
from backend.services.attendance_processor import WITH_DETAILS, day_status
from backend.services.report_generator.sheet_rows import SheetRows
from backend.utils import METHODS



def find_marks(db: Session, newest_first: bool = True, employee_id=None, date_from=None, date_to=None, department_id=None, position_id=None, schedule_id=None) -> tuple:
    """Marcaciones que cumplen los filtros y los empleados de esas marcaciones por id, con su departamento y su horario.
    Solo se leen las columnas de los reportes, y cada empleado una vez."""
    query = db.query(AttendanceRecord.employee_id, AttendanceRecord.event_time, AttendanceRecord.event_type, AttendanceRecord.auth_method, AttendanceRecord.is_late)
    if department_id or position_id or schedule_id:
        query = query.join(Employee, AttendanceRecord.employee_id == Employee.id)
    for column, value in ((AttendanceRecord.employee_id, employee_id), (Employee.department_id, department_id), (Employee.position_id, position_id), (Employee.schedule_id, schedule_id)):
        if value:
            query = query.filter(column == value)
    if date_from:
        query = query.filter(AttendanceRecord.event_time >= date_from)
    if date_to:
        query = query.filter(AttendanceRecord.event_time <= date_to)
    order = AttendanceRecord.event_time, AttendanceRecord.id  # el id decide entre las del mismo segundo: siempre salen en el mismo orden
    marks = query.order_by(*(c.desc() if newest_first else c.asc() for c in order)).all()
    people = db.query(Employee).options(*WITH_DETAILS).filter(Employee.id.in_({m.employee_id for m in marks if m.employee_id}))
    return marks, {emp.id: emp for emp in people}


def _body_style(rows, font=None, wrap=False) -> int:
    """Formato de las celdas de datos: centradas, con borde gris y, si se pide, letra de color."""
    def prepare(cell):
        from openpyxl.styles import Alignment, Border, Font, Side
        side = Side(style="thin", color="CCCCCC")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=wrap or None)
        cell.border = Border(left=side, right=side, top=side, bottom=side)
        if font:
            cell.font = Font(color=font, bold=True)
    return rows.style((font, wrap), prepare)


def generate_excel_report(
    db: Session,
    employee_id: Optional[int] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    department_id: Optional[int] = None,
    position_id: Optional[int] = None,
    schedule_id: Optional[int] = None,
) -> bytes:
    """Genera un reporte Excel con los registros de asistencia filtrados."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    records, people = find_marks(db, True, employee_id, date_from, date_to, department_id, position_id, schedule_id)

    wb = Workbook()
    ws = wb.active
    ws.title = "Asistencia"

    # Estilos
    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_fill = PatternFill("solid", fgColor="1e3a5f")
    center = Alignment(horizontal="center", vertical="center")
    thin = Side(style="thin", color="CCCCCC")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    headers = ["#", "Empleado", "Código", "Departamento", "Fecha", "Hora", "Tipo", "Método de autenticación", "Tardanza"]
    ws.append(headers)

    for col_idx, _ in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = center
        cell.border = border

    # Datos
    rows = SheetRows(wb)
    plain, red = _body_style(rows), _body_style(rows, "CC0000")
    usual, late = [plain] * len(headers), [plain] * (len(headers) - 1) + [red]
    for i, r in enumerate(records, 1):
        emp = people.get(r.employee_id)
        row = [
            i,
            emp.full_name if emp else "Desconocido",
            emp.employee_code if emp else "-",
            emp.department.name if emp and emp.department else "-",
            r.event_time.strftime("%d/%m/%Y"),
            r.event_time.strftime("%H:%M:%S"),
            "Entrada" if r.event_type == "entry" else "Salida",
            METHODS.get(r.auth_method, r.auth_method) or "-",
            "Sí" if r.is_late else "No",
        ]
        rows.add(ws, i + 1, row, late if r.is_late else usual)

    # Anchos de columna
    col_widths = [5, 28, 12, 20, 14, 12, 10, 26, 10]
    for i, width in enumerate(col_widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = width

    ws.freeze_panes = "A2"

    return rows.save()

def generate_consolidated_excel(
    db: Session,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    department_id: Optional[int] = None,
    position_id: Optional[int] = None,
    schedule_id: Optional[int] = None,
    columns: Optional[list] = None,
) -> bytes:
    """Genera un reporte consolidado en Excel con entrada y salida en la misma fila por día."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    from collections import defaultdict

    records, people = find_marks(db, False, None, date_from, date_to, department_id, position_id, schedule_id)

    # Agrupar por (empleado, fecha)
    data_map = defaultdict(lambda: {"entries": [], "exits": []})
    employee_cache = people

    for r in records:
        if not r.employee_id:
            continue
        emp_id = r.employee_id
        day = r.event_time.date()
        if r.event_type == "entry":
            data_map[(emp_id, day)]["entries"].append(r)
        else:
            data_map[(emp_id, day)]["exits"].append(r)

    # Ordenar por fecha desc, luego nombre empleado
    sorted_keys = sorted(
        data_map.keys(),
        key=lambda k: (k[1], employee_cache.get(k[0]).last_name if employee_cache.get(k[0]) else ""),
        reverse=True
    )

    wb = Workbook()
    ws = wb.active
    ws.title = "Consolidado diario"

    # Estilos
    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_fill = PatternFill("solid", fgColor="1e3a5f")
    center = Alignment(horizontal="center", vertical="center")
    thin = Side(style="thin", color="CCCCCC")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    all_cols = [
        ("period", "Fecha"),
        ("employee_code", "Código"),
        ("employee_name", "Empleado"),
        ("department", "Departamento"),
        ("punches", "Hora de entrada"),
        ("punches", "Hora de salida"),
        ("schedule", "Horario"),
        ("status", "Tardanza")
    ]

    active_cols = []
    for col_key, col_header in all_cols:
        if columns is None or col_key in columns:
            active_cols.append((col_key, col_header))

    headers = [h for _, h in active_cols]
    ws.append(headers)

    for col_idx, _ in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = center
        cell.border = border

    rows, longest = SheetRows(wb), [len(h) for h in headers]
    plain, red = _body_style(rows), _body_style(rows, "CC0000")
    usual, late = [plain] * len(headers), [red if h == "Tardanza" else plain for h in headers]
    row_num = 2
    for key in sorted_keys:
        emp_id, day = key
        emp = employee_cache.get(emp_id)
        if not emp:
            continue
            
        group = data_map[key]
        
        # Entrada: primer registro de entrada del día
        entry_time_str = "-"
        is_late_str = "No"
        if group["entries"]:
            first_entry = min(group["entries"], key=lambda r: r.event_time)
            entry_time_str = first_entry.event_time.strftime("%H:%M:%S")
            is_late_str = "Sí" if first_entry.is_late else "No"
            
        # Salida: último registro de salida del día
        exit_time_str = "-"
        if group["exits"]:
            last_exit = max(group["exits"], key=lambda r: r.event_time)
            exit_time_str = last_exit.event_time.strftime("%H:%M:%S")

        full_row_data = {
            "period": day.strftime("%d/%m/%Y"),
            "employee_code": emp.employee_code,
            "employee_name": emp.full_name,
            "department": emp.department.name if emp.department else "-",
            "punches_in": entry_time_str,
            "punches_out": exit_time_str,
            "schedule": f"{emp.schedule.name} ({emp.schedule.work_start_time}-{emp.schedule.work_end_time})" if emp.schedule_id and emp.schedule else f"{emp.work_start_time} - {emp.work_end_time}",
            "status": is_late_str
        }

        row = []
        for col_key, col_header in active_cols:
            if col_header == "Hora de entrada":
                row.append(full_row_data["punches_in"])
            elif col_header == "Hora de salida":
                row.append(full_row_data["punches_out"])
            else:
                row.append(full_row_data[col_key])

        rows.add(ws, row_num, row, late if is_late_str == "Sí" else usual)
        longest = [max(n, len(str(value or ""))) for n, value in zip(longest, row)]
        row_num += 1

    # Anchos de columna
    for i, n in enumerate(longest, 1):
        ws.column_dimensions[get_column_letter(i)].width = max(n + 3, 10)

    ws.freeze_panes = "A2"

    return rows.save()

def generate_attendance_excel(summaries: list, granularity: str, columns: Optional[list] = None) -> bytes:
    """Genera un reporte consolidado con horarios y granularidad en Excel."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = f"Reporte {granularity.capitalize()}"

    # Estilos
    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_fill = PatternFill("solid", fgColor="1e3a5f")
    center = Alignment(horizontal="center", vertical="center")
    thin = Side(style="thin", color="CCCCCC")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    if granularity == "daily":
        all_cols = [
            ("employee_name", "Empleado"),
            ("employee_code", "Código"),
            ("department", "Departamento"),
            ("period", "Fecha"),
            ("schedule", "Horario"),
            ("punches", "Entrada"),
            ("punches", "Salida a almuerzo"),
            ("punches", "Regreso de almuerzo"),
            ("punches", "Salida"),
            ("status", "Estado")
        ]
    else:
        all_cols = [
            ("employee_name", "Empleado"),
            ("employee_code", "Código"),
            ("department", "Departamento"),
            ("period", "Período"),
            ("schedule", "Horario"),
            ("status", "Con asistencia"),
            ("status", "Con tardanza"),
            ("status", "Marcaciones incompletas"),
            ("punches", "Total de marcaciones")
        ]

    active_cols = []
    for col_key, col_header in all_cols:
        if columns is None or col_key in columns:
            active_cols.append((col_key, col_header))

    headers = [h for _, h in active_cols]
    ws.append(headers)

    for col_idx, _ in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = center
        cell.border = border

    rows, longest = SheetRows(wb), [len(h) for h in headers]
    row_num = 2
    for s in summaries:
        if granularity == "daily":
            def format_time(iso_str):
                if not iso_str:
                    return "-"
                try:
                    return datetime.fromisoformat(iso_str).strftime("%H:%M")
                except:
                    return "-"

            def shift_end(t):
                next_day = t["start"] and t["end"][:10] > t["start"][:10]
                return format_time(t["end"]) + (" (día sig.)" if next_day else "")

            is_split = s["schedule_type"] == "split"
            entry_1 = format_time(s["punches"]["entry_1"])
            exit_1 = format_time(s["punches"]["exit_1"]) if is_split else "-"
            entry_2 = format_time(s["punches"]["entry_2"]) if is_split else "-"
            exit_2 = format_time(s["punches"]["exit_2"]) if is_split else format_time(s["punches"]["exit_1"])

            kind, status = day_status(s)
            if s["turns"]:  # sin horas fijas: pueden empezar dos turnos el mismo día, y terminar al siguiente
                entry_1 = "\n".join(format_time(t["start"]) if t["start"] else "Sin entrada" for t in s["turns"])
                exit_2 = "\n".join(shift_end(t) if t["end"] else "-" if t["state"] == "open" else "Sin salida" for t in s["turns"])

            # Horarios con tardanza por entrada
            late_1 = s.get("late_entry_1_minutes", 0) if s.get("mark_late_entries") else 0
            late_2 = s.get("late_entry_2_minutes", 0) if s.get("mark_late_entries") else 0
            missing_e1 = s.get("missing_entry_1", False) and not s.get("justification")
            if missing_e1:
                entry_1 = "-\nSin marcación de entrada"
            elif late_1 and entry_1 != "-":
                entry_1 = f"{entry_1}\nTardanza +{late_1} min"
            if late_2 and entry_2 != "-":
                entry_2 = f"{entry_2}\nTardanza +{late_2} min"

            try:
                formatted_date = datetime.strptime(s["date"], "%Y-%m-%d").strftime("%d/%m/%Y")
            except:
                formatted_date = s["date"]

            full_row_data = {
                "employee_name": s["employee_name"],
                "employee_code": s["employee_code"],
                "department": s["department"],
                "period": formatted_date,
                "schedule": "Jornada partida" if is_split else ("Jornada continua" if s["schedule_type"] == "continuous" else ("Flexible" if s["schedule_type"] == "flexible" else "Sin horario")),
                "punches_e1": entry_1,
                "punches_x1": exit_1,
                "punches_e2": entry_2,
                "punches_x2": exit_2,
                "status": status
            }

            row = []
            for col_key, col_header in active_cols:
                if col_header == "Entrada":
                    row.append(full_row_data["punches_e1"])
                elif col_header == "Salida a almuerzo":
                    row.append(full_row_data["punches_x1"])
                elif col_header == "Regreso de almuerzo":
                    row.append(full_row_data["punches_e2"])
                elif col_header == "Salida":
                    row.append(full_row_data["punches_x2"])
                else:
                    row.append(full_row_data[col_key])
        else:
            try:
                p_start = datetime.strptime(s["period_start"], "%Y-%m-%d").strftime("%d/%m/%Y")
                p_end = datetime.strptime(s["period_end"], "%Y-%m-%d").strftime("%d/%m/%Y")
                period_str = f"{p_start} - {p_end}"
            except:
                period_str = f"{s['period_start']} - {s['period_end']}"

            full_row_data = {
                "employee_name": s["employee_name"],
                "employee_code": s["employee_code"],
                "department": s["department"],
                "period": period_str,
                "schedule": "Jornada partida" if s["schedule_type"] == "split" else ("Jornada continua" if s["schedule_type"] == "continuous" else ("Flexible" if s["schedule_type"] == "flexible" else "Sin horario")),
                "status_p": "Sí" if s["is_present"] else "No",
                "status_l": "Sí" if s["is_late"] else "No",
                "status_m": "Sí" if s["missing_punches"] else "No",
                "punches": s["total_raw_events"]
            }

            row = []
            for col_key, col_header in active_cols:
                if col_header == "Con asistencia":
                    row.append(full_row_data["status_p"])
                elif col_header == "Con tardanza":
                    row.append(full_row_data["status_l"])
                elif col_header == "Marcaciones incompletas":
                    row.append(full_row_data["status_m"])
                else:
                    row.append(full_row_data[col_key])

        looks = []
        for header_name, value in zip(headers, row):
            wrap, font = False, None
            if granularity == "daily" and s["turns"] and header_name in ("Entrada", "Salida"):
                wrap = True
                if "Sin " in str(value):
                    font = "B45309"
            elif granularity == "daily" and header_name in ("Entrada", "Regreso de almuerzo") and "\n" in str(value or ""):
                wrap, font = True, "B91C1C" if "Sin marcación" in str(value) else "B45309"
            if granularity == "daily" and header_name == "Estado":
                font = {"absent": "B91C1C", "late": "B45309", "review": "B45309", "ontime": "15803D", "justified": "15803D"}.get(kind, "64748B")
            elif granularity != "daily":
                if header_name == "Con tardanza" and s["is_late"]:
                    font = "FFB300"
                elif header_name == "Marcaciones incompletas" and s["missing_punches"]:
                    font = "FFA000"
            looks.append(_body_style(rows, font, wrap))
        rows.add(ws, row_num, row, looks)
        longest = [max(n, *map(len, str(value or "").split("\n"))) for n, value in zip(longest, row)]

        row_num += 1

    for i, n in enumerate(longest, 1):
        ws.column_dimensions[get_column_letter(i)].width = max(n + 3, 10)

    ws.freeze_panes = "A2"
    return rows.save()
