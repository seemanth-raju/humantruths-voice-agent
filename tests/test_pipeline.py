"""Real Pipecat queues and turn strategies; fake speech at audio boundaries."""
import asyncio

import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, InputAudioRawFrame, InterruptionFrame, TTSAudioRawFrame, TTSSpeakFrame,
    TranscriptionFrame, VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineTask, PipelineParams
from pipecat.processors.frame_processor import FrameProcessor, FrameDirection

from app.interview import Interview, utc
from app.pipeline import InterviewProcessor, OutputTelemetry, make_aggregator
from app.storage import Store
from app.validation import validate_record as validate


class FakeTTS(FrameProcessor):
    def __init__(self):
        super().__init__()
        self.spoken = []
        self.interruptions = 0

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, TTSSpeakFrame):
            self.spoken.append(frame.text)
            await self.push_frame(TTSAudioRawFrame(audio=b"\0" * 640, sample_rate=16000, num_channels=1))
            await self.push_frame(BotStartedSpeakingFrame(), FrameDirection.UPSTREAM)
        elif isinstance(frame, InterruptionFrame):
            self.interruptions += 1
            await self.push_frame(frame, direction)
        else:
            await self.push_frame(frame, direction)


@pytest.fixture(autouse=True)
def short_silences(monkeypatch):
    monkeypatch.setenv("END_OF_ANSWER_SECONDS", "0.1")


async def until(predicate, timeout=6):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.02)


@pytest.mark.asyncio
async def test_real_pipecat_turns_and_barge_in(tmp_path):
    state = Interview()
    store = Store(tmp_path / "pipeline.sqlite")
    controller = InterviewProcessor(state, store)
    tts = FakeTTS()
    task = PipelineTask(Pipeline([make_aggregator(interrupt_min_words=1), controller, tts, OutputTelemetry(controller)]),
                        params=PipelineParams(allow_interruptions=True))
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    try:
        await task.queue_frames([TTSSpeakFrame(state.start())])
        await until(lambda: len(tts.spoken) == 1)
        await task.queue_frames([VADUserStartedSpeakingFrame()])
        await until(lambda: tts.interruptions > 0 and len(state.interruptions) == 1)
        await task.queue_frames([TranscriptionFrame("yes", "test", utc(), finalized=True),
                                 VADUserStoppedSpeakingFrame()])
        await until(lambda: state.phase == "eligibility" and len(tts.spoken) == 2)
        await until(lambda: state.latency[-1]["turn_to_first_audio_ms"] is not None)
        assert state.consent is True
        assert state.transcript[0]["delivery"] == "interrupted"
        assert store.read(state.id)["consent"] is True
        assert state.latency[-1]["vad_stop_to_first_audio_ms"] is not None
    finally:
        await task.cancel()
        await asyncio.wait_for(runner, 5)


@pytest.mark.asyncio
async def test_actual_pipeline_speaks_the_interviewer_question(tmp_path):
    from app.interviewer import Decision

    class FakeLLM:
        provider = "test"
        model = "fake"
        async def next_turn(self, payload):
            assert payload["latest_participant_message"] == "My mother had a fever after hers."
            return Decision("answer", "What happened when she had the fever?", "What happened when she had the fever?",
                            [], "experiences")

    state = Interview()
    store = Store(tmp_path / "llm.sqlite")
    controller = InterviewProcessor(state, store, interviewer=FakeLLM(), idle_timeout=0)
    tts = FakeTTS()
    task = PipelineTask(Pipeline([make_aggregator(), controller, tts, OutputTelemetry(controller)]),
                        params=PipelineParams(allow_interruptions=True))
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    try:
        state.start()
        state.respond("yes")
        state.respond("yes")
        await task.queue_frames([VADUserStartedSpeakingFrame(),
                                 TranscriptionFrame("My mother had a fever after hers.", "test", utc(), finalized=True),
                                 VADUserStoppedSpeakingFrame()])
        await until(lambda: bool(tts.spoken))
        assert tts.spoken[-1] == "What happened when she had the fever?"
        saved = store.read(state.id)
        assert saved["transcript"][-1]["prompt_source"] == "llm"
        assert saved["active_objective"] == "experiences"
        assert saved["latency"][-1]["llm"]["status"] == "applied"
    finally:
        await task.cancel()
        await asyncio.wait_for(runner, 5)


