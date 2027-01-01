#!/usr/bin/env python
"""Ensayo de recuperación: carga una copia en un PostgreSQL temporal y muestra lo que contiene, junto a los datos actuales.

Solo lee el sistema real. Uso:
    venv/bin/python scripts/check_backup.py                 la copia automática más reciente de este servidor
    venv/bin/python scripts/check_backup.py copia.zip       una copia concreta
    venv/bin/python scripts/check_backup.py --externa       descarga y comprueba la más reciente de BACKUP_REMOTE
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

import psycopg  # noqa: E402
from dotenv import dotenv_values  # noqa: E402
from psycopg import sql  # noqa: E402

import temp_postgres  # noqa: E402

TABLES = ("employees", "attendance_records", "schedules", "departments", "attendance_justifications", "employee_leaves", "users", "audit_logs")


def totals(**connection) -> dict:
    with psycopg.connect(**connection, connect_timeout=5, options="-c default_transaction_read_only=on") as c:
        found = {t: c.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(t))).fetchone()[0] for t in TABLES}
        found["última marcación"] = str(c.execute("SELECT max(event_time) FROM attendance_records").fetchone()[0])
    return found


def photos(folder) -> int:
    return sum(len(files) for path, _, files in os.walk(folder) if "thumbs" not in Path(path).parts) if folder else 0


def newest_external(env, folder) -> Path:
    remote = env.get("BACKUP_REMOTE")
    if not remote:
        raise SystemExit("BACKUP_REMOTE no está configurado en .env.")
    rclone = shutil.which("rclone") or os.path.expanduser("~/.local/bin/rclone")
    names = subprocess.run([rclone, "lsf", remote, "--include", "backup_full_*.zip"], check=True, capture_output=True, text=True).stdout.split()
    if not names:
        raise SystemExit(f"No hay copias en {remote}.")
    subprocess.run([rclone, "copy", f"{remote.rstrip('/')}/{max(names)}", folder], check=True)
    return Path(folder) / max(names)


def main():
    env = dotenv_values(ROOT / ".env")
    real = dict(host=env.get("DB_HOST", "localhost"), port=env.get("DB_PORT", "5432"), dbname=env.get("DB_NAME", "asistencia"), user=env.get("DB_USER"), password=env.get("DB_PASSWORD"))
    option = sys.argv[1] if len(sys.argv) > 1 else None
    with tempfile.TemporaryDirectory() as folder:
        if option == "--externa":
            copy = newest_external(env, folder)
        else:
            copy = Path(option) if option else max((ROOT / "backups").glob("backup_full_*.zip"))
        print(f"Copia: {copy.name} ({copy.stat().st_size / 1e6:.1f} MB)")
        temp = temp_postgres.start()
        from backend.database import engine, update_schema
        from backend.services import backup_service
        assert engine.url.port == int(temp["DB_PORT"]), "El ensayo no usa el servidor temporal"
        data, images = backup_service.unpack_backup(copy, folder)
        backup_service.load_backup(data)
        update_schema()
        engine.dispose()
        copied = totals(host=temp["DB_HOST"], port=temp["DB_PORT"], dbname=temp["DB_NAME"], user=temp["DB_USER"])
        now = totals(**real)
        copied["fotos y soportes"], now["fotos y soportes"] = photos(images), photos(ROOT / "uploads")
        print(f"\n{'':28}{'En la copia':>22}{'Ahora':>22}")
        for name in copied:
            print(f"{name:28}{copied[name]:>22}{now[name]:>22}{'' if copied[name] == now[name] else '   distinto'}")
        print("\nLa copia se puede restaurar. Es normal que lo registrado después de la copia aparezca como distinto.")


if __name__ == "__main__":
    main()
