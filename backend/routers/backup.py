import logging
import os
import shutil
import tempfile
import threading
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from backend.auth import check_permission
from backend.config import BACKUP_DIR
from backend.database import SessionLocal, engine, get_db, update_schema
from backend.models import SystemConfig, User
from backend.services import backup_service, report_cache
from backend.services.audit import log_action
from backend.services.scheduler import start_scheduler, stop_scheduler

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/backup", tags=["backup"])

@router.get("/export")
def export_backup(
    db: Session = Depends(get_db),
    current_user: User = Depends(check_permission("perm_manage_settings"))
):
    try:
        temp_dir = "temp_export_dir"
        os.makedirs(temp_dir, exist_ok=True)
        backup_zip_path = backup_service.create_backup_zip(temp_dir)
        filename = os.path.basename(backup_zip_path)
        
        def iterfile():
            with open(backup_zip_path, mode="rb") as f:
                yield from f
            try:
                os.remove(backup_zip_path)
                os.rmdir(temp_dir)
            except Exception:
                pass
                
        log_action(db, current_user.id, "EXPORT", "Database", "0", "Copia de seguridad completa descargada")

        return StreamingResponse(
            iterfile(), 
            media_type="application/zip", 
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"No se pudo generar la copia de seguridad: {str(e)}")

_restoring = threading.Lock()


@router.post("/restore")
def restore_backup(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(check_permission("perm_manage_settings"))
):
    """Reemplaza los datos por los de una copia. Antes guarda una copia de lo actual, y si algo falla no cambia nada."""
    if not _restoring.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Ya se está restaurando una copia. Espera a que termine.")
    user_id, config = current_user.id, db.query(SystemConfig).first()
    backup_dir = os.path.abspath(config and config.backup_dir or BACKUP_DIR)
    stopped = False
    try:
        os.makedirs(backup_dir, exist_ok=True)
        # Dentro de la carpeta de copias: es privada y tiene espacio
        with tempfile.TemporaryDirectory(dir=backup_dir, prefix="restaurar_") as folder:
            uploaded = os.path.join(folder, "recibido")
            with open(uploaded, "wb") as f:
                shutil.copyfileobj(file.file, f)
            sql_file, photos = backup_service.unpack_backup(uploaded, folder)
            previous = backup_service.create_backup_zip(backup_dir, "antes_restaurar")

            # Sin tareas ni conexiones abiertas: la restauración necesita las tablas libres
            stop_scheduler()
            stopped = True
            db.close()
            engine.dispose()
            backup_service.load_backup(sql_file)
            logger.info(f"Datos restaurados. Los anteriores quedaron en {previous}")
            update_schema()
            report_cache.clear()
            if photos:
                shutil.copytree(photos, os.path.abspath("uploads"), dirs_exist_ok=True)
        _log_restore(user_id, previous)
        return {"status": "success", "message": "Datos e imágenes restaurados."}
    except backup_service.BadBackup as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("No se pudo restaurar la copia de seguridad")
        raise HTTPException(status_code=500, detail=f"No se pudo restaurar la copia de seguridad: {e}")
    finally:
        if stopped:
            try:
                start_scheduler()
            except Exception:
                logger.exception("No se pudieron reanudar las tareas automáticas: hay que reiniciar el servicio")
        _restoring.release()


def _log_restore(user_id: int, previous: str):
    """Quien restauró puede no existir en la copia; eso no debe mostrarse como un error de la restauración."""
    with SessionLocal() as db:
        known = db.get(User, user_id)
        log_action(db, known and user_id, "RESTORE", "Database", "0",
                   f"Base de datos e imágenes restauradas desde una copia de seguridad. Datos anteriores: {os.path.basename(previous)}")


@router.get("/browse-directories")
def browse_directories(
    path: Optional[str] = None,
    current_user: User = Depends(check_permission("perm_manage_settings"))
):
    import string
    
    # 1. Obtener unidades en Windows si no hay ruta o es '/'
    drives = []
    if os.name == 'nt':
        for letter in string.ascii_uppercase:
            drive = f"{letter}:\\"
            if os.path.exists(drive):
                drives.append(drive)
                
    # Determinar la ruta actual a listar
    current_path = ""
    if not path or path.strip() == "" or path.strip() == "/":
        # Por defecto, listar las unidades en Windows o directorio de trabajo
        if os.name == 'nt' and drives:
            # Mandar información de las unidades
            return {
                "current_path": "/",
                "parent_path": "",
                "subdirectories": [{"name": drive, "path": drive} for drive in drives],
                "is_root": True
            }
        else:
            # En Linux o si no hay unidades, listar el CWD
            current_path = os.path.abspath(os.getcwd())
    else:
        current_path = os.path.abspath(path)
        
    if not os.path.exists(current_path):
        raise HTTPException(status_code=404, detail="La ruta especificada no existe.")
        
    if not os.path.isdir(current_path):
        raise HTTPException(status_code=400, detail="La ruta especificada no es una carpeta.")
        
    # Obtener subcarpetas
    subdirs = []
    try:
        for item in os.listdir(current_path):
            item_path = os.path.join(current_path, item)
            # Omitir archivos, carpetas ocultas/sistema que empiezan con '.' o '$'
            if os.path.isdir(item_path) and not item.startswith('.') and not item.startswith('$'):
                subdirs.append({
                    "name": item,
                    "path": item_path.replace("\\", "/") # Normalizar a forward slashes para evitar problemas de escape en JS
                })
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"No se pudo acceder a la carpeta: {str(e)}")
        
    # Determinar el padre
    parent_path = os.path.dirname(current_path)
    if parent_path == current_path: # Llegamos a la raíz
        parent_path = ""
        
    return {
        "current_path": current_path.replace("\\", "/"),
        "parent_path": parent_path.replace("\\", "/") if parent_path else ("/" if os.name == 'nt' else ""),
        "subdirectories": sorted(subdirs, key=lambda x: x["name"].lower()),
        "is_root": False
    }

