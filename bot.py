"""Local browser entry point using Pipecat's built-in SmallWebRTC runner."""
import asyncio
import os
import aiohttp
import sys
from loguru import logger

from dotenv import load_dotenv
from pipecat.frames.frames import TTSSpeakFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.runner.types import SmallWebRTCRunnerArguments
from pipecat.transports.base_transport import TransportParams
from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport

from app.interview import Interview
from app.pipeline import AudioInputDiagnostic, InterviewProcessor, OutputTelemetry, make_aggregator, voice_detector, smart_turn_enabled, LanguageEvidence
from app.providers import build_stt, build_tts
from app.interviewer import build_interviewer
from app.fillers import build_fillers
from app.storage import Store
from app.recording import DemoRecording
from pathlib import Path

load_dotenv(override=False)


def noise_filter():
    """Microphone clean-up before VAD and speech recognition, running locally.

    voxlock keeps only the participant's voice (other people, TV); rnnoise removes steady
    noise. Falls back to no filter rather than failing the call.
    """
    choice = os.getenv("NOISE_FILTER", "voxlock")
    try:
        if choice == "voxlock":
            from voxlock.pipecat import VoxLockFilter
            selected = VoxLockFilter()
            # It learns the first voice it hears. Stay off until the participant is
            # answering, so it can never lock onto the agent's own greeting.
            selected._filtering = False
        elif choice == "rnnoise":
            import pyrnnoise  # noqa: F401
            from pipecat.audio.filters.rnnoise_filter import RNNoiseFilter
            selected = RNNoiseFilter()
        else:
            return None
    except Exception as exc:
        print(f"Noise filter {choice} unavailable ({type(exc).__name__}); continuing without it.", flush=True)
        return None
    print(f"Noise filter: {choice}.", flush=True)
    return selected


async def run_until_gone(run, gone, release, timeout=10):
    """Wait for the call to end; once the browser has left, do not wait for ever.

    A browser that leaves while the agent is already hanging up can leave the pipeline
    waiting on itself, holding a speech connection and never writing the final record.
    """
    left = asyncio.create_task(gone.wait())
    try:
        await asyncio.wait({run, left}, return_when=asyncio.FIRST_COMPLETED)
        if not run.done():
            await asyncio.wait({run}, timeout=timeout)
        if run.done():
            return await run
        print("Call cleanup did not finish; closing it.", flush=True)
        run.cancel()
        await asyncio.wait({run}, timeout=2)
        try:
            async with asyncio.timeout(3):
                await release()
        except Exception as exc:
            print(f"Speech connection close failed ({type(exc).__name__}).", flush=True)
    finally:
        left.cancel()


async def bot(runner_args: SmallWebRTCRunnerArguments):
    # Runner defaults to DEBUG, which exposes spoken text and signed session URLs.
    logger.remove()
    private_modules = ("pipecat.services", "pipecat.pipeline")
    logger.add(sys.stderr, level="WARNING",
               filter=lambda r: not (r["name"] or "").startswith(private_modules))
    logger.add(lambda msg: print(f"Voice pipeline error in {msg.record['name']}", file=sys.stderr),
               level="ERROR",
               filter=lambda r: (r["name"] or "").startswith(private_modules))
    async with aiohttp.ClientSession(trust_env=True) as http_session:
        await run_bot(runner_args, http_session)


async def run_bot(runner_args: SmallWebRTCRunnerArguments, http_session):
    body = runner_args.body if isinstance(runner_args.body, dict) else {}
    language = body.get("profile", os.getenv("INTERVIEW_LANGUAGE", "ln"))
    if language not in {"ln", "fr", "en"}:
        raise ValueError("Unsupported interview profile")
    stt, tts = build_stt(language), build_tts(http_session, language=language)
    mic_filter = noise_filter()
    transport = SmallWebRTCTransport(
        webrtc_connection=runner_args.webrtc_connection,
        params=TransportParams(audio_in_enabled=True, audio_out_enabled=True,
                               audio_in_filter=mic_filter),
    )
    session = Interview(language=language)
    store = Store(os.getenv("DATABASE_PATH", "data/interviews.sqlite3"))
    evidence = LanguageEvidence()
    fillers, _filler_task = build_fillers(http_session, language)
    controller = InterviewProcessor(session, store, evidence, build_interviewer(http_session), fillers=fillers)
    aggregator = make_aggregator(voice_detector(), smart_turn=smart_turn_enabled())
    controller.turn_analyzer = aggregator.turn_analyzer
    controller.voice_lock = mic_filter if getattr(mic_filter, "_filtering", True) is False else None
    processors = [transport.input(), AudioInputDiagnostic(), stt, evidence, aggregator,
                  controller, tts, OutputTelemetry(controller), transport.output()]
    recording = None
    if os.getenv("DEMO_RECORD_AUDIO") == "1":
        recording = DemoRecording(Path(os.getenv("DEMO_RECORDING_DIR", "data/recordings")), session.id)
        processors.append(recording.processor)
    pipeline = Pipeline(processors)
    task = PipelineTask(pipeline, params=PipelineParams(
        allow_interruptions=True, enable_metrics=True, enable_usage_metrics=False))
    store.save(session)

    @stt.event_handler("on_connected")
    async def stt_connected(service):
        print("Speech recognition provider connected.", flush=True)

    @transport.event_handler("on_client_connected")
    async def connected(transport, client):
        print(f"Browser connected: {session.id}", flush=True)
        if recording:
            await recording.start()
            print("Demo audio recording enabled for this session.", flush=True)

    @task.rtvi.event_handler("on_client_ready")
    async def client_ready(rtvi):
        if not session.transcript:
            print("Browser ready; generating greeting.", flush=True)
            greeting = session.start()
            store.save(session)
            await task.queue_frames([TTSSpeakFrame(greeting)])

    gone = asyncio.Event()

    @transport.event_handler("on_client_disconnected")
    async def disconnected(transport, client):
        print(f"Browser disconnected: {session.id}", flush=True)
        gone.set()
        await task.cancel()

    try:
        await run_until_gone(asyncio.create_task(PipelineRunner(handle_sigint=False).run(task)),
                             gone, getattr(stt, "_disconnect", stt.cleanup))  # cleanup alone keeps the socket
    finally:
        await controller.drain()
        if recording:
            session.demo_recording = await recording.close()
        session.mark_unconfirmed()
        if session.status == "active":
            session.finish("disconnected")
        store.save(session)
        print(f"Interview saved: {session.id}; status={session.status}", flush=True)
        if session.demo_recording:
            print(f"Demo audio saved: {session.demo_recording['file']}", flush=True)


if __name__ == "__main__":
    from pipecat.runner.run import main
    main()