@pytest.mark.asyncio
async def test_silence_triggers_a_spoken_checkin(tmp_path):
    state = Interview()
    controller = InterviewProcessor(state, Store(tmp_path / "idle.sqlite"), idle_timeout=0.2)
    tts = FakeTTS()
    task = PipelineTask(Pipeline([make_aggregator(), controller, tts, OutputTelemetry(controller)]),
                        params=PipelineParams(allow_interruptions=True))
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    try:
        await task.queue_frames([TTSSpeakFrame(state.start())])
        await until(lambda: len(tts.spoken) == 1)
        await controller.queue_frame(BotStoppedSpeakingFrame(), FrameDirection.UPSTREAM)
        await until(lambda: len(tts.spoken) == 2, timeout=3)
        assert state.transcript[-1]["prompt_id"] == "consent_clarify"
        assert state.idle_events
    finally:
        await task.cancel()
        await asyncio.wait_for(runner, 5)


class SpeakingTTS(FakeTTS):
    """Reports playback finished right after it starts."""
    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, TTSSpeakFrame):
            await self.push_frame(BotStoppedSpeakingFrame(), FrameDirection.UPSTREAM)


@pytest.mark.asyncio
async def test_call_hangs_up_after_the_closing_words(tmp_path):
    state = Interview()
    state.start()
    closing = state.respond("No, I do not want to take part.")
    assert state.status != "active"
    controller = InterviewProcessor(state, Store(tmp_path / "end.sqlite"), idle_timeout=0)
    tts = SpeakingTTS()
    task = PipelineTask(Pipeline([make_aggregator(), controller, tts, OutputTelemetry(controller)]))
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    await task.queue_frames([TTSSpeakFrame(closing)])
    await asyncio.wait_for(runner, 6)  # ended by the pipeline itself, not cancelled
    assert controller.hung_up and tts.spoken == [closing]


@pytest.mark.asyncio
async def test_noise_transcript_is_ignored(tmp_path):
    state = Interview()
    state.start()
    controller = InterviewProcessor(state, Store(tmp_path / "noise.sqlite"), idle_timeout=0)
    tts = FakeTTS()
    task = PipelineTask(Pipeline([make_aggregator(), controller, tts, OutputTelemetry(controller)]))
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    try:
        await task.queue_frames([VADUserStartedSpeakingFrame(),
                                 TranscriptionFrame("Thank you.", "test", utc(), finalized=True),
                                 VADUserStoppedSpeakingFrame()])
        await until(lambda: controller.ignored == 1)
        assert state.phase == "consent" and len(state.transcript) == 1
    finally:
        await task.cancel()
        await asyncio.wait_for(runner, 5)


@pytest.mark.asyncio
async def test_listening_sound_plays_before_the_question(tmp_path):
    from pipecat.frames.frames import OutputAudioRawFrame
    from app.fillers import Fillers, trim
    from app.interviewer import Decision

    class FakeLLM:
        provider, model = "test", "fake"
        async def next_turn(self, payload):
            await asyncio.sleep(0.3)   # still thinking when the participant has gone quiet
            return Decision("answer", "What happened next?", "What happened next?", [], "experiences")

    class Order(FakeTTS):
        async def process_frame(self, frame, direction):
            if type(frame) is OutputAudioRawFrame:
                self.spoken.append("<sound>")
            await super().process_frame(frame, direction)

    assert trim(b"\0\0" * 100) == b"" and len(trim(b"\0\0" * 2000 + b"\x10\x27" * 10 + b"\0\0" * 2000)) < 4000
    state = Interview(language="ln")
    controller = InterviewProcessor(state, Store(tmp_path / "f.sqlite"), interviewer=FakeLLM(), idle_timeout=0,
                                    fillers=Fillers({"ln": [("Mm.", b"\x10\x27" * 240)]}))
    tts = Order()
    task = PipelineTask(Pipeline([make_aggregator(), controller, tts, OutputTelemetry(controller)]))
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    try:
        state.start(); state.respond("ee"); state.respond("ee")
        await task.queue_frames([VADUserStartedSpeakingFrame(),
                                 TranscriptionFrame("Mama na ngai azwaki fièvre.", "test", utc(), finalized=True),
                                 VADUserStoppedSpeakingFrame()])
        await until(lambda: len(tts.spoken) == 2)
        assert tts.spoken == ["<sound>", "What happened next?"]
        assert state.latency[-1]["filler"] == "Mm."
    finally:
        await task.cancel()
        await asyncio.wait_for(runner, 5)


