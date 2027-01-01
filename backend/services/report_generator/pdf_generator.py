"""
Generador de reportes PDF utilizando ReportLab.
"""
import io
import logging
from collections import defaultdict
from datetime import date, datetime
from typing import Optional
from xml.sax.saxutils import escape

from PIL import Image as Picture, ImageChops, ImageOps
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas
from reportlab.platypus import Flowable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.orm import Session, joinedload

from backend.models import AttendanceRecord, Employee, SystemConfig
from backend.services.assets import uploads_root
from backend.services.attendance_processor import day_counts, day_status, late_minutes, punctuality, shifts_of
from backend.utils import get_local_now

logger = logging.getLogger(__name__)

WIDTH = A4[0] - 3 * cm
INK, SOFT, LINE, SHADE = (colors.HexColor(c) for c in ("#17212f", "#5b687a", "#d5dbe3", "#f1f4f7"))
AMBER = colors.HexColor("#8a5300")
# Los mismos colores de los gráficos de la web. El texto usa un tono más oscuro para leerse bien impreso
FILL = {"ontime": "#12946a", "extra": "#8fd0b8", "late": "#d99a00", "absent": "#c94a4a", "unmarked": "#8a94a3", "pending": "#c3cad4", "off": "#dfe4ea"}
TEXT = {"ontime": "#0b6b4c", "justified": "#0b6b4c", "late": "#8a5300", "review": "#8a5300", "absent": "#b02a2a", "unmarked": "#5b687a", "pending": "#5b687a", "off": "#5b687a", "leave": "#5a3fb0"}
MONTHS = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()
WEEKDAYS = "lun mar mié jue vie sáb dom".split()


def _get_system_config() -> dict:
    """Nombre, logo y color de la institución."""
    from backend.database import SessionLocal
    db = SessionLocal()
    try:
        cfg = db.query(SystemConfig).first()
        return {
            "system_name": (cfg and cfg.system_name) or "Control de Asistencia",
            "company_name": (cfg and cfg.company_name) or "",
            "logo_path": cfg and cfg.logo_path,
            "primary_color": (cfg and cfg.primary_color) or "#1e3a5f",
        }
    finally:
        db.close()


def _picture(path: Optional[str], square: bool = False) -> Optional[ImageReader]:
    """Foto o logo reducidos al tamaño en que se imprimen, sin deformarlos. None si no hay archivo o no se puede leer."""
    if not path:
        return None
    try:
        with Picture.open(uploads_root() / path.split("?")[0].lstrip("/").removeprefix("uploads/")) as img:
            img.draft("RGB", (480, 480))
            img = ImageOps.exif_transpose(img).convert("RGBA")
            if square:
                img = ImageOps.fit(img, (240, 240))
            flat = Picture.new("RGB", img.size, "white")
            flat.paste(img, mask=img)
            if not square:  # sin el margen blanco del archivo, que lo haría ver diminuto
                blank = ImageChops.difference(flat, Picture.new("RGB", flat.size, "white")).convert("L").point(lambda v: 255 if v > 20 else 0)
                flat = ImageOps.contain(flat.crop(blank.getbbox()), (480, 240))
        buf = io.BytesIO()
        flat.save(buf, "JPEG", quality=85)
        buf.seek(0)
        return ImageReader(buf)
    except Exception as e:
        logger.warning(f"No se pudo leer la imagen {path} para el PDF: {e}")
        return None


def _name(text: str) -> str:
    small = {"de", "del", "la", "las", "los", "y"}
    return " ".join(w if i and w in small else w.capitalize() for i, w in enumerate((text or "").lower().split()))


def _clock(iso: Optional[str]) -> str:
    return iso[11:16] if iso else ""


def _hours(minutes: Optional[int]) -> str:
    return "—" if minutes is None else f"{minutes // 60} h {minutes % 60:02d} min"


