from backend.database import SessionLocal
from sqlalchemy import text

def run_migration():
    print("Iniciando migracion: tardanza en entrada/regreso de almuerzo por horario...")
    db = SessionLocal()
    try:
        db.execute(text("ALTER TABLE schedules ADD COLUMN IF NOT EXISTS mark_late_entries BOOLEAN DEFAULT false NOT NULL;"))
        db.execute(text("ALTER TABLE schedules ADD COLUMN IF NOT EXISTS late_tolerance_minutes INTEGER DEFAULT 0 NOT NULL;"))
        db.execute(text("ALTER TABLE schedules ADD COLUMN IF NOT EXISTS entry_cutoff_time VARCHAR(5);"))
        # Conservar el comportamiento actual: el horario administrativo ya marcaba tardanza sin tolerancia
        db.execute(text("UPDATE schedules SET mark_late_entries = true WHERE LOWER(name) LIKE '%administrativ%' AND shift_type = 'split';"))
        db.execute(text("UPDATE schedules SET entry_cutoff_time = '10:00' WHERE mark_late_entries = true AND entry_cutoff_time IS NULL;"))
        db.commit()
        print("Columnas mark_late_entries y late_tolerance_minutes agregadas/verificadas en 'schedules'.")
        print("Migracion completada con exito.")
    except Exception as e:
        db.rollback()
        print(f"Error durante la migracion: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    run_migration()
