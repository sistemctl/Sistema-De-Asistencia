#!/usr/bin/env python
"""Conecta las copias de seguridad con Google Drive, cifradas. Pregunta lo necesario, sube la última copia y comprueba que se pueda volver a abrir.

    venv/bin/python scripts/setup_drive.py               conectar, o volver a autorizar la cuenta (conserva la clave que ya había)
    venv/bin/python scripts/setup_drive.py --recuperar   en un servidor nuevo: pide la clave de recuperación de las copias que ya están en Drive

El permiso es solo para los archivos que crea este programa: no puede ver el resto del Drive. Las copias se cifran antes de salir.
Si no se puede usar la misma conexión, las copias se descargan desde la web de Drive y se abren con rclone (tipo «crypt», sin cifrar nombres) y la clave.
"""
import base64
import configparser
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV, BACKUPS = ROOT / ".env", ROOT / "backups"
CONFIG = Path.home() / ".config" / "rclone" / "rclone.conf"
RCLONE = shutil.which("rclone") or str(Path.home() / ".local" / "bin" / "rclone")
LOGIN, TOKEN = "https://accounts.google.com/o/oauth2/v2/auth", "https://oauth2.googleapis.com/token"
SCOPE, BACK = "https://www.googleapis.com/auth/drive.file", "http://127.0.0.1:53682/"
DRIVE, LOCKED, FOLDER = "drive_asistencia", "copias_asistencia", "Copias de asistencia"
LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sin I, O, 0 ni 1, que se confunden


class Problem(Exception):
    pass


def rclone(*args, config=None, stdin=None) -> str:
    done = subprocess.run([RCLONE, *(["--config", str(config)] if config else []), *args], input=stdin, capture_output=True, text=True, timeout=1800)
    if done.returncode:
        raise Problem(done.stderr.strip()[-600:] or "rclone no respondió")
    return done.stdout.strip()


def login_link(client: str, state: str, proof: str) -> str:
    code = base64.urlsafe_b64encode(hashlib.sha256(proof.encode()).digest()).rstrip(b"=").decode()
    return f"{LOGIN}?" + urllib.parse.urlencode(dict(client_id=client, redirect_uri=BACK, response_type="code", scope=SCOPE, access_type="offline",
                                                     prompt="consent", state=state, code_challenge=code, code_challenge_method="S256"))


def read_answer(address: str, state: str) -> str:
    """El permiso de un solo uso que viene en la dirección a la que llega el navegador."""
    found = urllib.parse.parse_qs(urllib.parse.urlsplit(address.strip()).query)
    if "error" in found:
        raise Problem("No se dio el permiso en Google.")
    if "code" not in found:
        raise Problem("Esa no es la dirección esperada: empieza por http://127.0.0.1:53682/ y contiene «code=».")
    if found.get("state") != [state]:
        raise Problem("Esa dirección es de otro intento. Usa el enlace que acaba de salir.")
    return found["code"][0]


def get_token(client: str, secret: str, code: str, proof: str) -> dict:
    data = urllib.parse.urlencode(dict(client_id=client, client_secret=secret, code=code, code_verifier=proof, grant_type="authorization_code", redirect_uri=BACK)).encode()
    try:
        with urllib.request.urlopen(TOKEN, data, timeout=30) as answer:
            got = json.load(answer)
    except urllib.error.HTTPError as e:
        raise Problem(f"Google no aceptó los datos ({e.code}): {e.read().decode(errors='replace')[:300]}")
    except OSError as e:
        raise Problem(f"No se pudo hablar con Google: {e}")
    if not got.get("refresh_token"):
        raise Problem("Google no dio un permiso duradero. Vuelve a intentarlo.")
    if SCOPE not in got.get("scope", SCOPE).split():
        raise Problem("Faltó marcar la casilla que permite guardar archivos en Drive. Vuelve a intentarlo y márcala.")
    got["until"] = (datetime.now(timezone.utc) + timedelta(seconds=int(got.get("expires_in", 3600)))).strftime("%Y-%m-%dT%H:%M:%SZ")
    return got


def drive_settings(client: str, secret: str, token: dict) -> dict:
    return dict(type="drive", client_id=client, client_secret=secret, scope="drive.file",
                token=json.dumps(dict(access_token=token["access_token"], token_type="Bearer", refresh_token=token["refresh_token"], expiry=token["until"])))


def new_key() -> str:
    return "-".join("".join(secrets.choice(LETTERS) for _ in range(5)) for _ in range(6))


def read_config() -> configparser.ConfigParser:
    found = configparser.ConfigParser(interpolation=None)
    found.read(CONFIG, encoding="utf-8")
    return found