@pytest.mark.asyncio
async def test_unfinished_answer_is_held_and_joined_with_what_follows(tmp_path):
    from app.language import unfinished
    assert unfinished("I think they are more like a medicine that we take")
    assert unfinished("my recent vaccination was and.") and not unfinished("It was from my local doctor.")
    state = Interview(language="en")
    controller = InterviewProcessor(state, Store(tmp_path / "hold.sqlite"), idle_timeout=0, hold=0.4)
    tts = SpeakingTTS()
    task = PipelineTask(Pipeline([make_aggregator(), controller, tts, OutputTelemetry(controller)]))
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    try:
        state.start(); state.respond("yes"); state.respond("yes")
        await task.queue_frames([VADUserStartedSpeakingFrame(),
                                 TranscriptionFrame("They are like a medicine that we take", "test", utc(), finalized=True),
                                 VADUserStoppedSpeakingFrame()])
        await asyncio.sleep(0.2)
        assert not tts.spoken          # the bot keeps quiet
        await task.queue_frames([VADUserStartedSpeakingFrame(),
                                 TranscriptionFrame("you know, to not get diseases.", "test", utc(), finalized=True),
                                 VADUserStoppedSpeakingFrame()])
        await until(lambda: len(tts.spoken) == 1)
        assert len(state.answers) == 1
        assert state.answers[0]["text"] == "They are like a medicine that we take you know, to not get diseases."
        controller.bot_started_at -= 10   # that question has long been heard
        # With nothing more said, a held answer is still taken after the wait.
        await task.queue_frames([VADUserStartedSpeakingFrame(),
                                 TranscriptionFrame("My doctor said it is going", "test", utc(), finalized=True),
                                 VADUserStoppedSpeakingFrame()])
        await until(lambda: len(tts.spoken) == 2)
    finally:
        await task.cancel()
        await asyncio.wait_for(runner, 5)


@pytest.mark.asyncio
async def test_agent_yields_when_the_participant_carries_on(tmp_path):
    """A finished-sounding sentence, a pause, then more: the reply is withdrawn and the
    two parts become one answer. A later barge-in is still an ordinary interruption."""
    state = Interview(language="en")
    store = Store(tmp_path / "yield.sqlite")
    controller = InterviewProcessor(state, store, idle_timeout=0, hold=0)
    tts = FakeTTS()
    task = PipelineTask(Pipeline([make_aggregator(interrupt_min_words=1), controller, tts,
                                  OutputTelemetry(controller)]))
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))

    async def say(text):
        await task.queue_frames([VADUserStartedSpeakingFrame(),
                                 TranscriptionFrame(text, "test", utc(), finalized=True),
                                 VADUserStoppedSpeakingFrame()])
    try:
        state.start(); state.respond("yes"); state.respond("yes")
        before = len(state.transcript)
        await say("I went to my doctor because I had a cold.")
        await until(lambda: len(tts.spoken) == 1)
        await say("But he said it is better to get the vaccination done.")
        await until(lambda: len(tts.spoken) == 2 and state.continuations == 1)
        assert len(state.answers) == 1 and len(state.transcript) == before + 2
        assert state.answers[0]["text"] == ("I went to my doctor because I had a cold. "
                                            "But he said it is better to get the vaccination done.")
        earlier = len(state.interruptions)   # the unspoken opening question in this harness
        assert validate(store.read(state.id))["passed"]
        controller.bot_started_at -= 10          # the question has been playing for a while
        await say("He is a good doctor.")
        await until(lambda: len(state.answers) == 2)
        assert state.continuations == 1 and len(state.interruptions) == earlier + 1
    finally:
        await task.cancel()
        await asyncio.wait_for(runner, 5)


