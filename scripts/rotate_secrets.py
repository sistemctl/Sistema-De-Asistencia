#!/usr/bin/env python3
"""
Cambia la clave de sesiones (SECRET_KEY) y la contraseña de PostgreSQL (DB_PASSWORD).

Genera valores nuevos sin mostrarlos, los guarda en .env, reinicia el servicio y comprueba
que funciona. Si algo falla, deja todo como estaba. Al terminar, todos vuelven a iniciar sesión.

Uso (como el usuario dueño de .env, sin sudo; pide la contraseña de sudo para reiniciar):
    venv/bin/python scripts/rotate_secrets.py
"""
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import psycopg
from dotenv import dotenv_values
from psycopg import sql

ENV = Path("/opt/sistema-de-asistencias/.env")
SERVICE = "asistencia"
HEALTH = "http://127.0.0.1:8000/api/health"


def connect(env, password):
    return psycopg.connect(host=env.get("DB_HOST", "localhost"), port=env.get("DB_PORT", "5432"), dbname=env.get("DB_NAME", "asistencia"),
                           user=env.get("DB_USER", "postgres"), password=password, connect_timeout=5, autocommit=True)


def set_password(conn, password):
    """Envía la contraseña ya cifrada, para que no quede escrita en los registros de PostgreSQL."""
    user = conn.info.user
    hashed = conn.pgconn.encrypt_password(password.encode(), user.encode(), b"scram-sha-256").decode()
    conn.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(user), sql.Literal(hashed)))


def write_env(path, content):
    """Reemplaza el archivo de una sola vez y lo deja legible solo para su dueño."""
    temp = path.with_name(path.name + ".nuevo")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(content)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(temp, 0o600)
    os.replace(temp, path)


def replace_value(content, key, value):
    content, count = re.subn(rf"(?m)^{key}=.*$", f"{key}={value}", content)
    if count != 1:
        raise RuntimeError(f"{key} debe aparecer una sola vez en .env (aparece {count})")
    return content


def rotate(path, restart, healthy):
    """Devuelve True si quedó cambiado; si algo falla, restaura los valores anteriores."""
    old_content = path.read_text()
    old = dotenv_values(path, interpolate=False)
    new_password, new_key = secrets.token_hex(24), secrets.token_hex(48)
    new_content = replace_value(replace_value(old_content, "DB_PASSWORD", new_password), "SECRET_KEY", new_key)

    # Esta conexión sigue abierta hasta el final: permite volver atrás aunque la contraseña nueva falle
    with connect(old, old["DB_PASSWORD"]) as conn:
        try:
            set_password(conn, new_password)
            connect(old, new_password).close()
            write_env(path, new_content)
            print("Claves nuevas guardadas. Reiniciando el servicio…")
            restart()
            if not healthy(new_key):
                raise RuntimeError("el servicio no respondió bien con las claves nuevas")
            return True
        except BaseException as e:
            print(f"Falló: {e}\nVolviendo a los valores anteriores…")
            set_password(conn, old["DB_PASSWORD"])
            write_env(path, old_content)
            restart()
            print("Restaurado." if healthy(old["SECRET_KEY"]) else "ATENCIÓN: valores restaurados, pero el servicio no responde.")
            return False


def restart_service():
    subprocess.run(["sudo", "systemctl", "restart", SERVICE], check=True)


def service_healthy(key):
    """El servicio responde y está usando la clave indicada."""
    for _ in range(30):
        time.sleep(1)
        try:
            with urllib.request.urlopen(HEALTH, timeout=3) as r:
                if r.status != 200:
                    continue
            pid = subprocess.run(["systemctl", "show", "-p", "MainPID", "--value", SERVICE], capture_output=True, text=True).stdout.strip()
            return f"SECRET_KEY={key}".encode() in Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
        except OSError:
            continue
    return False


if __name__ == "__main__":
    if os.geteuid() == 0:
        sys.exit("Ejecútalo sin sudo: la contraseña se pide sola cuando haga falta.")
    if subprocess.run(["sudo", "-v"]).returncode:
        sys.exit("Sin permiso para reiniciar el servicio. No se cambió nada.")
    if not rotate(ENV, restart_service, service_healthy):
        sys.exit(1)
    print("Listo: las dos claves cambiaron y el servicio funciona. Todos deben volver a iniciar sesión.")