def _period(first: date, last: date) -> str:
    """1 al 31 de diciembre de 2026"""
    end = f"{last.day} de {MONTHS[last.month - 1]} de {last.year}"
    if first == last:
        return end
    if (first.year, first.month) == (last.year, last.month):
        return f"{first.day} al {end}"
    year = "" if first.year == last.year else f" de {first.year}"
    return f"{first.day} de {MONTHS[first.month - 1]}{year} al {end}"


def _shift_text(shift: tuple) -> str:
    name, start, end = shift
    return f"{name}, {start} a {end}" if start and end else f"{name}, sin hora fija"


class _Canvas(canvas.Canvas):
    """Pie de página con «Página 1 de N»: el total solo se sabe al terminar."""
    person = ""
    company = ""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._pages = []
        self._made = f"Generado el {get_local_now():%d/%m/%Y %H:%M}"

    def showPage(self):
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        for page in self._pages:
            self.__dict__.update(page)
            self.setStrokeColor(LINE)
            self.setLineWidth(0.5)
            self.line(1.5 * cm, 1.25 * cm, A4[0] - 1.5 * cm, 1.25 * cm)
            self.setFillColor(SOFT)
            self.setFont("Helvetica", 7.5)
            self.drawString(1.5 * cm, 0.85 * cm, " · ".join(t for t in (self.company, self.person) if t)[:85])
            self.drawRightString(A4[0] - 1.5 * cm, 0.85 * cm, f"{self._made} · Página {self._pageNumber} de {len(self._pages)}")
            super().showPage()
        super().save()


class _Header(Flowable):
    """Institución y período arriba; debajo, la persona con su foto."""
    def __init__(self, cfg: dict, period: str, name: str, facts: list, photo):
        super().__init__()
        self.cfg, self.period, self.name, self.photo = cfg, period, name, photo
        self.facts = [Paragraph(f'<font color="#5b687a">{label}</font>&nbsp; {escape(value)}', FACT) for label, value in facts]
        self.title = Paragraph(escape(name), NAME)

    def wrap(self, width, height):
        self.width, self.column = width, (width - 2.6 * cm) / 2
        self.title_h = self.title.wrap(width - 2.6 * cm, height)[1]
        sizes = [p.wrap(self.column - 0.4 * cm, height)[1] for p in self.facts]
        self.rows = [max(sizes[i:i + 2]) for i in range(0, len(sizes), 2)]
        self.body = max(2.2 * cm, self.title_h + 4 + sum(self.rows))
        self.height = 1.75 * cm + self.body
        return width, self.height

    def draw(self):
        c, top = self.canv, self.height
        c.person = self.name
        left = 0
        if self.cfg["logo"]:
            w, h = self.cfg["logo"].getSize()
            scale = min(1.2 * cm / h, 4 * cm / w)
            c.drawImage(self.cfg["logo"], 0, top - 0.6 * cm - h * scale / 2, w * scale, h * scale)
            left = w * scale + 0.35 * cm
        c.setFillColor(INK)
        c.setFont("Helvetica-Bold", 11.5)
        c.drawString(left, top - 0.75 * cm, self.cfg["company_name"][:42])
        c.setFillColor(self.cfg["color"])
        c.setFont("Helvetica-Bold", 13)
        c.drawRightString(self.width, top - 0.5 * cm, "Reporte de asistencia")
        c.setFillColor(SOFT)
        c.setFont("Helvetica", 9)
        c.drawRightString(self.width, top - 0.98 * cm, self.period)
        c.setStrokeColor(self.cfg["color"])
        c.setLineWidth(1.5)
        c.line(0, top - 1.4 * cm, self.width, top - 1.4 * cm)

        size, top = 2.1 * cm, top - 1.75 * cm
        c.saveState()
        shape = c.beginPath()
        shape.roundRect(0, top - size, size, size, 6)
        c.clipPath(shape, stroke=0, fill=0)
        if self.photo:
            c.drawImage(self.photo, 0, top - size, size, size)
        else:
            c.setFillColor(SHADE)
            c.rect(0, top - size, size, size, fill=1, stroke=0)
            c.setFillColor(SOFT)
            c.setFont("Helvetica-Bold", 20)
            c.drawCentredString(size / 2, top - size / 2 - 7, "".join(w[0] for w in self.name.split()[:2]).upper())
        c.restoreState()
        x, y = 2.6 * cm, top - self.title_h
        self.title.drawOn(c, x, y)
        y -= 4
        for i, height in enumerate(self.rows):
            for column, fact in enumerate(self.facts[i * 2:i * 2 + 2]):
                fact.drawOn(c, x + column * self.column, y - fact.height)
            y -= height


