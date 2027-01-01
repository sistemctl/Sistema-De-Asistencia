"""Lo que el sistema dice de sí mismo: derechos de autor, responsable de los datos personales, soporte y componentes de otros autores.

El aviso de privacidad sigue el artículo 15 del Decreto 1377 de 2013; su texto está en frontend/js/legal.js. No se muestra hasta que un administrador
complete los datos obligatorios y marque que se revisó."""
from datetime import date
from importlib import metadata

from fastapi import HTTPException

from backend.config import APP_DATE, APP_NAME, APP_SINCE, APP_VERSION

FIELDS = ("rights_holder", "legal_name", "tax_id", "privacy_contact", "privacy_policy_url", "support_contact", "privacy_published")
NOTICE = ("legal_name", "tax_id", "privacy_contact", "privacy_policy_url")  # lo que aparece en el aviso

COMPONENTS = (("FastAPI", "fastapi", "MIT"), ("Uvicorn", "uvicorn", "BSD-3-Clause"), ("SQLAlchemy", "sqlalchemy", "MIT"), ("Psycopg", "psycopg", "LGPL-3.0"), ("PyJWT", "pyjwt", "MIT"),
              ("bcrypt", "bcrypt", "Apache-2.0"), ("Requests", "requests", "Apache-2.0"), ("APScheduler", "apscheduler", "MIT"), ("openpyxl", "openpyxl", "MIT"), ("ReportLab", "reportlab", "BSD"),
              ("Pillow", "pillow", "MIT-CMU"), ("holidays", "holidays", "MIT"), ("python-multipart", "python-multipart", "Apache-2.0"), ("email-validator", "email-validator", "Unlicense"),
              ("python-dotenv", "python-dotenv", "BSD-3-Clause"), ("Chart.js", "4.4.0", "MIT"), ("flatpickr", "4.6.13", "MIT"), ("html2canvas", "1.4.1", "MIT"), ("jsPDF", "2.5.1", "MIT"),
              ("QRCode.js", "1.0.0", "MIT"), ("IBM Plex", "", "OFL-1.1"))


def values(config) -> dict:
    return {name: getattr(config, name, None) for name in FIELDS}


def copyright_line(config) -> str:
    year = date.today().year
    return f"© {APP_SINCE if year <= APP_SINCE else f'{APP_SINCE}–{year}'} {(getattr(config, 'rights_holder', None) or APP_NAME).rstrip('.')}. Todos los derechos reservados."


def public(config) -> dict:
    """Para el pie del inicio de sesión, que ve cualquiera: sin la versión."""
    return {"copyright": copyright_line(config), "support_contact": getattr(config, "support_contact", None), "has_privacy": bool(getattr(config, "privacy_published", False))}


def notice(config) -> dict:
    if not getattr(config, "privacy_published", False):
        raise HTTPException(status_code=404, detail="El aviso de privacidad todavía no está publicado.")
    return {**{name: getattr(config, name) for name in NOTICE}, "system_name": config.system_name, "since": config.privacy_since and config.privacy_since.isoformat()}


def _version(source: str) -> str:
    if not source or source[0].isdigit():
        return source
    try:
        return metadata.version(source)
    except metadata.PackageNotFoundError:
        return ""


def about(config) -> dict:
    return {"name": APP_NAME, "version": APP_VERSION, "date": APP_DATE, "company_name": getattr(config, "company_name", None), **public(config),
            "components": [dict(name=name, version=_version(source), license=license) for name, source, license in COMPONENTS]}


def apply(config, changes: dict) -> str | None:
    """Revisa y guarda los campos legales que vengan en los cambios. Devuelve el texto para la auditoría."""
    found = {name: changes.pop(name) for name in FIELDS if name in changes}
    if not found:
        return None
    before = values(config)
    for name, value in found.items():
        setattr(config, name, bool(value) if name == "privacy_published" else (" ".join(value.split()) or None) if value else None)
    after = values(config)
    if after["privacy_policy_url"] and not after["privacy_policy_url"].lower().startswith(("https://", "http://")):
        raise HTTPException(status_code=400, detail="El enlace de la política debe empezar por https://")
    if after["privacy_published"] and not (after["legal_name"] and after["privacy_contact"]):
        raise HTTPException(status_code=400, detail="Para publicar el aviso de privacidad faltan la razón social o el contacto para datos personales")
    if after == before:
        return None
    if after["privacy_published"] and (not before["privacy_published"] or any(after[n] != before[n] for n in NOTICE)):
        config.privacy_since = date.today()
    state = "publicado" if after["privacy_published"] else "sin publicar"
    return f"Información legal. Titular: {after['rights_holder'] or 'sin definir'}. Responsable de los datos: {after['legal_name'] or 'sin definir'}, NIT {after['tax_id'] or 'sin definir'}, contacto {after['privacy_contact'] or 'sin definir'}. Aviso de privacidad {state}"