def write_private(path: Path, text: str):
    """Reemplaza el archivo de una vez, y solo su dueño lo puede leer."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle, temp = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(handle, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(temp, path)


def config_text(config: configparser.ConfigParser) -> str:
    return "\n".join(f"[{name}]\n" + "".join(f"{k} = {v}\n" for k, v in config[name].items()) for name in config.sections())


def check(config: Path) -> str:
    """Sube la última copia, la descarga y comprueba que sea igual. Devuelve su nombre."""
    copies = sorted(BACKUPS.glob("backup_full_*.zip"))
    if not copies:
        raise Problem(f"No hay ninguna copia en {BACKUPS}.")
    rclone("copy", str(copies[-1]), f"{LOCKED}:", "--retries", "3", config=config)
    with tempfile.TemporaryDirectory() as folder:
        rclone("copy", f"{LOCKED}:{copies[-1].name}", folder, config=config)
        same = [hashlib.sha256(p.read_bytes()).digest() for p in (copies[-1], Path(folder) / copies[-1].name)]
    if same[0] != same[1]:
        raise Problem("La copia descargada no es igual a la original.")
    return copies[-1].name


def use_in_system():
    text, line = ENV.read_text(encoding="utf-8"), f"BACKUP_REMOTE={LOCKED}:"
    text, count = re.subn(r"^\s*BACKUP_REMOTE\s*=.*$", line, text, flags=re.M)
    write_private(ENV, text if count else f"{text.rstrip()}\n{line}\n")


def connect(ask, recover: bool = False) -> str:
    """Todo el proceso. ask(texto) hace una pregunta. No cambia nada hasta que una copia haya ido y vuelto bien."""
    config = read_config()
    print("\n1. Datos del cliente que creaste en Google")
    client = ask("   ID de cliente: ").strip()
    if not client.endswith(".apps.googleusercontent.com"):
        raise Problem("El ID de cliente termina en «.apps.googleusercontent.com».")
    secret = ask("   Secreto del cliente: ").strip()
    state, proof = secrets.token_urlsafe(16), secrets.token_urlsafe(48)
    print(f"\n2. Abre este enlace en tu navegador, elige la cuenta donde irán las copias y acepta:\n\n{login_link(client, state, proof)}\n")
    print("   Al final saldrá una página que «no se puede abrir» o «rechazó la conexión». Es normal.\n   Copia la dirección completa de esa página (empieza por http://127.0.0.1:53682/).")
    token = get_token(client, secret, read_answer(ask("   Pégala aquí: "), state), proof)

    known, key = config.has_section(LOCKED), None
    if not known:
        if recover:
            key = ask("\n3. Clave de recuperación de las copias: ").strip().upper()
        else:
            key = new_key()
            print(f"\n3. Clave de recuperación:\n\n      {key}\n\n   Guárdala fuera de este servidor (en papel o en tu gestor de contraseñas).\n   Sin ella, si este servidor se daña, NADIE podrá abrir las copias.")
            while ask("   Cuando la hayas guardado, escribe sus últimos 5 caracteres: ").strip().upper() != key[-5:]:
                print("   No coinciden.")
        config[LOCKED] = dict(type="crypt", remote=f"{DRIVE}:{FOLDER}", filename_encryption="off", directory_name_encryption="false", password=rclone("obscure", "-", stdin=key))
    config[DRIVE] = drive_settings(client, secret, token)

    print("\n4. Subiendo la última copia y comprobándola. Puede tardar un par de minutos…")
    with tempfile.TemporaryDirectory() as folder:
        trial = Path(folder) / "rclone.conf"
        write_private(trial, config_text(config))
        if recover and not known:  # antes de subir nada: que la clave abra lo que ya está allí
            there = rclone("lsf", f"{LOCKED}:", "--include", "backup_full_*.zip", config=trial).split()
            if not there:
                raise Problem("Con esta conexión no se ve ninguna copia anterior. Usa el mismo ID de cliente y la misma cuenta.")
            rclone("copy", f"{LOCKED}:{max(there)}", folder, config=trial)
        name = check(trial)
        write_private(CONFIG, trial.read_text(encoding="utf-8"))  # rclone pudo renovar el permiso mientras tanto
    use_in_system()
    print(f"   Bien: {name} está en Drive, cifrada, y se pudo volver a abrir.")
    if token.get("refresh_token_expires_in"):
        print("\n   ATENCIÓN: la aplicación de Google sigue «En prueba» y el permiso vence en pocos días.\n   En Google, entra a «Público» → «Publicar aplicación» y vuelve a ejecutar este programa.")
    return name


def main():
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        sys.exit("Ejecútalo en tu propia terminal: muestra una clave que no debe quedar en ningún chat ni registro.")
    if not os.path.exists(RCLONE):
        sys.exit("Falta rclone.")
    try:
        connect(input, "--recuperar" in sys.argv)
    except (Problem, subprocess.TimeoutExpired) as e:
        sys.exit(f"\nNo se completó: {e}\nNo se cambió nada. Puedes volver a intentarlo.")
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nCancelado. No se cambió nada.")
    print("\n5. Falta reiniciar el sistema para que empiece a usarlo (se detiene unos segundos).")
    if input("   ¿Reiniciar ahora? [S/n]: ").strip().lower() in ("", "s", "si", "sí"):
        done = subprocess.run(["sudo", "systemctl", "restart", "asistencia"]).returncode
        print("\nListo. Cada día a las 4:00 la copia se guardará también en Drive." if not done else "\nNo se pudo reiniciar. Ejecuta: sudo systemctl restart asistencia")
    else:
        print("\nCuando puedas, ejecuta: sudo systemctl restart asistencia")


if __name__ == "__main__":
    main()