class _ShareBar(Flowable):
    """Barra con el reparto de los días. La leyenda lleva el número y el mismo orden, para leerla sin color."""
    def __init__(self, parts: list):
        super().__init__()
        self.parts = [p for p in parts if p[2]]

    def wrap(self, width, height):
        self.width, self.height = width, 0.95 * cm
        return width, self.height

    def draw(self):
        c, gap = self.canv, 1.5
        total, usable = sum(p[2] for p in self.parts), self.width - 1.5 * (len(self.parts) - 1)
        x, y = 0, self.height - 11
        for kind, _, n in self.parts:
            w = usable * n / total
            c.setFillColor(colors.HexColor(FILL[kind]))
            c.rect(x, y, w, 11, fill=1, stroke=0)
            if w > 16:
                c.setFillColor(colors.white if kind in ("ontime", "absent") else INK)
                c.setFont("Helvetica-Bold", 7.5)
                c.drawCentredString(x + w / 2, y + 3, str(n))
            x += w + gap
        x = 0
        for kind, label, n in self.parts:
            c.setFillColor(colors.HexColor(FILL[kind]))
            c.rect(x, 2, 6, 6, fill=1, stroke=0)
            text = f"{label}: {n}"
            c.setFillColor(INK)
            c.setFont("Helvetica", 8)
            c.drawString(x + 9, 2, text)
            x += 9 + stringWidth(text, "Helvetica", 8) + 14


NAME = ParagraphStyle("name", fontName="Helvetica-Bold", fontSize=13, leading=16, textColor=INK)
FACT = ParagraphStyle("fact", fontName="Helvetica", fontSize=8.5, leading=12.5, textColor=INK)
NOTE = ParagraphStyle("note", fontName="Helvetica", fontSize=7.5, leading=10, textColor=SOFT)


