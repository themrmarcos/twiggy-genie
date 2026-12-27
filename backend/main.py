import re
import asyncio
import json
import os
from fastapi.responses import StreamingResponse
from telemetry import ChatMetrics, current_metrics, summary

from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field

from orders import router as orders_router
from database import Base, engine
from commerce import router as commerce_router
from auth import (
    router as auth_router,
    get_current_user,
    security
)
from cart import router as cart_router
from genie_agent import run_genie, call_mcp_tool, format_tool_result


class ChatRequest(BaseModel):
    message: str
    history: list[dict] = Field(default_factory=list)


Base.metadata.create_all(bind=engine)


app = FastAPI(
    title="Twiggy Genie API",
    description="AI-powered food ordering platform",
    version="1.0.0"
)


# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("TWIGGY_CORS_ORIGINS","http://localhost:5173,http://127.0.0.1:5173").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Register routers
app.include_router(commerce_router)
app.include_router(auth_router)
app.include_router(cart_router)
app.include_router(orders_router)


# Home endpoint
@app.get("/")
def home():
    return {
        "message": "Welcome to Twiggy Genie AI",
        "status": "running"
    }


# Health endpoint
@app.get("/health")
def health():
    return {
        "status": "healthy"
    }


# Genie chat endpoint
async def _chat_impl(
    request: ChatRequest,
    credentials: HTTPAuthorizationCredentials = Depends(security),
    user=Depends(get_current_user)
):
    message = request.message.strip()

    if not message:
        raise HTTPException(
            status_code=400,
            detail="Message cannot be empty"
        )

    try:
        # A high-value confirmation requires a distinct, explicit phrase.
        high_value = re.fullmatch(r"confirm high value order (TG-[0-9A-F]{12})[.!]?", message, re.IGNORECASE)
        if high_value:
            arguments = {"confirmation_id":high_value.group(1).upper(), "high_value_confirmed":True}
            actual = await call_mcp_tool(credentials.credentials, "place_order", arguments)
            return {"message":format_tool_result("place_order",actual),"tool":"place_order","arguments":arguments}
        # Explicit order placement: require the exact preview confirmation ID.
        confirmation = re.fullmatch(
            r"confirm(?: order)? (TG-[0-9A-F]{12})[.!]?",
            message,
            re.IGNORECASE,
        )
        if confirmation:
            arguments = {"confirmation_id": confirmation.group(1).upper()}
            actual = await call_mcp_tool(
                credentials.credentials, "place_order", arguments
            )
            from genie_agent import _extract_result_data
            result_data = _extract_result_data(actual)
            reply = format_tool_result("place_order", actual)
            if isinstance(result_data,dict) and result_data.get("requires_additional_confirmation"):
                reply += "\nTo confirm this high-value order, type: Confirm high value order " + arguments["confirmation_id"]
            return {
                "message": reply,
                "tool": "place_order",
                "arguments": arguments,
            }

        # Cancellation is a two-step flow. A request only asks for confirmation;
        # the database-changing tool runs only after the explicit second phrase.
        cancel_confirmation = re.fullmatch(
            r"confirm cancellation ([0-9a-f-]{36}|TG-[0-9A-F]{12})[.!]?",
            message,
            re.IGNORECASE,
        )
        if cancel_confirmation:
            order_id = cancel_confirmation.group(1)
            arguments = {"order_id": order_id}
            actual = await call_mcp_tool(
                credentials.credentials, "cancel_order", arguments
            )
            return {
                "message": format_tool_result("cancel_order", actual),
                "tool": "cancel_order",
                "arguments": arguments,
            }

        cancel_request = re.search(
            r"\bcancel(?: my)? order ([0-9a-f-]{36}|TG-[0-9A-F]{12})\b",
            message,
            re.IGNORECASE,
        )
        if cancel_request:
            order_id = cancel_request.group(1)
            return {
                "message": (
                    "Please confirm that you want to cancel this order. "
                    "If yes, type: Confirm cancellation " + order_id
                ),
                "tool": None,
                "arguments": {},
            }

        if message.lower().strip(" .!") in {"yes", "confirm", "confirm order", "place order", "yes confirm", "yes, confirm"}:
            return {"message": "To confirm your preview, type Confirm order followed by its confirmation ID. If expired, request a fresh preview.", "tool": None, "arguments": {}}
        result = await run_genie(
            message,
            credentials.credentials,
            request.history[-8:]
        )

        reply = result["message"]
        if result.get("tool") is None and ("tool_call" in reply or "call:track_order" in reply):
            reply = "I could not interpret that request. Please rephrase it."
        if result.get("tool") == "preview_order":
            from genie_agent import _extract_result_data
            data = _extract_result_data(result.get("result", {}))
            if isinstance(data, dict) and data.get("confirmation_id") and not data.get("error") and not result.get("result", {}).get("isError"):
                reply += "\n\nTo place this order, type: Confirm order " + data["confirmation_id"]
                if data.get("requires_additional_confirmation"):
                    reply += "\nOrders above ₹2,000 require an additional explicit confirmation."
        return {
            "message": reply,
            "tool": result.get("tool"),
            "arguments": result.get("arguments", {})
        }

    except Exception as error:
        print("GENIE CHAT ERROR:", repr(error))

        raise HTTPException(
            status_code=500,
            detail="Genie could not process your request."
        )

@app.post("/api/chat")
async def chat(request: ChatRequest, credentials: HTTPAuthorizationCredentials=Depends(security), user=Depends(get_current_user)):
    metrics=ChatMetrics()
    mark=current_metrics.set(metrics)
    try:
        response=await _chat_impl(request,credentials,user)
        return {**response,"metrics":summary(metrics),"trace":metrics.trace}
    finally:
        current_metrics.reset(mark)


@app.post("/api/chat/stream")
async def chat_stream(request: ChatRequest, credentials: HTTPAuthorizationCredentials=Depends(security), user=Depends(get_current_user)):
    if not request.message.strip():
        raise HTTPException(400,"Message cannot be empty")
    queue=asyncio.Queue()
    async def work():
        metrics=ChatMetrics(events=queue)
        mark=current_metrics.set(metrics)
        try:
            response=await _chat_impl(request,credentials,user)
            await queue.put({"type":"final",**response,"metrics":summary(metrics),"trace":metrics.trace})
        except Exception:
            await queue.put({"type":"error","message":"Genie could not process your request."})
        finally:
            current_metrics.reset(mark)
            await queue.put(None)
    async def events():
        job=asyncio.create_task(work())
        try:
            yield "data: " + json.dumps({"type":"start"}) + "\n\n"
            while True:
                try:
                    event=await asyncio.wait_for(queue.get(),timeout=15)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if event is None: break
                yield "data: " + json.dumps(event,ensure_ascii=False) + "\n\n"
        finally:
            if not job.done():
                job.cancel()
                await asyncio.gather(job,return_exceptions=True)
    return StreamingResponse(events(),media_type="text/event-stream",
                             headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})
