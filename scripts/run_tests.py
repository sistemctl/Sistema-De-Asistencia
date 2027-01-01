#!/usr/bin/env python
"""Ejecuta todas las pruebas, varias a la vez y con prioridad baja. Ninguna puede usar la base, las terminales ni el correo reales.

Uso: venv/bin/python scripts/run_tests.py [nombre ...]     p. ej. lunch payroll
"""
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIMIT = 180  # segundos por prueba
TOGETHER = 6  # muchas pasan el tiempo esperando a las terminales simuladas
SLOW = ("terminals", "multi_device", "security", "biometricos", "desactivar", "enroll")  # primero, para no esperarlas al final
# Estas direcciones no existen: una prueba que intente usar las reales falla en vez de alterarlas
BLOCKED = dict(DB_HOST="127.0.0.1", DB_PORT="1", DB_NAME="prueba_sin_base_real", DB_USER="nadie", DB_PASSWORD="nada",
               DEVICE_IP="127.0.0.1", DEVICE_PORT="9", DEVICE_USERNAME="nadie", DEVICE_PASSWORD="nada",
               SECRET_KEY="solo-para-las-pruebas-solo-para-las-pruebas", BACKUP_REMOTE="", CORS_ORIGINS="", API_DOCS="", TIMEZONE="America/Bogota",
               TZ="America/Bogota")  # la hora de la clínica, aunque el computador use otra (GitHub usa la universal)


def jobs(names):
    found = []
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        if names and path.stem.removeprefix("test_") not in names:
            continue
        parts = re.search(r"^PARTS = \[(.+?)\]", path.read_text(encoding="utf-8"), re.M)
        found += [[path, part] for part in re.findall(r'"(\w+)"', parts[1])] if parts else [[path]]
    return sorted(found, key=lambda job: not any(str(x).endswith((name, f"test_{name}.py")) for x in job for name in SLOW))


def run(job):
    start = time.monotonic()
    try:
        done = subprocess.run([sys.executable, "-B", *map(str, job)], cwd=ROOT, env={**os.environ, **BLOCKED},
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=LIMIT)
        code, output = done.returncode, done.stdout
    except subprocess.TimeoutExpired as e:
        code, output = 1, f"{(e.stdout or b'').decode(errors='replace')}\nFALLA no terminó en {LIMIT} segundos"
    return job, code, output, time.monotonic() - start


def main():
    todo = jobs(sys.argv[1:])
    if not todo:
        sys.exit("No hay pruebas con ese nombre.")
    if hasattr(os, "nice"):
        os.nice(10)  # el sistema en uso va primero
    bad = checks = 0
    with ThreadPoolExecutor(TOGETHER) as pool:
        for done in as_completed([pool.submit(run, job) for job in todo]):
            job, code, output, seconds = done.result()
            lines = output.splitlines()
            good, failed = (sum(x.startswith(w) for x in lines) for w in ("ok ", "FALLA "))
            wrong = bool(code or failed or not good)  # una prueba que no comprueba nada también es un error
            bad, checks = bad + wrong, checks + good
            print(f"{'FALLA' if wrong else 'ok   '} {job[0].stem.removeprefix('test_')}{' · ' + job[1] if len(job) > 1 else ''} ({good} comprobaciones, {seconds:.0f} s)", flush=True)
            if wrong:
                why = [x for x in lines if x.startswith("FALLA ")] or lines[-15:]
                print("\n".join("      " + x for x in why), flush=True)
                if os.environ.get("GITHUB_ACTIONS"):  # así el motivo se ve en la página de GitHub sin abrir el registro
                    print(f"::error title={' '.join([job[0].stem, *job[1:]])}::" + "%0A".join(why).replace("\r", "")[:3000], flush=True)
    print(f"\n{'Todo bien' if not bad else f'Pruebas con fallas: {bad}'}. Comprobaciones correctas: {checks}.")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
