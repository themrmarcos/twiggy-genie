"""Single-origin cloud gateway; explicit cross-origin frontend allowlist."""
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
import asyncio
import os
import time
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from starlette.staticfiles import StaticFiles

API = "http://127.0.0.1:8103"
MCP = "http://127.0.0.1:8101"
ALLOWED_ORIGINS = [x.strip().rstrip("/") for x in os.getenv("TWIGGY_CORS_ORIGINS", "").split(",") if x.strip()]
PUBLIC_URL = os.getenv("TWIGGY_PUBLIC_URL", "").rstrip("/")
if PUBLIC_URL and PUBLIC_URL not in ALLOWED_ORIGINS:
    ALLOWED_ORIGINS.append(PUBLIC_URL)
DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
MAX_BODY = 1024 * 1024
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer", "transfer-encoding", "upgrade", "host"}
limits = defaultdict(deque)
chat_slots = asyncio.Semaphore(3)

@asynccontextmanager
async def lifespan(app):
    async with httpx.AsyncClient(timeout=httpx.Timeout(connect=8, read=None, write=30, pool=15), trust_env=False, follow_redirects=False) as client:
        app.state.client = client
        yield

app = FastAPI(title="Twiggy Genie cloud gateway", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "Mcp-Session-Id", "MCP-Protocol-Version", "Last-Event-ID"],
    expose_headers=["Mcp-Session-Id", "WWW-Authenticate", "MCP-Protocol-Version"])

def limited(key, cap, seconds=60):
    now = time.monotonic()
    queue = limits[key]
    while queue and queue[0] <= now - seconds:
        queue.popleft()
    if len(queue) >= cap:
        return True
    queue.append(now)
    return False

def reject(reason, code):
    return JSONResponse({"detail": reason}, status_code=code)

async def proxy(request, base, path):
    # Only fixed internal destinations are used. The model and files are not routed.
    origin = request.headers.get("origin")
    host = request.headers.get("host", "")
    if origin and origin not in ALLOWED_ORIGINS and (urlsplit(origin).scheme not in {"http", "https"} or urlsplit(origin).netloc.casefold() != host.casefold()):
        return reject("Cross-origin requests are not allowed", 403)
    if path in {"/api/auth/signup", "/api/auth/login", "/api/eval/token"} and limited("auth", 20):
        return reject("Demo account rate limit; retry in a minute", 429)
    chat = path in {"/api/chat", "/api/chat/stream"}
    if chat and (limited("chat", 20) or chat_slots.locked()):
        return reject("Demo chat busy; please retry shortly", 429)
    if base == MCP and request.method == "POST" and limited("mcp", 180):
        return reject("Demo MCP rate limit; retry shortly", 429)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_BODY:
            return reject("Request too large", 413)
    # Validate Origin above; remove it on this trusted allowlisted hop.
    headers = {key: value for key, value in request.headers.items() if key.lower() not in HOP | {"origin", "content-length", "cookie", "forwarded", "x-forwarded-host", "x-forwarded-proto", "x-forwarded-for"}}
    if chat:
        await chat_slots.acquire()
    try:
        target = base + path + ("?" + request.url.query if request.url.query else "")
        upstream = await request.app.state.client.send(request.app.state.client.build_request(request.method, target, headers=headers, content=bytes(body)), stream=True)
    except httpx.HTTPError:
        if chat:
            chat_slots.release()
        return reject("Demo service unavailable", 502)
    except BaseException:
        if chat:
            chat_slots.release()
        raise
    async def stream():
        try:
            async for chunk in upstream.aiter_raw():
                yield chunk
        finally:
            await upstream.aclose()
            if chat:
                chat_slots.release()
    outgoing = {k: v for k, v in upstream.headers.items() if k.lower() not in HOP | {"set-cookie"}}
    outgoing["Cache-Control"] = "no-store"
    return StreamingResponse(stream(), status_code=upstream.status_code, headers=outgoing)

@app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
async def api(request: Request, path: str):
    return await proxy(request, API, "/api/" + path)

@app.get("/health")
async def health(request: Request):
    return await proxy(request, API, "/health")

@app.api_route("/mcp", methods=["GET", "POST", "DELETE", "OPTIONS"])
async def mcp(request: Request):
    return await proxy(request, MCP, "/mcp")

@app.get("/.well-known/oauth-protected-resource/mcp")
async def metadata(request: Request):
    return await proxy(request, MCP, "/.well-known/oauth-protected-resource/mcp")

# The built app, not the backend folder, is the only public static directory.
app.mount("/", StaticFiles(directory=DIST, html=True), name="frontend")
