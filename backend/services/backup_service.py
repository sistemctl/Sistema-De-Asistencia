import os
import subprocess
import datetime
import zipfile
import shutil
import logging
import tempfile
from pathlib import Path

from backend.config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD

logger = logging.getLogger("backup_service")

def find_pg_binary(binary_name: str) -> str:
    path = shutil.which(binary_name)
    if path:
        return path
        
    common_dirs = [
        r"C:\Program Files\PostgreSQL\18\bin",
        r"C:\Program Files\PostgreSQL\17\bin",
        r"C:\Program Files\PostgreSQL\16\bin",
        r"C:\Program Files\PostgreSQL\15\bin",
        r"C:\Program Files\PostgreSQL\14\bin",
    ]
    for d in common_dirs:
        full_path = os.path.join(d, f"{binary_name}.exe")
        if os.path.exists(full_path):
            return full_path
            
    return binary_name

def create_backup_zip(destination_dir: str, name: str = "backup_full") -> str:
    """
    Genera un respaldo de la base de datos PostgreSQL y la carpeta uploads.
    Crea un archivo ZIP en destination_dir y retorna su ruta absoluta.
    Solo las que se llaman «backup_full» se borran con el tiempo.
    """
    os.makedirs(destination_dir, exist_ok=True)
    
    timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    backup_sql = os.path.join(destination_dir, f"database_{timestamp}.sql")
    backup_zip = os.path.join(destination_dir, f"{name}_{timestamp}.zip")
    
    env = os.environ.copy()
    env["PGPASSWORD"] = DB_PASSWORD
    
    # Intentar formato custom con pg_dump -F c
    cmd = [
        find_pg_binary("pg_dump"),
        "-h", DB_HOST,
        "-p", DB_PORT,
        "-U", DB_USER,
        "-d", DB_NAME,
        "-F", "c",
        "-b",
        "-v",
        "-f", backup_sql
    ]
    
    try:
        result = subprocess.run(cmd, env=env, capture_output=True, text=True)
        if result.returncode != 0:
            # Fallback a texto plano
            logger.warning("pg_dump -F c falló. Intentando fallback a texto plano...")
            cmd_plain = [
                find_pg_binary("pg_dump"),
                "-h", DB_HOST,
                "-p", DB_PORT,
                "-U", DB_USER,
                "-d", DB_NAME,
                "-f", backup_sql
            ]
            result_plain = subprocess.run(cmd_plain, env=env, capture_output=True, text=True)
            if result_plain.returncode != 0:
                raise Exception(result_plain.stderr or "Error al ejecutar pg_dump")
                
        # Empaquetar el SQL y la carpeta uploads en el archivo ZIP final
        with zipfile.ZipFile(backup_zip, 'w', zipfile.ZIP_DEFLATED) as zipf:
            zipf.write(backup_sql, arcname=os.path.basename(backup_sql))
            
            uploads_dir = os.path.abspath("uploads")
            if os.path.exists(uploads_dir):
                for root, _, files in os.walk(uploads_dir):
                    if "thumbs" in os.path.relpath(root, uploads_dir).split(os.sep):
                        continue  # las miniaturas se vuelven a crear solas
                    for file in files:
                        file_path = os.path.join(root, file)
                        arcname = os.path.join("uploads", os.path.relpath(file_path, uploads_dir))
                        zipf.write(file_path, arcname=arcname)
                        
        logger.info(f"Copia de seguridad creada con éxito: {backup_zip}")
        return os.path.abspath(backup_zip)
    except Exception as e:
        logger.error(f"Error generando copia de seguridad: {e}")
        if os.path.exists(backup_zip):
            try: os.remove(backup_zip)
            except Exception: pass
        raise e
    finally:
        if os.path.exists(backup_sql):
            try: os.remove(backup_sql)
            except Exception: pass

class BadBackup(Exception):
    """El archivo no es una copia de este sistema."""


# Vacía las tablas del sistema en la misma operación que carga la copia: si algo falla, no cambia nada
_EMPTY = """DO $$
DECLARE item record;
BEGIN
    FOR item IN SELECT c.relname, c.relkind FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p', 'v', 'm') LOOP
        EXECUTE format('DROP %s IF EXISTS public.%I CASCADE',
                       CASE item.relkind WHEN 'v' THEN 'VIEW' WHEN 'm' THEN 'MATERIALIZED VIEW' ELSE 'TABLE' END, item.relname);
    END LOOP;
    FOR item IN SELECT c.relname FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'S' LOOP
        EXECUTE format('DROP SEQUENCE IF EXISTS public.%I CASCADE', item.relname);
    END LOOP;
END $$;
"""