@pytest.mark.asyncio
async def test_late_speech_joins_silently_before_the_agent_speaks(tmp_path):
    """Pieces of one answer that arrive while the reply is prepared never cause speech or
    a repeated question; once the agent is heard cutting in, that is kept in the record."""
    state = Interview(language="en")
    controller = InterviewProcessor(state, Store(tmp_path / "late.sqlite"), idle_timeout=0, hold=0.3)
    controller.settle = 0.6
    tts = FakeTTS()
    task = PipelineTask(Pipeline([make_aggregator(interrupt_min_words=1), controller, tts,
                                  OutputTelemetry(controller)]))
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))

    async def say(text):
        await task.queue_frames([VADUserStartedSpeakingFrame(),
                                 TranscriptionFrame(text, "test", utc(), finalized=True),
                                 VADUserStoppedSpeakingFrame()])
    try:
        state.start(); state.respond("yes"); state.respond("yes")
        await say("I went to my doctor because I had a cold.")
        await asyncio.sleep(0.3)
        assert not tts.spoken
        await say("He said it is better to get the vaccination done.")
        await until(lambda: len(tts.spoken) == 1)
        await asyncio.sleep(0.3)
        assert len(tts.spoken) == 1 and len(state.answers) == 1 and not state.withdrawn
        assert "cold. He said" in state.answers[0]["text"]
        await say("So I got it done.")            # now the agent has been heard
        await until(lambda: len(tts.spoken) == 2)
        assert len(state.withdrawn) == 1 and len(state.answers) == 1
    finally:
        await task.cancel()
        await asyncio.wait_for(runner, 5)


@pytest.mark.asyncio
@pytest.mark.parametrize("text,stops", [("Wait.", True), ("Attendez", True), ("Hmm, okay.", False),
                                        ("okay okay yeah right", False), ("Thank you.", False),
                                        ("But my doctor disagreed", True)])
async def test_what_stops_the_agent_mid_sentence(text, stops):
    from app.turns import BargeInStrategy
    strategy, started = BargeInStrategy(min_words=3), []
    async def record():
        started.append(1)
    strategy.trigger_user_turn_started = record
    strategy._bot_speaking = True
    await strategy._handle_transcription(TranscriptionFrame(text, "test", utc()))
    assert bool(started) is stops


def test_turn_needs_a_confident_score(monkeypatch):
    from app.turns import ConfidentSmartTurn, LocalSmartTurnAnalyzerV3
    analyzer = ConfidentSmartTurn(threshold=0.85)
    for score, done in ((0.7, 0), (0.9, 1)):
        monkeypatch.setattr(LocalSmartTurnAnalyzerV3, "_predict_endpoint",
                            lambda self, audio, s=score: {"prediction": 1, "probability": s})
        assert analyzer._predict_endpoint(None)["prediction"] == 1 and analyzer.finished == bool(done)


@pytest.mark.asyncio
async def test_second_piece_without_interruption_never_makes_two_replies(tmp_path):
    from pipecat.frames.frames import LLMContextFrame
    from pipecat.processors.aggregators.llm_context import LLMContext
    state = Interview(language="en")
    state.start(); state.respond("yes"); state.respond("yes")
    controller = InterviewProcessor(state, Store(tmp_path / "two.sqlite"), idle_timeout=0, hold=0.3)
    tts = FakeTTS()
    task = PipelineTask(Pipeline([controller, tts, OutputTelemetry(controller)]))
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    controller.settle = 0.3
    try:
        messages = [{"role": "user", "content": "Mm it hurt."}]
        await task.queue_frames([VADUserStoppedSpeakingFrame(), LLMContextFrame(LLMContext(messages))])
        await asyncio.sleep(0.1)
        messages = messages + [{"role": "user", "content": "No, not furious. It's feverish."}]
        await task.queue_frames([LLMContextFrame(LLMContext(messages))])
        await asyncio.sleep(0.8)
        assert len(tts.spoken) == 1 and len(state.answers) == 1
        assert state.answers[0]["text"].endswith("It's feverish.")
    finally:
        await task.cancel()
        await asyncio.wait_for(runner, 5)


