import time
import urllib.request
import urllib.parse
import json
import ssl

BACKEND_URL = "https://backend.servizuae.com/api/v1"

def test_http_endpoint(name, url, method="GET", headers=None):
    if headers is None:
        headers = {}
    
    start = time.perf_counter()
    req = urllib.request.Request(url, method=method, headers=headers)
    
    ctx = ssl.create_default_context()
    
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=10) as resp:
            body = resp.read()
            status = resp.status
            resp_headers = dict(resp.headers)
            total_time = (time.perf_counter() - start) * 1000
            
            server_timing = resp_headers.get("server-timing", "NONE")
            cache_control = resp_headers.get("cache-control", "NONE")
            access_control_max_age = resp_headers.get("access-control-max-age", "NONE")
            
            print(f"[{name}]")
            print(f"  Method: {method}")
            print(f"  Status: {status}")
            print(f"  Total Network Time: {total_time:.2f} ms")
            print(f"  Server-Timing Header: {server_timing}")
            print(f"  Cache-Control Header: {cache_control}")
            print(f"  Access-Control-Max-Age: {access_control_max_age}")
            print("-" * 50)
            return total_time, resp_headers
    except Exception as e:
        total_time = (time.perf_counter() - start) * 1000
        print(f"[{name}] FAILED: {e} (Time: {total_time:.2f} ms)")
        print("-" * 50)
        return total_time, {}

def main():
    print("==================================================")
    print("LIVE PRODUCTION BACKEND DISCREPANCY DIAGNOSTICS")
    print("==================================================")
    
    # 1. Test CORS OPTIONS Preflight on /search
    test_http_endpoint(
        "1. OPTIONS Preflight /search",
        f"{BACKEND_URL}/search?page=1&limit=10",
        method="OPTIONS",
        headers={
            "Origin": "https://www.servizuae.com",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization,content-type"
        }
    )

    # 2. Test GET /search (Fresh Unauthenticated Connection)
    test_http_endpoint(
        "2. GET /search (Unauthenticated)",
        f"{BACKEND_URL}/search?page=1&limit=10",
        method="GET",
        headers={"Origin": "https://www.servizuae.com"}
    )

    # 3. Test GET /search (Warm Connection)
    test_http_endpoint(
        "3. GET /search (Warm Connection)",
        f"{BACKEND_URL}/search?page=1&limit=10",
        method="GET",
        headers={"Origin": "https://www.servizuae.com"}
    )

    # 4. Test Catalog Endpoints
    test_http_endpoint("4. GET /catalog/cities", f"{BACKEND_URL}/catalog/cities")
    test_http_endpoint("5. GET /catalog/emirates", f"{BACKEND_URL}/catalog/emirates")
    test_http_endpoint("6. GET /catalog/services", f"{BACKEND_URL}/catalog/services")
    test_http_endpoint("7. GET /ads", f"{BACKEND_URL}/ads/")

    print("==================================================")

if __name__ == "__main__":
    main()
