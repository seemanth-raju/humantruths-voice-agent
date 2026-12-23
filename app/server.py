"""Local SmallWebRTC server with Pipecat's playground and an audio-file test client."""
import os
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4
from collections import OrderedDict

from fastapi import FastAPI, BackgroundTasks, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pipecat_ai_small_webrtc_prebuilt.frontend import SmallWebRTCPrebuiltUI
from pipecat.runner.types import SmallWebRTCRunnerArguments
from pipecat.transports.smallwebrtc.request_handler import (
    SmallWebRTCRequest, SmallWebRTCRequestHandler, SmallWebRTCPatchRequest, IceCandidate,
)

from bot import bot

ROOT = Path(__file__).resolve().parents[1]
CLIPS = {"ln": "full-mixed-01", "fr": "full-mixed-01", "en": "full-english-01"}
handler = SmallWebRTCRequestHandler()
# Only local pending client sessions; cap to avoid unbounded stale entries.
sessions = OrderedDict()


def profile(value=None):
    selected = value or os.getenv("INTERVIEW_LANGUAGE", "ln")
    if selected not in CLIPS:
        raise HTTPException(400, "Invalid interview profile")
    return selected


@asynccontextmanager
async def lifespan(app):
    yield
    await handler.close()


app = FastAPI(lifespan=lifespan)
app.mount("/client", SmallWebRTCPrebuiltUI)
app.mount("/test", StaticFiles(directory=ROOT / "web", html=True), name="audio-test")


@app.get("/", include_in_schema=False)
async def home():
    return RedirectResponse("/client/")


@app.get("/english", include_in_schema=False)
async def english():
    return RedirectResponse("/test/?profile=en&mode=mic")


@app.get("/api/test/config")
async def configuration():
    return {"default_profile": profile()}


@app.get("/api/test/clips/{language}")
async def available_clips(language: str):
    language = profile(language)
    directory = ROOT / "data" / "simulations" / CLIPS[language]
    return [{"name": p.name, "url": f"/api/test/clips/{language}/{p.name}"}
            for p in sorted(directory.glob("participant_*.wav")) if p.is_file()]


@app.get("/api/test/clips/{language}/{filename}")
async def demo_clip(language: str, filename: str):
    language = profile(language)
    if filename not in {f"participant_{i:02}.wav" for i in range(1, 100)}:
        raise HTTPException(404, "Unknown synthetic clip")
    path = ROOT / "data" / "simulations" / CLIPS[language] / filename
    if not path.is_file():
        raise HTTPException(404, "Synthetic clip unavailable")
    return FileResponse(path, media_type="audio/wav")


@app.post("/start")
async def start(request: Request):
    data = await request.json()
    body = data.get("body") or {}
    selected = profile(body.get("profile") if isinstance(body, dict) else None)
    session_id = str(uuid4())
    sessions[session_id] = selected
    while len(sessions) > 200:
        sessions.popitem(last=False)
    result = {"sessionId": session_id}
    if data.get("enableDefaultIceServers"):
        result["iceConfig"] = {"iceServers": [{"urls": ["stun:stun.l.google.com:19302"]}]}
    return result


async def handle_offer(request: SmallWebRTCRequest, background_tasks: BackgroundTasks, selected: str):
    async def on_connection(connection):
        args = SmallWebRTCRunnerArguments(webrtc_connection=connection, body={"profile": selected})
        background_tasks.add_task(bot, args)
    return await handler.handle_web_request(request, on_connection)


@app.post("/api/offer")
async def direct_offer(request: SmallWebRTCRequest, background_tasks: BackgroundTasks):
    body = request.request_data if isinstance(request.request_data, dict) else {}
    return await handle_offer(request, background_tasks, profile(body.get("profile")))


@app.patch("/api/offer")
async def patch_offer(request: SmallWebRTCPatchRequest):
    await handler.handle_patch_request(request)
    return {"status": "success"}


@app.post("/sessions/{session_id}/api/offer")
async def session_offer(session_id: str, request: Request, background_tasks: BackgroundTasks):
    selected = sessions.get(session_id)
    if selected is None:
        raise HTTPException(404, "Unknown session")
    data = await request.json()
    offer = SmallWebRTCRequest(sdp=data["sdp"], type=data["type"], pc_id=data.get("pc_id"), restart_pc=data.get("restart_pc"))
    return await handle_offer(offer, background_tasks, selected)


@app.patch("/sessions/{session_id}/api/offer")
async def session_patch(session_id: str, request: Request):
    if session_id not in sessions:
        raise HTTPException(404, "Unknown session")
    data = await request.json()
    patch = SmallWebRTCPatchRequest(pc_id=data["pc_id"], candidates=[IceCandidate(**c) for c in data.get("candidates", [])])
    return await patch_offer(patch)
