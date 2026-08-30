from app.db.session import SessionLocal
from sqlalchemy import text

db = SessionLocal()
tables = ['services', 'deals', 'users', 'partner_profiles']

for table in tables:
    try:
        sql = f"""
        SELECT setval(
            pg_get_serial_sequence('{table}', 'id'),
            (SELECT COALESCE(MAX(id), 1) FROM {table})
        );
        """
        db.execute(text(sql))
        db.commit()
        print(f"Sequence for {table} reset successfully.")
    except Exception as e:
        print(f"Error resetting sequence for {table}: {e}")
        db.rollback()

db.close()