def _day_table(days: list, columns: Optional[list], total: dict) -> tuple:
    """Columnas, filas, total y estilos de la tabla diaria."""
    split = any(s["schedule_type"] == "split" for s in days)
    shifts = shifts_of(days)
    first, last = days[0]["date"], days[-1]["date"]
    today = get_local_now().date().isoformat()
    heads = [("period", "Fecha", 2.4), ("schedule", "Turno", 4.2), ("punches", "Entrada", 2.6), ("punches", "Salida a almuerzo", 3.0),
             ("punches", "Regreso de almuerzo", 3.7), ("punches", "Salida", 2.4), ("hours", "Horas", 2.3), ("status", "Estado", 3.4)]
    hidden = set() if split else {"Salida a almuerzo", "Regreso de almuerzo"}
    if len(shifts) < 2:
        hidden.add("Turno")
    keep = [i for i, (key, title, _) in enumerate(heads) if title not in hidden and (not columns or key in columns)]
    rows, style = [], []
    for n, s in enumerate(days, 1):
        day, p = date.fromisoformat(s["date"]), s["punches"]
        kind, status = day_status(s)
        late_in, late_back = late_minutes(s)
        is_split = s["schedule_type"] == "split"
        exit_key = "exit_2" if is_split else "exit_1"
        # Hoy todavía puede marcar: no se dice que falta
        missing = s["is_present"] and s["missing_punches"] and not s["justification"] and s["date"] < today

        def mark(key, late=0, label="Sin marcación"):
            text = _clock(p[key])
            return f"{text} · {late} min" if text and late else text or (label if missing else "—")

        def shift(t, key):
            if not t[key]:
                return "—" if t["state"] == "open" else "Sin entrada" if key == "start" else "Sin salida"
            return _clock(t[key]) + ("*" if key == "end" and t["start"] and t["end"][:10] > t["start"][:10] else "")

        label = f"{WEEKDAYS[day.weekday()]} {day.day:02d}"
        if first[:7] != last[:7]:
            label += f" {MONTHS[day.month - 1][:3]}" + (f" {day.year}" if first[:4] != last[:4] else "")
        cells = [label, _shift_text((s["schedule_name"], s["work_start"], s["work_end"]))[:34] if s["schedule_type"] not in ("off", "none") else "—",
                 mark("entry_1", late_in, "Sin entrada"), mark("exit_1") if is_split else "—", mark("entry_2", late_back) if is_split else "—",
                 mark(exit_key, label="Sin salida"), _hours(s["minutes_worked"]), status]
        if s["turns"]:  # sin horas fijas: pueden empezar dos turnos el mismo día
            cells[2], cells[5] = (" y ".join(shift(t, key) for t in s["turns"]) for key in ("start", "end"))
        for column, i in enumerate(keep):
            text = cells[i]
            if heads[i][0] == "punches" and ("min" in text or "Sin " in text):
                style.append(("TEXTCOLOR", (column, n), (column, n), AMBER))
            if heads[i][0] == "status":
                style += [("TEXTCOLOR", (column, n), (column, n), colors.HexColor(TEXT[kind])), ("FONTNAME", (column, n), (column, n), "Helvetica-Bold")]
        if kind in ("off", "leave"):
            style.append(("BACKGROUND", (0, n), (-1, n), SHADE))
        rows.append([cells[i] for i in keep])
    totals = {"Fecha": "Total", "Horas": _hours(total["minutes_worked"])}
    return [heads[i] for i in keep], rows, [totals.get(heads[i][1], "") for i in keep], style


def _group_table(rows: list, columns: Optional[list], total: dict) -> tuple:
    """Columnas, filas, total y estilos por semana o por mes: cada fila cuenta sus días."""
    heads = [("period", "Período", 4.6), ("status", "Asistió", 2.2), ("status", "A tiempo", 2.2), ("status", "Tardanza", 2.2),
             ("status", "Ausente", 2.2), ("status", "Sin marcación", 2.4), ("hours", "Horas", 2.6)]
    hidden = set() if total["unmarked"] else {"Sin marcación"}
    if not total["attended_fixed"]:
        hidden |= {"A tiempo", "Tardanza"}
    keep = [i for i, (key, title, _) in enumerate(heads) if title not in hidden and (not columns or key in columns)]

    def cells(c, label):
        values = [label, c["present"], c["ontime"], c["late"], c["absent"], c["unmarked"], _hours(c["minutes_worked"])]
        return [str(values[i]) for i in keep]
    rows_text = [cells(s["counts"], "{:%d/%m/%Y} a {:%d/%m/%Y}".format(
        date.fromisoformat(s["period_start"]), date.fromisoformat(s["period_end"]))) for s in rows]
    return [heads[i] for i in keep], rows_text, cells(total, "Total"), []