def unpack_backup(path, folder) -> tuple[str, str | None]:
    """Extrae la copia en folder y comprueba que sea de este sistema. Devuelve los datos como SQL y la carpeta de fotos."""
    folder, source, photos = Path(folder), Path(path), None
    if zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as pack:
            data = [n for n in pack.namelist() if "/" not in n and n.endswith((".sql", ".backup"))]
            if len(data) != 1:
                raise BadBackup("El archivo no es una copia de seguridad de este sistema.")
            if damaged := pack.testzip():
                raise BadBackup(f"La copia está dañada: no se pudo leer {damaged}.")
            pack.extractall(folder / "zip", [n for n in pack.namelist() if n == data[0] or n.startswith("uploads/")])
        source = folder / "zip" / data[0]
        photos = folder / "zip" / "uploads"
    with open(source, "rb") as file:
        start = file.read(4096)
    ready = folder / "datos.sql"
    if start.startswith(b"PGDMP"):
        result = subprocess.run([find_pg_binary("pg_restore"), "--no-owner", "--no-privileges", "-f", str(ready), str(source)], capture_output=True, text=True, timeout=900)
        if result.returncode != 0:
            raise BadBackup(f"La copia está dañada: {result.stderr.strip()[-300:]}")
    elif b"PostgreSQL database dump" in start:
        ready = source
    else:
        raise BadBackup("El archivo no es una copia de seguridad de este sistema.")
    with open(ready, encoding="utf-8", errors="replace") as file:
        if not any(line.startswith("CREATE TABLE public.attendance_records") for line in file):
            raise BadBackup("La copia no contiene las marcaciones de este sistema.")
    return str(ready), str(photos) if photos and photos.is_dir() else None


def load_backup(sql_file: str, database: str = DB_NAME, timeout: int = 900) -> None:
    """Reemplaza todas las tablas por las de la copia. Se hace todo o nada: ante el primer error la base queda como estaba."""
    with tempfile.NamedTemporaryFile("w", suffix=".sql", encoding="utf-8") as empty:
        empty.write(_EMPTY)
        empty.flush()
        result = subprocess.run(
            [find_pg_binary("psql"), "-X", "-q", "-h", DB_HOST, "-p", DB_PORT, "-U", DB_USER, "-d", database,
             "--single-transaction", "-v", "ON_ERROR_STOP=1", "-f", empty.name, "-f", sql_file],
            env={**os.environ, "PGPASSWORD": DB_PASSWORD}, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=timeout)
    if result.returncode != 0:
        errors = [line for line in result.stderr.splitlines() if "ERROR" in line or "FATAL" in line]
        raise Exception((errors or [result.stderr.strip() or "psql no pudo cargar la copia"])[0][-300:])


def notify_backup_problem(problem: str) -> None:
    """Avisa por correo que una copia falló. Usa los destinatarios de Configuración aunque los avisos de asistencia estén apagados."""
    from html import escape

    from backend.database import SessionLocal
    from backend.models import SystemConfig
    from backend.services.email import send_smtp_email
    db = SessionLocal()
    try:
        config = db.query(SystemConfig).first()
        recipients = [r.strip() for r in (config and config.email_alerts_recipients or "").split(",") if r.strip()]
        if not recipients:
            logger.warning("Nadie recibe el aviso de la copia fallida: no hay destinatarios de correo en Configuración.")
            return
        send_smtp_email(config, f"La copia de seguridad falló - {config.system_name}",
                        f"<html><body style=\"font-family: Arial, sans-serif; color: #1e293b;\"><h2>La copia de seguridad falló</h2>"
                        f"<p>{escape(problem)}</p><p>Informa al administrador del sistema. Las copias anteriores no se modificaron.</p></body></html>", recipients)
    except Exception as e:
        logger.error(f"No se pudo avisar de la copia fallida: {e}")
    finally:
        db.close()


def cleanup_old_backups(backup_dir: str, keep_count: int):
    """
    Lista todos los respaldos en backup_dir y conserva únicamente los keep_count más recientes.
    Elimina los respaldos más antiguos.
    """
    if not os.path.exists(backup_dir):
        return
        
    # Obtener todos los archivos que coinciden con el patrón backup_full_*.zip
    files = [
        os.path.join(backup_dir, f) 
        for f in os.listdir(backup_dir) 
        if f.startswith("backup_full_") and f.endswith(".zip")
    ]
    
    # Si tenemos más archivos que el límite de retención, eliminamos los más antiguos
    if len(files) > keep_count:
        # Ordenar por fecha de modificación (los más viejos primero)
        files.sort(key=os.path.getmtime)
        to_delete = files[:len(files) - keep_count]
        
        for f in to_delete:
            try:
                os.remove(f)
                logger.info(f"Respaldo antiguo eliminado por retención rodante: {f}")
            except Exception as e:
                logger.error(f"No se pudo eliminar el respaldo antiguo {f}: {e}")

def upload_backup_to_remote(backup_zip: str, remote: str, retention_days: int) -> None:
    """
    Sube backup_zip a un remoto de rclone (p. ej. "gdrive:respaldos-asistencia")
    y elimina allí los respaldos más antiguos que retention_days.
    Lanza excepción si la subida falla; la limpieza remota solo se registra si falla.
    """
    rclone = shutil.which("rclone") or os.path.expanduser("~/.local/bin/rclone")
    if not os.path.exists(rclone):
        raise Exception("rclone no está instalado")

    result = subprocess.run(
        [rclone, "copy", backup_zip, remote, "--retries", "3"],
        capture_output=True, text=True, timeout=1800,
    )
    if result.returncode != 0:
        raise Exception(result.stderr.strip() or "Error al ejecutar rclone copy")
    logger.info(f"Respaldo subido a {remote}: {os.path.basename(backup_zip)}")

    if retention_days and retention_days > 0:
        result = subprocess.run(
            [rclone, "delete", remote, "--min-age", f"{retention_days}d",
             "--include", "backup_full_*.zip"],
            capture_output=True, text=True, timeout=600,
        )
        if result.returncode != 0:
            logger.error(f"No se pudieron limpiar respaldos antiguos en {remote}: {result.stderr.strip()}")
