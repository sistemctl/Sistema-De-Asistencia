"""Revisa un biométrico Hikvision sin cambiar nada en él.

Muestra modelo, hora, capacidad y usuarios ya registrados, y guarda el detalle en
backups/equipo_<ip>.json para compararlo con los empleados del sistema. La
contraseña se pide sin mostrarla y no se guarda.

Uso: venv/bin/python scripts/check_device.py
"""
import getpass
import json
import os
import sys
import time
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

import requests
from requests.auth import HTTPDigestAuth

TIMEOUT = 10


def tag(root, name):
    return next((e.text for e in root.iter() if e.tag.split("}")[-1] == name), None)


def main():
    ip = input("Dirección IP del equipo: ").strip()
    port = input("Puerto [80]: ").strip() or "80"
    user = input("Usuario [admin]: ").strip() or "admin"
    password = getpass.getpass("Contraseña (no se muestra): ")

    base = f"http://{ip}:{port}/ISAPI"
    session = requests.Session()
    session.auth = HTTPDigestAuth(user, password)

    # Un solo intento: insistir con una contraseña equivocada puede bloquear el equipo
    try:
        r = session.get(f"{base}/System/deviceInfo", timeout=TIMEOUT)
    except requests.RequestException:
        sys.exit("No hay respuesta. Revisa la dirección IP y que el equipo esté encendido y en la red.")
    if r.status_code in (401, 403):
        sys.exit("El equipo rechazó el usuario o la contraseña. Revísalos antes de repetir: varios fallos lo bloquean.")
    r.raise_for_status()
    info = ET.fromstring(r.content)
    report = {
        "revisado": datetime.now().isoformat(timespec="seconds"),
        "ip": ip,
        "modelo": tag(info, "model"),
        "version": tag(info, "firmwareVersion"),
        "serie": tag(info, "serialNumber"),
    }

    def call(method, path, **kwargs):
        # La contraseña ya se comprobó: un 401 aquí es la credencial temporal vencida
        for attempt in range(4):
            res = session.request(method, f"{base}{path}", timeout=TIMEOUT, **kwargs)
            if res.status_code != 401:
                break
            session.auth = HTTPDigestAuth(user, password)
            time.sleep(attempt + 1)
        return res

    def optional(path):
        try:
            res = call("GET", path)
            return res if res.ok else None
        except requests.RequestException:
            return None

    res = optional("/System/time")
    report["hora_equipo"] = tag(ET.fromstring(res.content), "localTime") if res else None
    res = optional("/AccessControl/UserInfo/capabilities?format=json")
    report["capacidad"] = res.json() if res else None
    res = optional("/AccessControl/capabilities")
    text = res.text if res else ""
    report["huella"] = {k: k in text for k in ("isSupportFingerPrintCfg", "isSupportCaptureFingerPrint", "isSupportFingerPrintUpload")}

    users, search_id = [], uuid.uuid4().hex
    while True:
        body = {"UserInfoSearchCond": {"searchID": search_id, "searchResultPosition": len(users), "maxResults": 30}}
        r = call("POST", "/AccessControl/UserInfo/Search?format=json", json=body)
        r.raise_for_status()
        data = r.json().get("UserInfoSearch", {})
        page = data.get("UserInfo", [])
        users += [{k: u.get(k) for k in ("employeeNo", "name", "numOfFace", "numOfFP", "numOfCard")} for u in page]
        if not page or data.get("responseStatusStrg") != "MORE":
            break
        time.sleep(0.2)
    report["usuarios"] = users
    session.close()

    folder = Path(__file__).resolve().parent.parent / "backups"
    folder.mkdir(exist_ok=True)
    path = folder / f"equipo_{ip}.json"
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

    print(f"\nModelo: {report['modelo']}   Versión: {report['version']}")
    print(f"Hora del equipo: {report['hora_equipo']}")
    print(f"Usuarios registrados: {len(users)}   Con huella: {sum(1 for u in users if u['numOfFP'])}")
    print(f"Revisión terminada, sin cambios en el equipo. Detalle: {path}")


if __name__ == "__main__":
    main()
