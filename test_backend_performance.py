import time
import sys
import os
from sqlalchemy import text, sql
from sqlalchemy.orm import joinedload

# Ensure backend path is in sys.path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.db.session import SessionLocal, engine
from app.models.business import Service
from app.models.partner import PartnerProfile, PartnerStatus
from app.schemas.business import Service as ServiceSchema

def test_performance():
    print("==================================================")
    print("BACKEND PERFORMANCE DIAGNOSTIC PROFILE")
    print("==================================================")
    
    # 1. Test DB Connection Ping (SELECT 1)
    start_time = time.perf_counter()
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    ping_time_ms = (time.perf_counter() - start_time) * 1000
    print(f"[1] Neon DB Connection Latency (SELECT 1): {ping_time_ms:.2f} ms")
    
    db = SessionLocal()
    try:
        # 2. Test Unoptimized Search Query (Without nested user joinedload)
        start_time = time.perf_counter()
        query_unopt = db.query(Service).options(
            joinedload(Service.city),
            joinedload(Service.category),
            joinedload(Service.partner)
        ).join(PartnerProfile).filter(
            Service.is_active == True,
            Service.is_deleted == False,
            PartnerProfile.status == PartnerStatus.VERIFIED
        ).order_by(Service.created_at.desc())
        
        services_unopt = query_unopt.limit(10).all()
        query_time_unopt_ms = (time.perf_counter() - start_time) * 1000
        
        # Test Serialization Time for unoptimized (triggers N+1 user queries)
        start_ser_unopt = time.perf_counter()
        results_unopt = [ServiceSchema.model_validate(s) for s in services_unopt]
        for s in results_unopt:
            if s.partner:
                _ = s.partner.email
        ser_time_unopt_ms = (time.perf_counter() - start_ser_unopt) * 1000
        print(f"[2] UNOPTIMIZED Search (Query: {query_time_unopt_ms:.2f} ms | Serialization+N+1: {ser_time_unopt_ms:.2f} ms | Total: {query_time_unopt_ms + ser_time_unopt_ms:.2f} ms)")

        # 3. Test Optimized Search Query (With nested partner.user joinedload)
        start_time = time.perf_counter()
        query_opt = db.query(Service).options(
            joinedload(Service.city),
            joinedload(Service.category),
            joinedload(Service.partner).joinedload(PartnerProfile.user)
        ).join(PartnerProfile).filter(
            Service.is_active == True,
            Service.is_deleted == False,
            PartnerProfile.status == PartnerStatus.VERIFIED
        ).order_by(Service.created_at.desc())
        
        services_opt = query_opt.limit(10).all()
        query_time_opt_ms = (time.perf_counter() - start_time) * 1000
        
        # Test Serialization Time for optimized (0 additional SQL queries)
        start_ser_opt = time.perf_counter()
        results_opt = [ServiceSchema.model_validate(s) for s in services_opt]
        for s in results_opt:
            if s.partner:
                _ = s.partner.email
        ser_time_opt_ms = (time.perf_counter() - start_ser_opt) * 1000
        print(f"[3] OPTIMIZED Search (Query: {query_time_opt_ms:.2f} ms | Serialization: {ser_time_opt_ms:.2f} ms | Total: {query_time_opt_ms + ser_time_opt_ms:.2f} ms)")

        # 4. Count Query Timing
        start_count = time.perf_counter()
        count_val = query_opt.count()
        count_time_ms = (time.perf_counter() - start_count) * 1000
        print(f"[4] COUNT(*) Query Time: {count_time_ms:.2f} ms (Total Records: {count_val})")

        # 5. EXPLAIN ANALYZE on SQL Query
        raw_sql = str(query_opt.statement.compile(bind=engine, compile_kwargs={"literal_binds": True}))
        print("\n[5] SQL Statement:")
        print(raw_sql[:200] + "...")
        try:
            with engine.connect() as conn:
                explain_res = conn.execute(text(f"EXPLAIN {raw_sql}"))
                print("\n[EXPLAIN Plan]:")
                for row in explain_res:
                    print("  ", row[0])
        except Exception as e:
            print(f"Could not run EXPLAIN: {e}")

    finally:
        db.close()
        print("==================================================")

if __name__ == "__main__":
    test_performance()
