"""Crea la base de datos si no existe, con los datos de conexión del archivo .env. No cambia una base que ya está."""
import sys
from pathlib import Path

import psycopg
from psycopg import sql

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.config import DB_HOST, DB_NAME, DB_PASSWORD, DB_PORT, DB_USER  # noqa: E402

try:
    with psycopg.connect(host=DB_HOST, port=DB_PORT, user=DB_USER, password=DB_PASSWORD, dbname="postgres", autocommit=True) as conn:
        if conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DB_NAME,)).fetchone():
            print(f"✅ La base de datos «{DB_NAME}» ya existe")
        else:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(DB_NAME)))
            print(f"✅ Base de datos «{DB_NAME}» creada")
except psycopg.Error as e:
    sys.exit(f"❌ Error: {e}")