def _person_page(rows: list, granularity: str, columns: Optional[list], cfg: dict, period: str, extra: dict) -> list:
    """Hoja de una persona: encabezado, cifras, barra y tabla."""
    daily, first = granularity == "daily", rows[0]
    if daily:
        total, shifts = day_counts(rows), shifts_of(rows)
    else:
        total = {key: sum(s["counts"][key] for s in rows) for key in first["counts"]}
        shifts = sorted({shift for s in rows for shift in s["shifts"]})
    if len(shifts) > 1:
        schedule = "Varios turnos" if daily else " / ".join(map(_shift_text, shifts[:3])) + (" y otros" if len(shifts) > 3 else "")
    else:
        schedule = _shift_text(shifts[0]) if shifts else "Sin horario asignado"
    facts = [("Código", first["employee_code"]), ("Departamento", (first["department"] or "").strip(" -")), ("Cargo", extra.get("position")), ("Horario", schedule)]
    photo = _picture(first.get("photo_path"), square=True)
    page = [_Header(cfg, period, _name(first["employee_name"]), [(k, str(v)) for k, v in facts if v], photo), Spacer(1, 0.3 * cm)]

    rate = punctuality(total)
    figures = [
        (total["present"], "Días asistidos", ""),
        ("—" if rate is None else f"{rate:g} %".replace(".", ","), "Puntualidad", "Sin hora fija" if rate is None and total["attended"] else ""),
        (total["late"], "Tardanzas", f"{_hours(total['late_minutes']).removeprefix('0 h ')} en total" if total["late_minutes"] else ""),
        (total["absent"], "Ausencias", ""),
        (total["unmarked"], "Sin marcación", ""),
        (_hours(total["minutes_worked"]), "Horas trabajadas", ""),
    ]
    cards = Table([[str(f[i]) for f in figures] for i in range(3)], colWidths=[WIDTH * w for w in (.155, .155, .165, .155, .155, .215)], rowHeights=[23, 11, 12])
    cards.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 14), ("TEXTCOLOR", (0, 0), (-1, 0), INK),
        ("FONT", (0, 1), (-1, 1), "Helvetica-Bold", 8), ("TEXTCOLOR", (0, 1), (-1, 1), INK),
        ("FONT", (0, 2), (-1, 2), "Helvetica", 7.5), ("TEXTCOLOR", (0, 2), (-1, 2), SOFT),
        ("BOX", (0, 0), (-1, -1), 0.7, LINE), ("LINEAFTER", (0, 0), (-2, -1), 0.7, LINE),
        ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 2), ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
    ]))
    page += [cards, Spacer(1, 0.3 * cm), _ShareBar([
        ("ontime", "A tiempo" if total["attended_fixed"] else "Asistió", total["ontime"]), ("extra", "Asistió en descanso o festivo", total["present"] - total["attended"]), ("late", "Tardanza", total["late"]), ("absent", "Ausente", total["absent"]),
        ("unmarked", "Sin marcación", total["unmarked"]),
        ("pending", "Pendiente", total["pending"]),
        ("off", "Descanso, festivo o novedad", total["days"] - sum(total[key] for key in ("present", "absent", "unmarked", "pending"))),
    ]), Spacer(1, 0.2 * cm)]

    build = _day_table if daily else _group_table
    heads, body, totals, style = build(rows, columns, total)
    if not heads:  # se eligieron solo columnas que no están en el PDF
        heads, body, totals, style = build(rows, None, total)
    data = [[title for _, title, _ in heads]] + body
    if any(totals[1:]) and len(body) > 1:
        data.append(totals)
        style += [("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"), ("LINEABOVE", (0, -1), (-1, -1), 0.8, SOFT)]
    scale = WIDTH / cm / sum(w for _, _, w in heads)
    table = Table(data, colWidths=[w * scale * cm for _, _, w in heads], rowHeights=[16] + [14] * (len(data) - 1), repeatRows=1)
    table.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("BACKGROUND", (0, 0), (-1, 0), cfg["color"]),
        ("FONT", (0, 1), (-1, -1), "Helvetica", 8), ("TEXTCOLOR", (0, 1), (-1, -1), INK), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE), ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 2), *style,
    ]))
    page.append(table)
    notes = []
    if granularity == "daily" and any(t["start"] and t["end"] and t["end"][:10] > t["start"][:10] for s in rows for t in s["turns"]):
        notes.append("<b>*</b> El turno terminó al día siguiente. Las horas cuentan en el día en que empezó.")
    if any(t["state"] == "review" for s in rows for t in s.get("turns", ())):
        notes.append("<b>Por revisar:</b> si falta una marcación o no está claro cuál es la entrada y cuál la salida, las horas de ese turno no se cuentan.")
    if total["unmarked"]:
        notes.append("<b>Sin marcación:</b> no hay marcaciones y el día no tenía una hora fija de entrada, por lo que no se registra como ausencia.")
    if total["incomplete"]:
        notes.append(f"En {total['incomplete']} {'día falta' if total['incomplete'] == 1 else 'días falta'} alguna marcación: las horas pueden estar incompletas{' y, si falta la de entrada, no se registra tardanza' if total['attended_fixed'] else ''}.")
    return page + [Spacer(1, 5)] * bool(notes) + [Paragraph(n, NOTE) for n in notes]


