import sys
import os
from sqlalchemy import text

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.db.session import engine

def create_indexes():
    print("Creating database indexes...")
    index_statements = [
        "CREATE INDEX IF NOT EXISTS idx_services_active_deleted_created ON services (is_active, is_deleted, created_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_services_city_id ON services (city_id);",
        "CREATE INDEX IF NOT EXISTS idx_services_category_id ON services (category_id);",
        "CREATE INDEX IF NOT EXISTS idx_services_partner_id ON services (partner_id);",
        "CREATE INDEX IF NOT EXISTS idx_partner_profiles_status ON partner_profiles (status);",
        "CREATE INDEX IF NOT EXISTS idx_partner_profiles_user_id ON partner_profiles (user_id);",
        "CREATE INDEX IF NOT EXISTS idx_deals_active_deleted_created ON deals (is_active, is_deleted, created_at DESC);",
        "CREATE INDEX IF NOT EXISTS idx_deals_city_id ON deals (city_id);",
        "CREATE INDEX IF NOT EXISTS idx_deals_category_id ON deals (category_id);",
        "CREATE INDEX IF NOT EXISTS idx_deals_partner_id ON deals (partner_id);"
    ]
    
    with engine.begin() as conn:
        for stmt in index_statements:
            print(f"Executing: {stmt}")
            try:
                conn.execute(text(stmt))
                print(" -> Success")
            except Exception as e:
                print(f" -> Failed: {e}")
                
    print("Database indexing complete.")

if __name__ == "__main__":
    create_indexes()
