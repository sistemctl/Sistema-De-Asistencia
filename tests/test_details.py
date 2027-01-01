"""Detalles que se ven: la página de dirección equivocada, el pie de los reportes y los nombres repetidos."""
import subprocess
from datetime import datetime

from simulator import D, M, app, finish, ok  # siempre primero: cambia la base por una temporal
from fastapi.testclient import TestClient

from backend.auth import get_password_hash
from backend.services.report_generator import pdf_generator as pdf

D.Base.metadata.create_all(D.engine)
db = D.SessionLocal()
company = "Clínica de prueba con un nombre bastante largo para el pie de la hoja"
area, other = M.Department(name="Urgencias"), M.Department(name="Farmacia")
db.add_all([area, other, M.SystemConfig(company_name=company), M.User(username="admin", full_name="a", role="admin", hashed_password=get_password_hash("Clave123*"), is_active=True, permissions=[])])
db.flush()
who = M.Employee(employee_code="1", first_name="Ana María", last_name="Ejemplo", department_id=area.id, is_active=True)
db.add_all([who, M.Position(name="Técnico en sistemas")])
db.flush()
db.add(M.AttendanceRecord(employee_id=who.id, event_time=datetime(2027, 1, 1, 6), event_type="entry", auth_method="face", device_event_id="1"))
db.commit()
web = TestClient(app, raise_server_exceptions=False)
web.headers["Authorization"] = f"Bearer {web.post('/api/auth/login', json=dict(username='admin', password='Clave123*')).json()['access_token']}"

browser = {"Accept": "text/html,application/xhtml+xml"}
lost = web.get("/no-existe", headers=browser)
ok("una dirección mal escrita muestra una página con salida", lost.status_code == 404 and "No encontramos esta página" in lost.text and 'href="/"' in lost.text)
ok("también dentro de una carpeta que existe", "No encontramos esta página" in web.get("/js/nada", headers=browser).text)
ok("el API sigue respondiendo con su propio aviso", web.get("/api/nada", headers=browser).json() == dict(detail="Not Found") and web.delete("/api/employees/departments/999").json() == dict(detail="Departamento no encontrado"))
ok("y un archivo que falta no devuelve una página", "html" not in web.get("/js/nada.js", headers={"Accept": "*/*"}).headers["content-type"])
ok("las páginas de siempre siguen igual", [web.get(p, headers=browser).status_code for p in ("/", "/app", "/privacidad")] == [200] * 3)


def words(content):
    return " ".join(subprocess.run(["pdftotext", "-layout", "-", "-"], input=content, capture_output=True, check=True).stdout.decode().split())


missing = [dict(employee_code=str(n), employee_name=f"Empleado {n}", department="Urgencias", details="Sin marcación") for n in range(70)]
for name, content in (("ausencias", pdf.generate_absences_pdf(missing, "01/01/2027")), ("marcaciones", pdf.generate_pdf_report(db))):
    text = words(content)
    ok(f"reporte de {name}: pie con ValeryTurnos, la clínica y la página", "Generado con ValeryTurnos el" in text and company in text and "Página 1 de" in text and "Sistema:" not in text, text[-300:])
ok("la numeración cuenta todas las hojas", "Página 2 de 2" in words(pdf.generate_absences_pdf(missing, "01/01/2027")) or "Página 3 de 3" in words(pdf.generate_absences_pdf(missing, "01/01/2027")))

make = lambda kind, name: web.post(f"/api/employees/{kind}", json=dict(name=name)).status_code  # noqa: E731
ok("no se crea dos veces por mayúsculas o tildes", [make("departments", "URGENCIAS"), make("positions", "TECNICO EN SISTEMAS"), make("departments", "UCI médica")] == [400, 400, 201])
rename = lambda id, name: web.put(f"/api/employees/departments/{id}", json=dict(name=name)).status_code  # noqa: E731
ok("corregir la escritura del propio sí, tomar el de otro no", [rename(other.id, "FARMACIA"), rename(other.id, "Farmacia"), rename(other.id, "urgencias")] == [200, 200, 400])

finish()