def generate_attendance_pdf(summaries: list, granularity: str, progress_callback=None, columns: Optional[list] = None, period: Optional[tuple] = None) -> bytes:
    """Reporte de asistencia en PDF, con una hoja por persona en orden alfabético."""
    cfg = _get_system_config()
    cfg["logo"] = _picture(cfg["logo_path"])
    try:
        cfg["color"] = colors.HexColor(cfg["primary_color"])
    except ValueError:
        cfg["color"] = colors.HexColor("#1e3a5f")
    grouped = defaultdict(list)
    for s in sorted(summaries, key=lambda s: s["date"]):
        grouped[s["employee_id"]].append(s)
    if not period and summaries:
        dates = sorted(s.get(key) or s["date"] for s in summaries for key in ("period_start", "period_end"))
        period = date.fromisoformat(dates[0]), date.fromisoformat(dates[-1])
    when = _period(*period) if period else ""

    def progress(value):
        if progress_callback:
            progress_callback(min(int(value), 100))

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=1.1 * cm, bottomMargin=1.5 * cm, leftMargin=1.5 * cm - 6, rightMargin=1.5 * cm - 6,
                            title=f"Reporte de asistencia, {when}", author=cfg["company_name"])
    if not grouped:
        title = ParagraphStyle("empty", parent=NAME, textColor=cfg["color"])
        pages = [Paragraph("Reporte de asistencia", title), Paragraph(when, FACT), Spacer(1, 0.6 * cm),
                 Paragraph("No hay registros para los filtros y las fechas elegidas.", FACT)]
    else:
        from backend.database import SessionLocal
        db = SessionLocal()
        try:
            people = db.query(Employee).options(joinedload(Employee.position)).filter(Employee.id.in_(list(grouped)))
            extra = {e.id: {"position": e.position.name if e.position else None} for e in people}
        finally:
            db.close()
        pages = []
        order = sorted(grouped, key=lambda eid: grouped[eid][0]["employee_name"].lower())
        for n, eid in enumerate(order, 1):
            pages += _person_page(grouped[eid], granularity, columns, cfg, when, extra.get(eid, {})) + [PageBreak()]
            progress(n / len(order) * 50)
        doc.setProgressCallBack(lambda kind, value: progress(50 + value / len(order) * 50) if kind == "PAGE" else None)
    _Page = type("_Page", (_Canvas,), {"company": cfg["company_name"]})
    doc.build(pages, canvasmaker=_Page)
    progress(100)
    return buf.getvalue()