@pytest.mark.asyncio
async def test_stray_phrases_are_left_out_but_recorded(tmp_path):
    from app.pipeline import LanguageEvidence
    state = Interview(language="en")
    state.start(); state.respond("yes"); state.respond("yes")
    evidence = LanguageEvidence()
    controller = InterviewProcessor(state, Store(tmp_path / "stray.sqlite"), evidence, idle_timeout=0, hold=0)
    tts = FakeTTS()
    task = PipelineTask(Pipeline([evidence, make_aggregator(), controller, tts, OutputTelemetry(controller)]))
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    try:
        await task.queue_frames([VADUserStartedSpeakingFrame(),
                                 *(TranscriptionFrame(t, "test", utc(), finalized=t.endswith("lift."))
                                   for t in ("Wow.", "Thank you.", "I usually walk, then I get a lift.")),
                                 VADUserStoppedSpeakingFrame()])
        await until(lambda: len(tts.spoken) == 1)
        assert state.answers[0]["text"] == "I usually walk, then I get a lift."
        assert [d["text"] for d in state.dropped_segments] == ["Wow.", "Thank you."]
        assert validate(Store(tmp_path / "stray.sqlite").read(state.id))["passed"]
    finally:
        await task.cancel()
        await asyncio.wait_for(runner, 5)


@pytest.mark.asyncio
async def test_age_answer_in_two_pieces_is_one_answer(tmp_path):
    state = Interview(language="en")
    state.start(); state.respond("yes")
    controller = InterviewProcessor(state, Store(tmp_path / "gate.sqlite"), idle_timeout=0, hold=0.3)
    controller.settle = 0.4
    tts = FakeTTS()
    task = PipelineTask(Pipeline([make_aggregator(interrupt_min_words=1), controller, tts, OutputTelemetry(controller)]))
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    try:
        for piece in ("Yeah.", "I'm eighteen."):
            await task.queue_frames([VADUserStartedSpeakingFrame(),
                                     TranscriptionFrame(piece, "test", utc(), finalized=True),
                                     VADUserStoppedSpeakingFrame()])
            await asyncio.sleep(0.15)
        await until(lambda: len(tts.spoken) == 1)
        assert state.eligible is True and not state.answers
        assert state.transcript[-1]["prompt_id"] == "perceptions"
    finally:
        await task.cancel()
        await asyncio.wait_for(runner, 5)


@pytest.mark.asyncio
async def test_a_late_last_phrase_does_not_leave_seconds_of_silence(monkeypatch):
    """Final text arriving after the pause was judged used to wait out a 5 s fallback."""
    from pipecat.frames.frames import InterimTranscriptionFrame, LLMContextFrame
    turns = []

    class Sink(FrameProcessor):
        async def process_frame(self, frame, direction):
            await super().process_frame(frame, direction)
            if isinstance(frame, LLMContextFrame):
                turns.append(asyncio.get_running_loop().time())
            await self.push_frame(frame, direction)
    task = PipelineTask(Pipeline([make_aggregator(smart_turn=True), Sink()]))
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    try:
        await asyncio.sleep(0.3)
        await task.queue_frame(VADUserStartedSpeakingFrame())
        await asyncio.sleep(0.2)
        await task.queue_frame(InterimTranscriptionFrame("Fine", "test", utc()))
        await asyncio.sleep(0.2)
        await task.queue_frame(VADUserStoppedSpeakingFrame())
        await asyncio.sleep(0.4)
        await task.queue_frame(TranscriptionFrame("Fine.", "test", utc()))
        sent = asyncio.get_running_loop().time()
        await until(lambda: turns, timeout=3)
        assert turns[0] - sent < 1.6
    finally:
        await task.cancel()
        await asyncio.wait_for(runner, 5)


