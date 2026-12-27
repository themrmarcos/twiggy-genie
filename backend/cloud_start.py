"""Container entrypoint. Initialize demo data, then supervise API, MCP and gateway."""
import os
import signal
import socket
import subprocess
import sys
import time
from urllib.parse import urlsplit

def origin(value):
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.path not in {"", "/"} or parsed.query or parsed.fragment or parsed.username or parsed.password:
        raise ValueError("TWIGGY_PUBLIC_URL must be an origin (scheme and host, no path)")
    if parsed.scheme != "https" and parsed.hostname not in {"127.0.0.1", "localhost"}:
        raise ValueError("Use an HTTPS public URL; HTTP is for local testing only")
    return value.rstrip("/")

def configure():
    secret = os.environ.get("JWT_SECRET", "")
    if len(secret) < 32 or secret.startswith("replace_"):
        raise ValueError("Set a unique random JWT_SECRET of at least 32 characters")
    public = origin(os.environ.get("TWIGGY_PUBLIC_URL", "http://localhost:8080"))
    model_url = urlsplit(os.environ.get("LM_STUDIO_URL", ""))
    if model_url.scheme not in {"http", "https"} or not model_url.hostname or model_url.username or model_url.password:
        raise ValueError("Set LM_STUDIO_URL to an authorized OpenAI-compatible model base URL")
    if os.getenv("GENIE_API_KEY") and model_url.scheme != "https" and model_url.hostname not in {"127.0.0.1", "localhost"}:
        raise ValueError("Use HTTPS for authenticated remote model inference")
    os.environ["TWIGGY_PUBLIC_URL"] = public
    os.environ["TWIGGY_JWT_ISSUER"] = public
    os.environ["TWIGGY_MCP_AUDIENCE"] = public + "/mcp"
    os.environ["MCP_URL"] = "http://127.0.0.1:8101/mcp"
    os.environ.setdefault("GENIE_INFERENCE_MODE", "hosted")
    os.environ.setdefault("TWIGGY_DB_PATH", "/var/lib/twiggy/twiggy.db")
    if "*" in os.getenv("TWIGGY_CORS_ORIGINS", "").split(","):
        raise ValueError("Set specific frontend origins, not a wildcard")

def wait_for_port(port, child, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise RuntimeError(f"Service on port {port} exited")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return
        except OSError:
            time.sleep(0.25)
    raise RuntimeError(f"Service on port {port} did not start")

def main():
    configure()
    from cart import CartItem
    from orders import Order
    from seed import seed_database
    seed_database()
    port = int(os.getenv("PORT", "8080"))
    processes = []
    def start(args):
        child = subprocess.Popen([sys.executable, *args], env=os.environ.copy())
        processes.append(child)
        return child
    def stop(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        mcp = start(["-c", "from mcp_server import mcp; mcp.settings.host='127.0.0.1'; mcp.settings.port=8101; mcp.run(transport='streamable-http')"])
        wait_for_port(8101, mcp)
        api = start(["-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8103"])
        wait_for_port(8103, api)
        start(["-m", "uvicorn", "cloud_gateway:app", "--host", "0.0.0.0", "--port", str(port)])
        while all(child.poll() is None for child in processes):
            time.sleep(0.5)
        raise RuntimeError("A Twiggy service exited; shutting down the remaining services")
    except KeyboardInterrupt:
        pass
    finally:
        for child in reversed(processes):
            if child.poll() is None:
                child.terminate()
        for child in processes:
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()

if __name__ == "__main__":
    main()
