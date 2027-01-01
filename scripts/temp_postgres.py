"""PostgreSQL temporal para pruebas y ensayos: un servidor aparte, en una carpeta que se borra al terminar. No toca el real.

Hay que usarlo antes de importar el sistema: cambia las variables de conexión.
"""
import atexit
import os
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path


def _binary(name: str) -> str:
    found = sorted(Path("/usr/lib/postgresql").glob(f"*/bin/{name}"), key=lambda p: int(p.parts[-3]))
    path = str(found[-1]) if found else shutil.which(name)
    if not path:
        raise SystemExit(f"Falta {name}: instala el servidor de PostgreSQL.")
    return path


def start() -> dict:
    folder = Path(tempfile.mkdtemp(prefix="pg_"))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    run = lambda *args: subprocess.run(args, check=True, capture_output=True, text=True)  # noqa: E731
    run(_binary("initdb"), "-D", str(folder / "data"), "-U", "prueba", "-A", "trust", "-E", "UTF8", "--locale=C.UTF-8", "--no-sync")

    def stop():
        subprocess.run([_binary("pg_ctl"), "-D", str(folder / "data"), "-m", "immediate", "stop"], capture_output=True)
        shutil.rmtree(folder, ignore_errors=True)
    atexit.register(stop)
    run(_binary("pg_ctl"), "-D", str(folder / "data"), "-l", str(folder / "log"), "-w",
        "-o", f"-p {port} -c listen_addresses=127.0.0.1 -c unix_socket_directories={folder} -c fsync=off", "start")
    settings = dict(DB_HOST="127.0.0.1", DB_PORT=str(port), DB_NAME="postgres", DB_USER="prueba", DB_PASSWORD="prueba")
    os.environ.update(settings)
    return settings
