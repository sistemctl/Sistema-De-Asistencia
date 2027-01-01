"""Base temporal y biométricos simulados para las pruebas. Se importa antes que nada: así ninguna toca la base ni los equipos reales."""
import json
import logging
import os
import re
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import sqlalchemy
import sqlalchemy.event

folder = tempfile.TemporaryDirectory()
real_engine = sqlalchemy.create_engine
sqlalchemy.create_engine = lambda *a, **k: real_engine(f"sqlite:///{folder.name}/prueba.db", connect_args={"timeout": 20})
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import database as D  # noqa: E402

# Como en PostgreSQL: la base revisa que las relaciones existan
sqlalchemy.event.listen(D.engine, "connect", lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"))
assert D.engine.dialect.name == "sqlite", "La prueba no usa la base temporal"

from backend import models as M  # noqa: E402,F401
from backend.auth import get_current_user  # noqa: E402,F401
from backend.main import app  # noqa: E402,F401
from backend.services import devices, scheduler as S  # noqa: E402,F401

logging.disable(logging.CRITICAL)
TZ = timezone(timedelta(hours=-5))
TODAY = datetime.now(TZ).replace(tzinfo=None, microsecond=0)
failures = 0


_reader = None


def fresh():
    """Sesión nueva para leer lo último guardado. Cierra la anterior: una sesión olvidada retiene la base."""
    global _reader
    if _reader:
        _reader.close()
    _reader = D.SessionLocal()
    return _reader


def api_routes(items=None, prefix=""):
    """Todas las rutas del sistema, con su dirección. FastAPI guarda las de cada módulo dentro de otro objeto: «app.routes» solo muestra unas pocas."""
    for r in app.routes if items is None else items:
        if hasattr(r, "original_router"):
            yield from api_routes(r.original_router.routes, prefix + r.include_context.prefix)
        elif getattr(r, "methods", None):
            yield prefix + r.path, r


def ok(name, condition, detail=""):
    global failures
    failures += not condition
    print(("ok    " if condition else "FALLA ") + name, "" if condition else detail)


class Fake:
    """Biométrico simulado: responde lo mismo que usa el cliente ISAPI."""

    def __init__(self):
        self.users, self.fps, self.faces, self.events, self.calls = {}, {}, set(), [], []
        self.online, self.auth, self.clock_error, self.zone, self.clock_locked = True, True, 0, -5, False
        self.reject_photo = self.ignore_block = False
        # Canal de avisos: los pendientes se entregan al conectarse, como el equipo real
        # Captura: lo que hay frente al equipo. None: no se acercó nadie. `progress`: veces que dice que todavía no termina
        self.camera, self.card, self.progress, self.pictures, self.late = None, None, 0, {}, 0
        self.hides_faces = False  # como Cede Lima: no entrega ni los rostros guardados ni la dirección de la captura
        # late: veces que se agota la espera antes de que llegue
        self.stream, self.pending, self.streams, self.stream_logins, self.heartbeat = True, [], 0, 0, 0.3
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def handle_any(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if not fake.online:
                    self.close_connection = True
                    return self.connection.close()
                if self.path.startswith("/LOCALS/pic/"):
                    found = None if fake.hides_faces else fake.camera if "captura" in self.path else fake.pictures.get(self.path.rsplit("/", 1)[1].split(".")[0])
                    self.send_response(200 if found else 404)
                    self.send_header("Content-Length", str(len(found or b"")))
                    self.end_headers()
                    return self.wfile.write(found or b"")
                fake.calls.append((self.command, self.path.split("/ISAPI")[1].split("?")[0]))
                if "subscribeEvent" in self.path:
                    return self.notify()
                status, body = (200, fake.reply(self.command, self.path, raw)) if fake.auth else (401, "{}")
                if isinstance(body, tuple):
                    status, body = 400, (f"<R><subStatusCode>{body[1]}</subStatusCode></R>" if "CaptureFace" in self.path else dict(subStatusCode=body[1], statusString="x"))
                if body is None:
                    status, body = 400, json.dumps(dict(subStatusCode="faceQualityBad", statusString="x"))
                body = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body)).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def notify(self):
                fake.stream_logins += 1
                self.close_connection = True
                if not fake.auth or not fake.stream:
                    self.send_response(401 if not fake.auth else 404)
                    self.send_header("Content-Length", "0")
                    return self.end_headers()
                self.send_response(200)
                self.send_header("Content-Type", "multipart/mixed; boundary=MIME_boundary")
                self.end_headers()
                fake.streams += 1
                try:
                    self.part("<SubscribeEventResponse><id>1</id></SubscribeEventResponse>", "application/xml")
                    quiet = time.monotonic()
                    while fake.online and fake.stream:
                        if fake.pending:
                            self.part(json.dumps(fake.pending.pop(0), indent=1))
                            quiet = time.monotonic()
                        elif time.monotonic() - quiet > fake.heartbeat:
                            self.part(json.dumps(dict(eventType="heartBeat", dateTime=fake.now().isoformat(timespec="seconds"))))
                            quiet = time.monotonic()
                        else:
                            time.sleep(0.01)
                except OSError:
                    pass
                finally:
                    fake.streams -= 1

            def part(self, body, kind="application/json"):
                data = body.encode()
                self.wfile.write(f'--MIME_boundary\r\nContent-Type: {kind}; charset="UTF-8"\r\nContent-Length: {len(data)}\r\n\r\n'.encode() + data + b"\r\n")
                self.wfile.flush()

            do_GET = do_POST = do_PUT = handle_any

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def now(self):
        return (datetime.now(timezone.utc) + timedelta(seconds=self.clock_error)).astimezone(timezone(timedelta(hours=self.zone)))

    def mark(self, serial, when, code):
        self.events.append(dict(serialNo=serial, time=when.replace(tzinfo=TZ).isoformat(), employeeNoString=code, currentVerifyMode="face"))
        self.events.sort(key=lambda e: e["time"])

    def notice(self, when, code=""):
        """Aviso del canal. Sin persona es un aviso del equipo: puerta abierta, conexión…"""
        self.pending.append(dict(ipAddress="127.0.0.1", dateTime=when.replace(tzinfo=TZ).isoformat(), eventType="AccessControllerEvent",
                                 AccessControllerEvent=dict(majorEventType=5, subEventType=75 if code else 21, **(dict(employeeNoString=code) if code else {}))))

    def identify(self, serial, code):
        """Alguien se identifica ahora: queda guardado y el equipo avisa."""
        when = datetime.now(TZ).replace(tzinfo=None, microsecond=0)
        self.mark(serial, when, code)
        self.notice(when, code)

    def enters(self, code):
        """Si el equipo dejaría pasar a esa persona ahora mismo."""
        valid = self.users.get(str(code), dict(valid=dict(enable=True, endTime="0"))).get("valid") or dict(enable=False)
        return not valid["enable"] or valid["endTime"] > datetime.now().isoformat()

    def reply(self, method, path, raw):
        if "deviceInfo" in path:
            return "<DeviceInfo><model>DEMO</model><firmwareVersion>V1</firmwareVersion><serialNumber>S</serialNumber></DeviceInfo>"
        if "System/time" in path:
            if method == "PUT":
                if self.clock_locked:
                    return None
                assert b"<timeZone>CST+5:00:00</timeZone>" in raw, raw
                self.clock_error, self.zone = 0, -5
                return "<ok/>"
            return f"<Time><timeMode>NTP</timeMode><localTime>{self.now().isoformat(timespec='seconds')}</localTime></Time>"
        if "UserInfo/Count" in path:
            return dict(UserInfoCount=dict(userNumber=len(self.users), bindFaceUserNumber=len(self.faces), bindFingerprintUserNumber=sum(map(bool, self.fps.values())),
                                           bindCardUserNumber=sum(1 for u in self.users.values() if u.get("card"))))
        if "UserInfo/capabilities" in path:
            return dict(UserInfo=dict(maxRecordNum=1000))
        data = json.loads(raw) if raw[:1] == b"{" else {}
        if "UserInfo/Search" in path:
            start = data["UserInfoSearchCond"]["searchResultPosition"]
            wanted = [str(e["employeeNo"]) for e in data["UserInfoSearchCond"].get("EmployeeNoList", [])]
            rows = [dict(employeeNo=c, name=u["name"], userType="normal", Valid=u.get("valid") or dict(enable=False, endTime="2030-12-31T23:59:59"), numOfFace=int(c in self.faces), **(dict(faceURL=f"http://10.0.0.1/LOCALS/pic/{c}.jpg@WEB1") if c in self.pictures and not self.hides_faces else {}), numOfFP=len(self.fps.get(c, {})), numOfCard=int(bool(u.get("card"))),
                         **(dict(CardInfo=[dict(cardNo=u["card"])]) if u.get("card") else {}))
                    for c, u in self.users.items() if not wanted or c in wanted]
            if not rows:
                return dict(UserInfoSearch=dict(responseStatusStrg="NO MATCH", numOfMatches=0))
            return dict(UserInfoSearch=dict(UserInfo=rows[start:start + 30], responseStatusStrg="MORE" if start + 30 < len(rows) else "OK"))
        if "UserInfo/SetUp" in path:
            u = data["UserInfo"]
            user = self.users.setdefault(u["employeeNo"], {})
            user["name"] = u["name"]
            if not (self.ignore_block and u["Valid"]["enable"]):
                user["valid"] = u["Valid"]
        if "CardInfo/Delete" in path:
            for u in data["CardInfoDelCond"]["EmployeeNoList"]:
                self.users.get(u["employeeNo"], {}).pop("card", None)
        if "CardInfo/SetUp" in path:
            self.users[data["CardInfo"]["employeeNo"]]["card"] = data["CardInfo"]["cardNo"]
        if "UserInfo/Delete" in path:
            for u in data["UserInfoDelCond"]["EmployeeNoList"]:
                # El equipo real también borra su rostro y sus huellas
                self.users.pop(u["employeeNo"], None)
                self.fps.pop(u["employeeNo"], None)
                self.faces.discard(u["employeeNo"])
        if "FaceDataRecord" in path:
            code, picture = re.search(rb'"employeeNo": "([^"]+)"', raw).group(1).decode(), raw[raw.find(b"\xff\xd8"):raw.rfind(b"\xff\xd9") + 2]
            if code in self.faces and code in self.pictures:
                return None, "deviceUserAlreadyExistFace"
            if self.reject_photo and picture != getattr(self, "accepts", None):
                return None
            self.faces.add(code)
            self.pictures[code] = picture
        if "FDSearch/Delete" in path:
            self.faces.discard(data["FPID"][0]["value"])
            self.pictures.pop(data["FPID"][0]["value"], None)
        if "CaptureFaceData" in path:
            if not self.camera or self.late > 0:
                self.late -= 1
                return None, "captureTimeout"
            if b"<dataType>binary" in raw:
                return self.camera
            ready = self.progress <= 0
            self.progress -= 1
            return f"<CaptureFaceData><captureProgress>{100 if ready else 40}</captureProgress>{'<faceDataUrl>http://10.0.0.1/LOCALS/pic/captura.jpg@WEB1</faceDataUrl>' if ready else ''}</CaptureFaceData>"
        if "CaptureCardInfo" in path:
            return dict(CardInfo=dict(cardNo=self.card)) if self.card else (None, "notSupport")
        if "FingerPrintUpload" in path:
            found = self.fps.get(data["FingerPrintCond"]["employeeNo"], {})
            return dict(FingerPrintInfo=dict(FingerPrintList=[dict(fingerPrintID=i, fingerData=d) for i, d in found.items()]))
        if "FingerPrintDownload" in path:
            f = data["FingerPrintCfg"]
            self.fps.setdefault(f["employeeNo"], {})[f["fingerPrintID"]] = f["fingerData"]
        if "FingerPrint/Delete" in path:
            f = data["FingerPrintDelete"]["EmployeeNoDetail"]
            self.fps.get(f["employeeNo"], {}).pop(f["fingerPrintID"], None)
        if "CaptureFingerPrint" in path:
            return "<C><fingerData>NUEVA</fingerData><fingerPrintQuality>90</fingerPrintQuality></C>"
        if "AcsEvent" in path:
            c = data["AcsEventCond"]
            rows = [e for e in self.events if c["startTime"] <= e["time"] <= c["endTime"]]
            page = rows[c["searchResultPosition"]:][:c["maxResults"]]
            more = c["searchResultPosition"] + len(page) < len(rows)
            return dict(AcsEvent=dict(InfoList=page, responseStatusStrg="MORE" if more else "OK"))
        return dict(statusCode=1)


def settle(device_id):
    """Espera a que terminen los envíos en segundo plano."""
    for _ in range(200):
        if devices.job_status(device_id)["status"] != "running":
            time.sleep(0.05)
            if devices.job_status(device_id)["status"] != "running":
                return
        time.sleep(0.05)


def finish():
    print(f"FALLAS: {failures}")
    folder.cleanup()
    sys.exit(1 if failures else 0)
