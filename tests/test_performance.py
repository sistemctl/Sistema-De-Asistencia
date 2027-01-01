"""Rapidez de la web: cuánto se descarga, qué guarda el navegador y cuántas consultas hace cada pantalla.

Usa una base y fotos temporales. Uso: venv/bin/python tests/test_performance.py
"""
from concurrent.futures import ThreadPoolExecutor
import gzip
import io
import os
import re
import sys
import time
from datetime import timedelta
from pathlib import Path

from simulator import TODAY, D, M, app, folder, get_current_user, ok  # siempre primero: cambia la base por una temporal
import simulator

import sqlalchemy.event
from fastapi.testclient import TestClient
from PIL import Image

import backend.config as config
import backend.routers.employees as routes
from backend.auth import get_password_hash
from backend.services import assets, attendance_processor, devices, report_cache

faces = Path(folder.name) / "uploads" / "faces"
faces.mkdir(parents=True)
devices.UPLOADS_DIR = routes.UPLOADS_DIR = config.UPLOADS_DIR = faces
next(r for r in app.routes if getattr(r, "name", "") == "uploads").app = assets.Uploads(directory=str(faces.parent))
app.dependency_overrides[get_current_user] = lambda: M.User(id=1, username="admin", role="admin", is_active=True)
D.Base.metadata.create_all(D.engine)
web = TestClient(app)
raw = {"Accept-Encoding": "identity"}
frontend = Path(__file__).resolve().parent.parent / "frontend"


