"""Genera los PDF grandes en un proceso aparte, para que el resto del sistema siga respondiendo mientras tanto.

Dibujar cientos de hojas ocupa a Python por completo durante varios segundos: dentro del servidor, todas las pantallas
esperaban. Los datos van y vuelven por la entrada y la salida del proceso; no abre la base ni deja archivos.
"""
import pickle
import subprocess
import sys
import threading
from pathlib import Path

from backend.services.report_generator.pdf_generator import build_attendance_pdf, generate_attendance_pdf, pdf_details

ROOT = Path(__file__).resolve().parents[3]
SMALL = 400     # días: por debajo tarda menos que abrir el proceso
SECONDS = 300   # un proceso que no termina se cierra
_turns = threading.BoundedSemaphore(2)  # los demás esperan: así nunca ocupan todo el servidor


def attendance_pdf(summaries: list, granularity: str, progress_callback=None, columns=None, period=None) -> bytes:
    """Igual que generate_attendance_pdf. Los pequeños se hacen aquí mismo."""
    if len(summaries) <= SMALL:
        return generate_attendance_pdf(summaries, granularity, progress_callback, columns, period)
    from backend import config
    job = dict(uploads=config.UPLOADS_DIR, args=(summaries, granularity, columns, period, *pdf_details(summaries)))
    command = [sys.executable, *(["-B"] if sys.dont_write_bytecode else []), "-m", __name__]
    with _turns, subprocess.Popen(command, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        limit = threading.Timer(SECONDS, process.kill)
        limit.start()
        try:
            with process.stdin:
                pickle.dump(job, process.stdin, pickle.HIGHEST_PROTOCOL)
            while True:
                kind, value = pickle.load(process.stdout)
                if kind == "done":
                    return value
                if progress_callback:
                    progress_callback(value)
        except (EOFError, BrokenPipeError, pickle.UnpicklingError) as e:
            raise RuntimeError("No se pudo generar el PDF. Inténtalo de nuevo.") from e  # el motivo queda en el registro del servicio
        finally:
            limit.cancel()
            process.kill()


def _main():
    import os
    from backend import config
    os.nice(10)  # primero, quien usa las pantallas
    answer, sys.stdout = sys.stdout.buffer, sys.stderr  # nada más escribe en la respuesta
    job = pickle.load(sys.stdin.buffer)
    config.UPLOADS_DIR = job["uploads"]
    last = -1

    def send(kind, value):
        pickle.dump((kind, value), answer, pickle.HIGHEST_PROTOCOL)
        answer.flush()

    def progress(value):
        nonlocal last
        if value != last:
            last = value
            send("progress", value)

    send("done", build_attendance_pdf(*job["args"], progress_callback=progress))


if __name__ == "__main__":
    _main()