@pytest.mark.parametrize("text,kept", [
    ("very- Mm-hmm ... bad transportation. Mm-hmm. Yes.", "very- bad transportation. Yes."),
    ("Mm-hmm.", "Mm-hmm."), ("My mother, hmm, was ill.", "My mother, hmm, was ill."), ("Mama alobi", "Mama alobi"),
])
def test_invented_hums_are_left_out_of_answers(text, kept):
    from app.language import without_hums
    assert without_hums(text) == kept


def test_voice_detector_keeps_sentences_whole_and_hears_short_answers(monkeypatch):
    from app.pipeline import voice_detector
    for name in ("VAD_PAUSE_SECONDS", "VAD_START_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    params = voice_detector().params
    assert params.stop_secs == 0.5 and params.start_secs == 0.1


@pytest.mark.asyncio
async def test_final_words_survive_the_interruption_their_own_turn_raises(tmp_path):
    """Live and final text milliseconds apart: Pipecat used to discard the final text."""
    from pipecat.frames.frames import InterimTranscriptionFrame
    from app.turns import KeepsFinalWords

    class Recogniser(KeepsFinalWords, FrameProcessor):
        async def process_frame(self, frame, direction):
            await super().process_frame(frame, direction)
            await self.push_frame(frame, direction)
    state = Interview(language="en")
    state.start(); state.respond("yes"); state.respond("yes")
    controller = InterviewProcessor(state, Store(tmp_path / "keep.sqlite"), idle_timeout=0, hold=0.3)
    controller.settle = 0.3
    tts = FakeTTS()
    task = PipelineTask(Pipeline([Recogniser(), make_aggregator(), controller, tts, OutputTelemetry(controller)]))
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    try:
        await task.queue_frames([VADUserStartedSpeakingFrame(), VADUserStoppedSpeakingFrame(),
                                 InterimTranscriptionFrame("We walk", "t", utc()),
                                 TranscriptionFrame("We walk to the clinic.", "t", utc(), finalized=True)])
        await until(lambda: tts.spoken, timeout=3)
        assert state.answers[0]["text"] == "We walk to the clinic."
    finally:
        await task.cancel()
        await asyncio.wait_for(runner, 5)


def test_real_recognisers_protect_final_words():
    from app.gladia import ProxyAwareGladiaSTTService
    from app.scribe import ContextualScribeSTTService
    from app.turns import KeepsFinalWords
    for service in (ProxyAwareGladiaSTTService, ContextualScribeSTTService):
        assert service.__mro__.index(KeepsFinalWords) == 1


@pytest.mark.asyncio
async def test_listening_sounds_never_crowd_out_the_greeting():
    """The voice provider allows few parallel requests; these are fetched one by one."""
    from app.fillers import SOUNDS, Fillers
    active, peak, asked = 0, 0, 0

    class Response:
        status = 200

        async def __aenter__(self):
            nonlocal active, peak, asked
            active += 1; asked += 1; peak = max(peak, active)
            await asyncio.sleep(0.005)
            return self

        async def __aexit__(self, *_):
            nonlocal active
            active -= 1

        async def read(self):
            return b"\x00\x20" * 6000

    class Http:
        def post(self, *_, **__):
            return Response()
    fillers = Fillers()
    await fillers.load(Http(), "ln", "voice", "eleven_v3", "key")
    assert peak == 1 and asked == len(SOUNDS["ln"]) + len(SOUNDS["fr"])
    assert len(fillers.clips["ln"]) == len(SOUNDS["ln"])


@pytest.mark.asyncio
async def test_a_stuck_hang_up_is_closed_once_the_browser_has_left():
    from bot import run_until_gone
    released = []

    async def release():
        released.append(True)
    gone = asyncio.Event()
    stuck = asyncio.create_task(asyncio.sleep(60))
    waiting = asyncio.create_task(run_until_gone(stuck, gone, release, timeout=0.1))
    await asyncio.sleep(0.2)
    assert not waiting.done()   # a long call is never cut off while the browser is there
    gone.set()
    await asyncio.wait_for(waiting, 2)
    assert stuck.cancelled() and released

    released.clear()   # a normal ending is left alone
    await asyncio.wait_for(run_until_gone(asyncio.create_task(asyncio.sleep(0)), asyncio.Event(), release), 1)
    assert not released


def tone(seconds, level=6000):
    """20 ms microphone frames of steady sound (or silence, at level 0)."""
    import numpy as np
    wave = (level * np.sin(np.arange(320) * 2 * np.pi * 200 / 16000)).astype(np.int16).tobytes()
    return [InputAudioRawFrame(wave, 16000, 1) for _ in range(round(seconds / 0.02))]


@pytest.mark.asyncio
@pytest.mark.parametrize("asked_for,joined", [(0, True), (10, False)])
async def test_agent_stops_for_a_voice_before_any_words_arrive(tmp_path, asked_for, joined):
    """Recognised words take 1-2 s; the agent must not talk over the participant that long.
    Early in a question the reply is taken back, later it is an ordinary interruption."""
    state = Interview(language="en")
    controller = InterviewProcessor(state, Store(tmp_path / "voice.sqlite"), idle_timeout=0, hold=0)
    tts = FakeTTS()
    task = PipelineTask(Pipeline([make_aggregator(), controller, tts, OutputTelemetry(controller)]))
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    try:
        state.start(); state.respond("yes"); state.respond("yes")
        await task.queue_frames([VADUserStartedSpeakingFrame(), TranscriptionFrame("My mother is against them.", "test", utc(), finalized=True),
                                 VADUserStoppedSpeakingFrame()])
        await until(lambda: len(tts.spoken) == 1 and controller.bot_started_at is not None)
        controller.bot_started_at -= asked_for
        before, earlier = tts.interruptions, len(state.interruptions)
        # A listening sound, and the pause the voice detector waits out, do not stop the agent.
        await task.queue_frames([VADUserStartedSpeakingFrame(), *tone(0.4), *tone(0.5, 0), VADUserStoppedSpeakingFrame()])
        await asyncio.sleep(0.3)
        assert tts.interruptions == before
        await task.queue_frames([VADUserStartedSpeakingFrame(), *tone(0.7)])
        await until(lambda: tts.interruptions == before + 1)
        assert len(state.withdrawn) == joined and len(state.interruptions) == earlier + (not joined)
        await task.queue_frames([TranscriptionFrame("Wait, sorry, she decides these things.", "test", utc(), finalized=True),
                                 VADUserStoppedSpeakingFrame()])
        await until(lambda: len(tts.spoken) == 2)
        said = [a["text"] for a in state.answers]
        assert said == (["My mother is against them. Wait, sorry, she decides these things."] if joined else
                        ["My mother is against them.", "Wait, sorry, she decides these things."])
        assert validate(state.record())["passed"]
    finally:
        await task.cancel()
        await asyncio.wait_for(runner, 5)


@pytest.mark.asyncio
async def test_a_voice_without_words_does_not_lose_the_question(tmp_path):
    """A sound that recognition finds no words in: the agent stopped, then asks again."""
    state = Interview(language="en")
    controller = InterviewProcessor(state, Store(tmp_path / "noise.sqlite"), idle_timeout=0, hold=0)
    tts = FakeTTS()
    task = PipelineTask(Pipeline([make_aggregator(), controller, tts, OutputTelemetry(controller)]))
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    try:
        state.start(); state.respond("yes"); state.respond("yes")
        await task.queue_frames([VADUserStartedSpeakingFrame(), TranscriptionFrame("My mother is against them.", "test", utc(), finalized=True),
                                 VADUserStoppedSpeakingFrame()])
        await until(lambda: len(tts.spoken) == 1 and controller.bot_started_at is not None)
        await task.queue_frames([VADUserStartedSpeakingFrame(), *tone(0.7), VADUserStoppedSpeakingFrame()])
        await until(lambda: len(tts.spoken) == 2)
        assert len(state.answers) == 1 and state.status == "active"
    finally:
        await task.cancel()
        await asyncio.wait_for(runner, 5)