def photo(name, color, size=(480, 640)):
    image = Image.effect_noise(size, 40).convert("RGB")
    image.paste(color, (0, 0, size[0], size[1] // 2))
    image.save(faces / name, quality=85)


print("── Pantallas ──")
for address, stem in (("/", "index"), ("/panel", "app")):
    page = web.get(address)
    html = page.text
    files = re.findall(r'<(?:script|link)[^>]*?(?:src|href)="([^"]+)"', html)
    ok(f"{address} no depende de internet", not [f for f in files if f.startswith("http")], files)
    ok(f"{address} pide un archivo de código y uno de estilos", len([f for f in files if f.startswith("/assets/")]) == 2, files)
    ok(f"{address} no pide archivos sueltos", not [f for f in files if f.startswith(("/js/", "/static/")) and "fonts" not in f], files)
    ok(f"{address} siempre se pide de nuevo", "no-store" in page.headers["cache-control"])
    total = 0
    for file in [f for f in files if f.startswith("/assets/")]:
        packed, plain = web.get(file), web.get(file, headers=raw)
        ok(f"{file.split('.')[-1]} de {address}: comprimido, con el mismo contenido", packed.headers.get("content-encoding") == "gzip" and packed.content == plain.content and "content-encoding" not in plain.headers)
        ok(f"{file.split('.')[-1]} de {address}: se guarda un año", "immutable" in packed.headers["cache-control"] and "31536000" in packed.headers["cache-control"])
        total += int(packed.headers["content-length"])
    print(f"      {address}: {total // 1024} KB")
    ok(f"{address} descarga menos de 150 KB", total < 150 * 1024, total)

app_html = (frontend / "app.html").read_text()
code = web.get(re.search(r'src="(/assets/app[^"]+js)"', web.get("/panel").text)[1]).text
position = [code.find((frontend / u.lstrip("/")).read_text()) for u in re.findall(r'<script src="(/js/[^"?]+)', app_html.split("</head>")[1])]
ok("el código unido trae todos los archivos, en el mismo orden", min(position) >= 0 and position == sorted(position), position)
styles = web.get(re.search(r'href="(/assets/app[^"]+css)"', web.get("/panel").text)[1]).text
ok("los estilos unidos no piden otros estilos", "@import" not in styles)
fonts = re.findall(r"url\('?(/static/fonts/[^')]+)", styles)
ok("las letras existen y se guardan un año", len(fonts) == 3 and all(web.get(f).status_code == 200 and "immutable" in web.get(f).headers["cache-control"] for f in fonts), fonts)
ok("un archivo de otra versión no se entrega ni se guarda", web.get("/assets/app.000000000000.js").status_code == 404 and web.get("/assets/app.000000000000.js").headers["cache-control"] == "no-store")
wanted = set(re.findall(r"'([\w.-]+\.js)'", (frontend / "js/ui.js").read_text().split("_libs:")[1].split("_loading")[0]))
ok("las librerías que se cargan al usarlas están en el servidor, comprimidas y por un año", len(wanted) == 4 and all(
    web.get(f"/js/vendor/{f}").headers.get("content-encoding") == "gzip" and "immutable" in web.get(f"/js/vendor/{f}").headers["cache-control"] for f in wanted), wanted)
ok("el cuadro de turnos se descarga aparte, al abrirlo", "schedules_plan" not in app_html and all(web.get(f).status_code == 200 for f in ("/js/schedules_plan.js", "/static/schedules_plan.css")))
ok("los archivos sueltos se revisan siempre", web.get("/js/app.js").headers["cache-control"] == "no-cache")
worker = web.get("/sw.js").text
ok("el modo sin conexión conoce la versión y los archivos actuales", "asistencia-pwa-dev" not in worker and all(f in worker for f in re.findall(r'"(/assets/[^"]+)"', web.get("/panel").text)))
ok("una pantalla con un archivo faltante no impide arrancar", assets.load_bundle(frontend / "js") is None)

print("── Compresión y fotos ──")
with D.SessionLocal() as db:  # las fotos piden una sesión iniciada
    db.add(M.User(username="quien_mira", full_name="Quien mira", role="viewer", hashed_password=get_password_hash("Prueba123*"), is_active=True, permissions=["employees.view"]))
    db.commit()
assert web.post("/api/auth/login", json=dict(username="quien_mira", password="Prueba123*")).status_code == 200
departments = [M.Department(name=f"Área {i}") for i in range(12)]
schedules = [M.Schedule(name=f"Horario {i}", shift_type="continuous", work_start_time="07:00", work_end_time="16:00", work_days="1,2,3,4,5,6,7") for i in range(6)]
positions = [M.Position(name=f"Cargo {i}") for i in range(10)]
with D.SessionLocal() as db:
    db.add_all(departments + schedules + positions)
    db.flush()
    for i in range(40):
        photo(f"{5000 + i}.jpg", (i * 6, 90, 160))
        emp = M.Employee(employee_code=str(5000 + i), first_name="Persona", last_name=f"Número {i}", photo_path=f"faces/{5000 + i}.jpg", is_active=True,
                         department_id=departments[i % 12].id, schedule_id=schedules[i % 6].id, position_id=positions[i % 10].id)
        db.add(emp)
        db.flush()
        for d in range(10):
            for hour in (7, 16):
                db.add(M.AttendanceRecord(employee_id=emp.id, event_time=TODAY.replace(hour=hour, minute=i, second=0) - timedelta(days=d), auth_method="face",
                                          event_type="entry" if hour == 7 else "exit", device_event_id=f"{i}-{d}-{hour}"))
    db.commit()

listed = web.get("/api/employees?limit=100")
plain = web.get("/api/employees?limit=100", headers=raw)
ok("los datos viajan comprimidos y llegan iguales", listed.headers.get("content-encoding") == "gzip" and listed.json() == plain.json() and int(listed.headers["content-length"]) < len(plain.content) / 5)
ok("una respuesta pequeña no se comprime", "content-encoding" not in web.get("/api/health").headers)
excel = web.get(f"/api/reports/report?date_from={TODAY.date()}&date_to={TODAY.date()}&export=excel")
ok("Excel se entrega sin tocar", "content-encoding" not in excel.headers and excel.content[:2] == b"PK")
path = listed.json()[0]["photo_path"]
ok("la dirección de la foto no cambia en cada visita", path == web.get("/api/employees?limit=100").json()[0]["photo_path"] and re.fullmatch(r"faces/\d+\.jpg\?v=\d+", path), path)
full, small = web.get(f"/uploads/{path}"), web.get(f"/uploads/{path.replace('faces', 'thumbs')}")
image = Image.open(io.BytesIO(small.content))
ok("la miniatura pesa mucho menos y se ve completa", min(image.size) == 128 and len(small.content) < len(full.content) / 4, (image.size, len(small.content), len(full.content)))
ok("fotos: se guardan en el navegador, no en los intermediarios", all("private" in r.headers["cache-control"] and "immutable" in r.headers["cache-control"] and "content-encoding" not in r.headers for r in (full, small)))
ok("una foto sin fecha en la dirección se revisa siempre", web.get(f"/uploads/{path.split('?')[0]}").headers["cache-control"] == "private, no-cache")
name = path.split("?")[0].split("/")[1]
before = (faces / name).stat().st_mtime_ns
photo(name, (250, 250, 20))
os.utime(faces / name, ns=(before + 5_000_000, before + 5_000_000))
changed = next(e["photo_path"] for e in web.get("/api/employees?limit=100").json() if name in e["photo_path"])
ok("al cambiar la foto cambia la dirección y la miniatura", changed != path and web.get(f"/uploads/{changed.replace('faces', 'thumbs')}").content != small.content, changed)
(faces / name).unlink()
ok("sin foto no queda miniatura", web.get(f"/uploads/thumbs/{name}").status_code == 404 and not (faces.parent / "thumbs" / name).exists())
(faces / "danada.jpg").write_bytes(b"esto no es una foto")
damaged = web.get("/uploads/thumbs/danada.jpg?v=1")
ok("una foto dañada no rompe la página ni se guarda", damaged.status_code == 200 and "immutable" not in damaged.headers["cache-control"])
(Path(folder.name) / "secreto.jpg").write_bytes(b"x")
ok("no se puede salir de la carpeta de fotos", all(web.get(f"/uploads/{p}").status_code == 404 for p in ("thumbs/..%2f..%2fsecreto.jpg", "thumbs/%2e%2e/%2e%2e/secreto.jpg", "..%2fsecreto.jpg")))

print("── Consultas a la base ──")
queries = [0]
sqlalchemy.event.listen(D.engine, "before_cursor_execute", lambda *a: queries.__setitem__(0, queries[0] + 1))
month = f"date_from={TODAY.date() - timedelta(days=9)}&date_to={TODAY.date()}"
for address, limit in (("/api/dashboard/weekly", 12), ("/api/dashboard/kpis", 16), ("/api/dashboard/recent-events?limit=5", 5), ("/api/dashboard/kpis/details?type=total", 14), ("/api/dashboard/attention", 4),
                       ("/api/attendance?page_size=200", 5), ("/api/attendance/daily-summary?" + month, 12), ("/api/employees?limit=100", 8),
                       (f"/api/reports/report?{month}", 12), (f"/api/reports/analytics?{month}", 24), (f"/api/reports/analytics/batch?{month}", 14),
                       (f"/api/reports/analytics/details?type=punctuality&{month}", 15), (f"/api/reports/analytics/details?type=absences&{month}", 15),
                       (f"/api/reports/excel?{month}", 5), (f"/api/reports/consolidated?{month}", 5), (f"/api/reports/pdf?{month}", 6), (f"/api/reports/payroll?{month}", 20), (f"/api/attendance/review?{month}", 16)):
    report_cache.clear()
    queries[0] = 0
    status = web.get(address).status_code
    ok(f"{address.split('?')[0]}: {queries[0]} consultas (máximo {limit})", status == 200 and queries[0] <= limit, status)

print("── Resultados guardados unos segundos ──")
minute = attendance_processor.get_local_now().replace(second=0, microsecond=0)
attendance_processor.get_local_now = lambda: minute  # que no cambie el minuto en medio de la prueba
report, analytics = f"/api/reports/report?{month}", f"/api/reports/analytics?{month}"


def asked(address):
    """Consultas que hizo y la respuesta."""
    queries[0] = 0
    answer = web.get(address).json()
    return queries[0], answer


report_cache.clear()
first, second = asked(report), asked(report + "&page=2")
ok("pasar de página no repite el cálculo", first[0] > 3 and second[0] == 0 and second[1]["items"] != first[1]["items"], (first[0], second[0]))
again = asked(analytics), asked(analytics)
ok("Analíticas aprovecha lo ya calculado y se guarda completa", 0 < again[0][0] < 24 and again[1][0] == 0 and again[0][1] == again[1][1], [a[0] for a in again])
quick, full = asked(analytics + "&compare=false")[1], again[0][1]
without_trends = lambda d: {**d, "kpis": {k: v for k, v in d["kpis"].items() if not k.endswith("_trend")}}  # noqa: E731
ok("sin comparar da las mismas cifras", without_trends(quick) == without_trends(full))
ok("y no inventa la comparación", all(v is None for k, v in quick["kpis"].items() if k.endswith("_trend")) and full["kpis"]["total_lates_trend"] is not None, quick["kpis"])
report_cache.clear()
calculated, every_day = [], attendance_processor._every_day
attendance_processor._every_day = lambda *a: calculated.append(1) or every_day(*a)
with ThreadPoolExecutor(3) as pool:
    codes = list(pool.map(lambda a: web.get(a).status_code, (analytics + "&compare=false", f"/api/reports/analytics/batch?entity_type=general&{month}", f"/api/reports/analytics/details?type=punctuality&{month}")))
attendance_processor._every_day = every_day
ok("las tres partes de Analíticas, pedidas a la vez, hacen un solo cálculo", codes == [200] * 3 and len(calculated) == 1, (codes, len(calculated)))
worker = first[1]["items"][0]["employee_id"]
events = lambda: next(r["total_raw_events"] for r in asked(f"{report}&page_size=200")[1]["items"] if r["employee_id"] == worker and r["date"] == str(TODAY.date()))  # noqa: E731
before = events()
with D.SessionLocal() as db:
    db.add(M.SyncLog(status="success"))
    db.commit()
ok("la sincronización de cada minuto no descarta lo guardado", asked(report)[0] == 0)
with D.SessionLocal() as db:
    db.add(M.AttendanceRecord(employee_id=worker, event_time=TODAY.replace(hour=12, minute=0, second=0), auth_method="face", event_type="entry", device_event_id="nueva"))
    db.flush()
    ok("sin confirmar, los demás no ven la marcación", events() == before)
    db.commit()
ok("una marcación nueva se ve enseguida", events() == before + 1, (before, events()))
with D.SessionLocal() as db:
    db.query(M.AttendanceRecord).filter_by(device_event_id="nueva").delete()
    db.flush()
    db.rollback()
ok("un cambio deshecho no altera nada", events() == before + 1)
with D.SessionLocal() as db:
    db.query(M.Employee).filter_by(id=worker).update({"last_name": "Cambiado"})
    db.commit()
ok("un nombre cambiado se ve enseguida", any("Cambiado" in r["employee_name"] for r in asked(f"{report}&page_size=200")[1]["items"]))

print("── Excel ──")
from openpyxl import Workbook, load_workbook  # noqa: E402
from openpyxl.styles import Font  # noqa: E402
from backend.services.report_generator.sheet_rows import SheetRows  # noqa: E402

book = Workbook()
book.active.append(["Título"])
rows = SheetRows(book)
red = rows.style("rojo", lambda cell: setattr(cell, "font", Font(color="FF0000", bold=True)))
when = TODAY.replace(hour=7, minute=30, second=15)
values = ["Muñoz & <Hijos>", "=1+1", "dos\nlíneas", " con espacios ", 7, 7.5, when.date(), when, None, "raro\x07"]
rows.add(book.active, 2, values, [red] * len(values))
read = load_workbook(io.BytesIO(rows.save())).active
ok("los textos, números y fechas llegan iguales", [c.value for c in read[2]][:6] == values[:6] and [c.value for c in read[2]][8:] == [None, "raro"], [c.value for c in read[2]])
ok("un texto nunca es una fórmula", read["B2"].data_type != "f")
ok("conserva el formato y el título", read["A2"].font.b and read["A2"].font.color.rgb == "00FF0000" and read["A1"].value == "Título")
empty = load_workbook(io.BytesIO(web.get("/api/reports/excel?date_from=2001-01-01&date_to=2001-01-02").content)).active
ok("un Excel sin datos también abre", empty.max_row == 1 and empty["B1"].value == "Empleado")

print(f"\n{'Todo bien' if not simulator.failures else f'{simulator.failures} fallas'}")
sys.exit(bool(simulator.failures))