def generate_pdf_report(
    db: Session,
    employee_id: Optional[int] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    department_id: Optional[int] = None,
    position_id: Optional[int] = None,
    schedule_id: Optional[int] = None,
) -> bytes:
    """Genera un reporte PDF simple de formato horizontal (landscape) para todos los registros de asistencia."""
    query = db.query(AttendanceRecord).join(
        Employee, AttendanceRecord.employee_id == Employee.id, isouter=True
    )
    if employee_id:
        query = query.filter(AttendanceRecord.employee_id == employee_id)
    if department_id:
        query = query.filter(Employee.department_id == department_id)
    if position_id:
        query = query.filter(Employee.position_id == position_id)
    if schedule_id:
        query = query.filter(Employee.schedule_id == schedule_id)
    if date_from:
        query = query.filter(AttendanceRecord.event_time >= date_from)
    if date_to:
        query = query.filter(AttendanceRecord.event_time <= date_to)

    records = query.order_by(AttendanceRecord.event_time.desc()).all()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), topMargin=2*cm, bottomMargin=2*cm)

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("title", parent=styles["Title"], fontSize=16, textColor=colors.HexColor("#1e3a5f"))
    sub_style = ParagraphStyle("sub", parent=styles["Normal"], fontSize=9, textColor=colors.grey)

    elements = [
        Paragraph("Reporte de Asistencia", title_style),
        Paragraph(f"Generado: {get_local_now().strftime('%d/%m/%Y %H:%M')} — Total registros: {len(records)}", sub_style),
        Spacer(1, 0.5*cm),
    ]

    data = [["#", "Empleado", "Código", "Departamento", "Fecha", "Hora", "Tipo", "Tardanza"]]
    for i, r in enumerate(records, 1):
        emp = r.employee
        data.append([
            str(i),
            emp.full_name if emp else "Desconocido",
            emp.employee_code if emp else "-",
            emp.department.name if emp and emp.department else "-",
            r.event_time.strftime("%d/%m/%Y"),
            r.event_time.strftime("%H:%M"),
            "Entrada" if r.event_type == "entry" else "Salida",
            "Sí" if r.is_late else "No",
        ])

    table = Table(data, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a5f")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f0f4f8")]),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CCCCCC")),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(table)

    doc.build(elements)
    return buf.getvalue()


def generate_absences_pdf(absences: list, date_str: str) -> bytes:
    """Genera un reporte PDF vertical (A4) con las ausencias del día."""
    cfg = _get_system_config()
    primary_color_hex = cfg.get("primary_color") or "#1e3a5f"
    primary_color = colors.HexColor(primary_color_hex)
    
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        topMargin=1.5*cm, bottomMargin=1.5*cm, leftMargin=1.5*cm, rightMargin=1.5*cm
    )
    
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "AbsenceTitle", parent=styles["Title"],
        fontSize=18, leading=22, textColor=primary_color, alignment=0, fontName="Helvetica-Bold"
    )
    sub_style = ParagraphStyle(
        "AbsenceSub", parent=styles["Normal"],
        fontSize=10, leading=14, textColor=colors.HexColor("#64748b")
    )
    cell_style = ParagraphStyle(
        "AbsenceCell", parent=styles["Normal"],
        fontSize=9, leading=11, textColor=colors.HexColor("#1e293b")
    )
    cell_bold = ParagraphStyle(
        "AbsenceCellBold", parent=cell_style, fontName="Helvetica-Bold"
    )
    header_style = ParagraphStyle(
        "AbsenceHeader", parent=cell_bold, textColor=colors.white
    )
    
    elements = [
        Paragraph("REPORTE DIARIO DE AUSENCIAS", title_style),
        Paragraph(f"Fecha de reporte: <b>{date_str}</b> — Total ausencias: <b>{len(absences)}</b>", sub_style),
        Spacer(1, 0.2*cm),
        Paragraph(f"Sistema: {cfg.get('system_name')} | Empresa: {cfg.get('company_name')}", sub_style),
        Spacer(1, 0.8*cm),
    ]
    
    # Tabla de Ausentes
    data = [[
        Paragraph("Código", header_style),
        Paragraph("Empleado", header_style),
        Paragraph("Departamento", header_style),
        Paragraph("Detalles", header_style)
    ]]
    
    for a in absences:
        data.append([
            Paragraph(a.get("employee_code", "-"), cell_style),
            Paragraph(a.get("employee_name", "Desconocido"), cell_bold),
            Paragraph(a.get("department", "-"), cell_style),
            Paragraph(a.get("details", "-"), cell_style)
        ])
        
    table = Table(data, colWidths=[3.0*cm, 5.0*cm, 4.0*cm, 6.0*cm], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), primary_color),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(table)
    
    doc.build(elements)
    return buf.getvalue()
