"""Pipecat turns -> interview state -> speech, with server-side timing."""
import asyncio
import os
import time

from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, EndTaskFrame, FilterEnableFrame, Frame, InterruptionFrame,
    InputAudioRawFrame, LLMContextFrame, OutputAudioRawFrame, MetricsFrame, TTSAudioRawFrame, TTSSpeakFrame, TTSUpdateSettingsFrame, TranscriptionFrame,
    VADUserStoppedSpeakingFrame, VADUserStartedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMUserAggregator, LLMUserAggregatorParams,
)
from pipecat.turns.user_turn_strategies import UserTurnStrategies
from pipecat.turns.user_stop import SpeechTimeoutUserTurnStopStrategy
from pipecat.turns.user_start import VADUserTurnStartStrategy

from pipecat.services.settings import TTSSettings
from pipecat.transcriptions.language import Language

from app.interview import utc
from app.turns import BargeInStrategy, ConfidentSmartTurn
from app.interviewer import analyze_interview, interview_turn, refresh_summary
from app.language import command, language_code, minimal, likely_echo_or_noise, without_hums, stray_segment, strip_leading_noise, to_latin, unfinished


def make_aggregator(vad=None, *, user_speech_timeout=0.4, interrupt_min_words=None, smart_turn=False):
    # While the bot is talking, a barge-in needs a few real words, so a cough, a
    # "thank you" hallucinated from noise, or the bot's own echo does not cut it off.
    words = int(os.getenv("INTERRUPT_MIN_WORDS", "3")) if interrupt_min_words is None else interrupt_min_words
    voice = float(os.getenv("INTERRUPT_SPEECH_SECONDS", "0.6"))   # 0 waits for words only
    start = [BargeInStrategy(min_words=words, speech_seconds=voice)] if words > 1 else [VADUserTurnStartStrategy()]
    if smart_turn:
        # A turn-detection model listens to how the last words sounded: a finished
        # sentence ends the turn promptly, a trailing "and..." or "um" keeps the floor
        # with the participant for up to SMART_TURN_MAX_SILENCE seconds of thinking.
        from pipecat.audio.turn.smart_turn.base_smart_turn import SmartTurnParams
        from pipecat.turns.user_stop import TurnAnalyzerUserTurnStopStrategy
        analyzer = ConfidentSmartTurn(
            threshold=float(os.getenv("SMART_TURN_THRESHOLD", "0.85")),
            params=SmartTurnParams(stop_secs=float(os.getenv("SMART_TURN_MAX_SILENCE", "2.5"))))
        stop = [TurnAnalyzerUserTurnStopStrategy(turn_analyzer=analyzer)]
    else:
        analyzer = None
        stop = [SpeechTimeoutUserTurnStopStrategy(user_speech_timeout=user_speech_timeout)]
    aggregator = LLMUserAggregator(LLMContext(), params=LLMUserAggregatorParams(
        vad_analyzer=vad, user_turn_strategies=UserTurnStrategies(start=start, stop=stop),
        # Safety net for a short last phrase whose text arrives after the pause was judged.
        # Pipecat's default of 5 s left the participant in silence; ending early is harmless
        # here, because anything said later joins the same answer.
        user_turn_stop_timeout=float(os.getenv("TURN_FALLBACK_SECONDS", "1.0"))))
    aggregator.turn_analyzer = analyzer
    return aggregator


def voice_detector():
    """Each pause this long sends the words so far to be finalised. Pipecat's 0.2 s cut
    sentences into fragments: the recogniser lost phrases and invented "Mm-hmm" between them."""
    from pipecat.audio.vad.silero import SileroVADAnalyzer
    from pipecat.audio.vad.vad_analyzer import VADParams
    return SileroVADAnalyzer(params=VADParams(
        start_secs=float(os.getenv("VAD_START_SECONDS", "0.1")),   # 0.2 missed a bare "Ee"
        stop_secs=float(os.getenv("VAD_PAUSE_SECONDS", "0.5"))))


def smart_turn_enabled():
    return os.getenv("SMART_TURN", "1") == "1"


class AudioInputDiagnostic(FrameProcessor):
    """Confirm the microphone stream reaches the pipeline without logging audio."""
    def __init__(self):
        super().__init__()
        self.received = False

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if direction == FrameDirection.DOWNSTREAM and isinstance(frame, InputAudioRawFrame) and not self.received:
            self.received = True
            print(f"Microphone audio received ({frame.sample_rate} Hz).", flush=True)
        await self.push_frame(frame, direction)


class LanguageEvidence(FrameProcessor):
    """Collect provider language labels from final STT segments per committed turn."""
    def __init__(self):
        super().__init__()
        self.labels = set()
        self.confidences = []
        self.session = None   # set by the interview processor

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if direction == FrameDirection.DOWNSTREAM and isinstance(frame, TranscriptionFrame):
            frame.text = to_latin(frame.text)
            session = self.session
            if session is not None and session.phase == "research" and stray_segment(frame.text, session.language):
                # Left out of the answer but kept in the record, so nothing vanishes silently.
                try:
                    confidence = round(float(frame.result["data"]["utterance"]["confidence"]), 3)
                except (KeyError, TypeError, ValueError):
                    confidence = None
                session.dropped_segments.append({"at": utc(), "text": frame.text.strip(), "confidence": confidence})
                print(f"Stray phrase left out (confidence={confidence}).", flush=True)
                return
            code = language_code(frame.language)
            print(f"STT final transcript received (language={code or 'unknown'}).", flush=True)
            if code:
                self.labels.add(code)
            try:
                self.confidences.append(float(frame.result["data"]["utterance"]["confidence"]))
            except (KeyError, TypeError, ValueError):
                pass
        await self.push_frame(frame, direction)

    def consume(self):
        labels = sorted(self.labels)
        self.labels.clear()
        return labels


class InterviewProcessor(FrameProcessor):
    def __init__(self, interview, store, evidence=None, interviewer=None, idle_timeout=None, fillers=None, hold=None):
        super().__init__()
        self.session = interview
        self.store = store
        self.vad_end = None
        self.vad_end_for_turn = None
        self.turn_started = None
        self.seen_messages = 0
        self.evidence = evidence
        if evidence is not None:
            evidence.session = interview
        self.interviewer = interviewer
        self.pending = None
        self.idle_timeout = (float(os.getenv("INTERVIEW_IDLE_TIMEOUT_SECONDS", "8"))
                             if idle_timeout is None else idle_timeout)
        self._idle_task = None
        self._background = set()
        self.hung_up = False
        self.hold_seconds = float(os.getenv("UNFINISHED_ANSWER_SECONDS", "2.5")) if hold is None else hold
        self._held_text, self._held_labels, self._hold_task = "", set(), None
        # The next question is prepared silently and spoken only after this much quiet.
        self.settle = float(os.getenv("END_OF_ANSWER_SECONDS", "1.4")) if self.hold_seconds > 0 else 0.0
        self.turn_analyzer = None   # set to the aggregator's, when Smart Turn is on
        self._quiet_needed = 0.0
        self.user_speaking = False
        self.quiet_since = 0.0
        self._confidences = []
        self._reply_sent = False
        self.voice_lock = None   # speaker-isolation filter waiting to be switched on
        self.yield_window = float(os.getenv("YIELD_WINDOW_SECONDS", "2.5"))
        self._turn_task = None
        self._patience = 0.0
        self._last_turn = None      # (snapshot, text, labels, assistant_index) of the reply in progress
        self.bot_started_at = None
        self.speech_started_at = 0.0
        self.fillers = fillers
        self.ignored = 0
        self.bot_speaking = False
        self.bot_stopped_at = 0.0
        self.overlapped = False

    # ---- silence: only counted while we are waiting for the participant ----

    def _disarm(self):
        task, self._idle_task = self._idle_task, None
        if task and not task.done() and task is not asyncio.current_task():
            task.cancel()

    def _arm(self, extra=0.0):
        self._disarm()
        if self.idle_timeout > 0 and self.session.status == "active":
            self._idle_task = asyncio.create_task(self._idle(self.idle_timeout + extra))

    async def _idle(self, delay):
        await asyncio.sleep(delay)
        reply = self.session.idle()
        self.store.save(self.session)
        if reply:
            print(f"Participant silent; check-in {self.session.idle_checkins}.", flush=True)
            await self.push_frame(TTSSpeakFrame(reply), FrameDirection.DOWNSTREAM)

    # ---- work that must never delay speech ----

    def _later(self, coroutine):
        task = asyncio.create_task(coroutine)
        self._background.add(task)
        task.add_done_callback(self._finished)

    def _finished(self, task):
        self._background.discard(task)
        if not task.cancelled() and task.exception() is not None:
            print(f"Background work failed: {type(task.exception()).__name__}", flush=True)

    async def _after_turn(self):
        if self.session.status == "completed":
            await analyze_interview(self.session, self.interviewer)
        elif not await refresh_summary(self.session, self.interviewer):
            return
        self.store.save(self.session)

    async def drain(self, timeout=75):
        """Let a pending summary or the final analysis finish before the record is closed."""
        self._disarm()
        if self._turn_task and not self._turn_task.done():
            await asyncio.wait([self._turn_task], timeout=10)
        if self._background:
            _, late = await asyncio.wait(list(self._background), timeout=timeout)
            for task in late:   # nothing may write to the record after it is closed
                task.cancel()
            await asyncio.gather(*late, return_exceptions=True)

    async def cleanup(self):
        self._disarm()
        self._unhold()
        if self._turn_task and not self._turn_task.done():
            self._turn_task.cancel()
        await super().cleanup()

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if direction == FrameDirection.UPSTREAM:
            if isinstance(frame, BotStoppedSpeakingFrame):
                if self.session.status != "active" and not self.hung_up:
                    # The closing words have been spoken: end the call like a person would.
                    self.hung_up = True
                    print(f"Interview {self.session.status}; ending the call.", flush=True)
                    await self.push_frame(frame, direction)
                    await self.push_frame(EndTaskFrame(), FrameDirection.UPSTREAM)
                    return
                self.bot_speaking = False
                self.bot_stopped_at = time.monotonic()
                self._arm()
            elif isinstance(frame, BotStartedSpeakingFrame):
                self.bot_speaking = True
                if self.bot_started_at is None:
                    self.bot_started_at = time.monotonic()
                self._disarm()
        if direction == FrameDirection.DOWNSTREAM:
            if isinstance(frame, VADUserStartedSpeakingFrame):
                print("User speech detected.", flush=True)
                self.overlapped = self.bot_speaking or time.monotonic() - self.bot_stopped_at < 0.5
                self.speech_started_at = time.monotonic()
                self.user_speaking = True
                if self.voice_lock is not None and self.session.phase == "research" and not self.overlapped:
                    lock, self.voice_lock = self.voice_lock, None
                    await lock.process_frame(FilterEnableFrame(enable=True))
                    print("Voice isolation on: learning the participant's voice.", flush=True)
                if self._reply_sent and self.bot_started_at is None and self._yield_floor():
                    # The reply is being synthesised but nothing was heard yet: drop it.
                    await self.push_frame(InterruptionFrame(), FrameDirection.DOWNSTREAM)
                self.vad_end = None
                self._disarm()
                self._unhold()   # they are still talking: keep what was held and listen
            elif isinstance(frame, VADUserStoppedSpeakingFrame):
                # Date the end of speech as if after 0.2 s of quiet, whatever pause the voice
                # detector waits for, so waiting longer shows up in the reported latency.
                self.vad_end = self.quiet_since = time.monotonic() - max(0.0, frame.stop_secs - 0.2)
                self.user_speaking = False
                # If no transcript follows (a cough, a noise), silence handling resumes.
                self._arm(extra=6.0)
                if self._held_text and self._hold_task is None:
                    self._hold_task = asyncio.create_task(self._release(1.5))
            elif isinstance(frame, InterruptionFrame) and self._yield_floor():
                pass
            elif isinstance(frame, InterruptionFrame):
                interrupted = self.session.interrupted()
                if interrupted and self.pending is not None:
                    self.pending["interrupted"] = True
                    self.pending = None
                self.store.save(self.session)
            elif isinstance(frame, LLMContextFrame):
                messages = frame.context.get_messages()
                if len(messages) <= self.seen_messages:
                    return
                # Every user message since the last one handled, in case an interruption
                # discarded the frame that carried an earlier piece.
                pieces = [m["content"] for m in messages[self.seen_messages:] if m.get("role") == "user"]
                self.seen_messages = len(messages)
                if not pieces:
                    return
                message = {"role": "user", "content": " ".join(pieces)}
                last_said = next((e["text"] for e in reversed(self.session.transcript)
                                  if e["role"] == "assistant"), "")
                if not self._held_text and likely_echo_or_noise(
                        message["content"], last_said, closing=self.session.phase == "wrapup",
                        overlapped=self.overlapped):
                    self.ignored += 1
                    print("Ignored a transcript that looks like echo or noise.", flush=True)
                    if self.evidence:
                        self.evidence.consume()
                    self._arm()
                    return
                if self._turn_task and not self._turn_task.done():
                    self._yield_floor()   # one reply at a time: join with the answer being prepared
                self._disarm()
                self._unhold()
                fresh = not self._held_text
                # Anything said after a pause joins what was held: one answer, not two.
                self._held_text = f"{self._held_text} {strip_leading_noise(message['content'])}".strip()
                self._held_labels.update(self.evidence.consume() if self.evidence else ())
                if self.evidence:
                    if fresh:
                        self._confidences = []
                    self._confidences += self.evidence.confidences
                    self.evidence.confidences = []
                    self.session.recognition_confidence = (round(min(self._confidences), 2)
                                                           if self._confidences else None)
                self._start_turn()
                return
        await self.push_frame(frame, direction)

    def _start_turn(self):
        # Never inline: frames (a resumed sentence, an interruption) must keep flowing
        # while the next question is being prepared.
        self._turn_task = asyncio.create_task(self._take_turn())

    def _yield_floor(self):
        """The participant carried on talking just as the reply began: they had only
        paused. Take the reply back and keep their words to join with what comes next."""
        turn = self._last_turn
        if turn is None or self.yield_window <= 0:
            return False
        snapshot, text, labels, index = turn
        audible = self.bot_started_at is not None
        if audible and self.session.status != "active":
            return False  # the goodbye is already being heard; do not say it twice
        transcript = self.session.transcript
        if len(transcript) != index + 1 or transcript[index]["delivery"] not in {"generated", "started"}:
            return False
        if self.bot_started_at is not None and self.speech_started_at - self.bot_started_at > self.yield_window:
            return False  # they heard enough of the question: this is an answer or a real barge-in
        task, self._turn_task = self._turn_task, None
        if task and not task.done() and task is not asyncio.current_task():
            task.cancel()
        said = transcript[index]["text"]
        self.session.restore(snapshot)
        if audible:   # kept in the record: the participant did hear the agent cut in
            self.session.withdrawn.append({"at": utc(), "assistant_index": index, "text": said})
        self._held_text = f"{text} {self._held_text}".strip()
        self._held_labels.update(labels)
        self._last_turn, self.pending = None, None
        self._reply_sent = False
        self._patience = max(self.hold_seconds, 1.5) if audible and self.hold_seconds > 0 else 0.0
        if not self.user_speaking:   # safety net if no further transcript follows
            self._unhold()
            self._hold_task = asyncio.create_task(self._release(1.5))
        self.session.latency[:] = [e for e in self.session.latency
                                   if not (e.get("kind") == "turn" and e.get("assistant_index") == index
                                           and e.get("turn_to_first_audio_ms") is None)]
        self.store.save(self.session)
        print("Participant carried on; " + ("agent had started speaking, reply withdrawn."
                                            if audible else "answer joined before the agent spoke."), flush=True)
        return True

    # ---- giving the participant room to finish a thought ----

    def _unhold(self):
        task, self._hold_task = self._hold_task, None
        if task and not task.done() and task is not asyncio.current_task():
            task.cancel()

    def _quiet_for(self, text):
        """Seconds of quiet before replying: short when they sound finished, longer when not."""
        if self.hold_seconds <= 0 or self.session.confirming_stop or command(text):
            return self.settle
        # Having just spoken over them once, give this answer extra room.
        patience, self._patience = self._patience, 0.0
        sounds_finished = self.turn_analyzer is None or self.turn_analyzer.finished is not False
        brief = self.session.phase == "research" and minimal(text)
        if self.session.phase in {"consent", "eligibility"}:
            return self.settle
        if patience or brief or unfinished(text) or not sounds_finished:
            return max(self.hold_seconds, self.settle)
        return self.settle

    async def _release(self, delay):
        await asyncio.sleep(delay)
        self._hold_task = None
        self._start_turn()

    async def _floor_free(self):
        while self.user_speaking or time.monotonic() - self.quiet_since < self._quiet_needed:
            await asyncio.sleep(0.03)

    async def _take_turn(self):
        direction = FrameDirection.DOWNSTREAM
        text, labels = self._held_text, sorted(self._held_labels)
        self._held_text = ""
        self._held_labels.clear()
        if not text:
            return
        start = time.monotonic()
        previous_language = self.session.language
        # Taken in every phase: "Yes." ... "I'm eighteen." is one answer to the age question.
        snapshot = self.session.snapshot()
        self._quiet_needed = self._quiet_for(text) if snapshot else 0.0
        cleaned = without_hums(text)
        if cleaned != text:
            self.session.dropped_segments.append({"at": utc(), "text": "Mm-hmm", "confidence": None,
                                                  "reason": "hum_inside_answer"})
            text = cleaned
        reply = self.session.respond(text, labels)
        if not reply:
            return
        self.bot_started_at = None
        self._reply_sent = False
        self._last_turn = ((snapshot, text, labels, len(self.session.transcript) - 1)
                           if snapshot and self.session.status in {"active", "completed"} else None)
        self.pending = {
            "at": utc(),
            "kind": "turn",
            "assistant_index": len(self.session.transcript) - 1,
            "vad_stop_to_turn_ms": round((start - self.vad_end) * 1000, 2) if self.vad_end is not None else None,
            "policy_ms": round((time.monotonic() - start) * 1000, 2),
            "turn_to_first_audio_ms": None,
            "vad_stop_to_first_audio_ms": None,
            "interrupted": False,
            "quiet_required_s": self._quiet_needed,
        }
        self.turn_started = start
        self.session.latency.append(self.pending)
        self.vad_end_for_turn = self.vad_end
        self.vad_end = None
        self.store.save(self.session)
        assistant_index = len(self.session.transcript) - 1
        pending = self.pending
        # The only model call on the speech path. It runs while the agent stays silent, so
        # anything said meanwhile joins the answer instead of being talked over.
        thinking = asyncio.create_task(interview_turn(self.session, self.interviewer, assistant_index))
        try:
            if snapshot:
                await self._floor_free()
            if self.quiet_since and time.monotonic() - self.quiet_since < 10:
                self.vad_end_for_turn = self.quiet_since
            # A listening sound only once they have clearly finished and we are still thinking.
            clip = (self.fillers.pick(self.session.language)
                    if self.fillers and self.interviewer is not None and not thinking.done()
                    and self.session.pending_llm else None)
            if clip:
                pending["filler"] = clip[0]
                pending["vad_stop_to_filler_ms"] = (round((time.monotonic() - self.vad_end_for_turn) * 1000, 2)
                                                    if self.vad_end_for_turn is not None else None)
                await self.push_frame(OutputAudioRawFrame(audio=clip[1], sample_rate=24000, num_channels=1),
                                      direction)
            llm = await thinking
            if snapshot:
                await self._floor_free()
        finally:
            if not thinking.done():
                thinking.cancel()
        if llm is not None:
            pending["llm"] = llm
            self.store.save(self.session)
        if (len(self.session.transcript) <= assistant_index
                or self.session.transcript[assistant_index]["delivery"] != "generated"):
            return
        reply = self.session.transcript[assistant_index]["text"]
        if self.session.language != previous_language:
            await self.push_frame(TTSUpdateSettingsFrame(delta=TTSSettings(
                language=Language(self.session.language))), direction)
        self._reply_sent = True
        await self.push_frame(TTSSpeakFrame(reply), direction)
        if self.interviewer is not None:
            self._later(self._after_turn())


class OutputTelemetry(FrameProcessor):
    def __init__(self, controller):
        super().__init__()
        self.controller = controller

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        c = self.controller
        changed = False
        if direction == FrameDirection.DOWNSTREAM and isinstance(frame, TTSAudioRawFrame):
            if c.pending is not None and c.pending["turn_to_first_audio_ms"] is None:
                now = time.monotonic()
                c.pending["turn_to_first_audio_ms"] = round((now - c.turn_started) * 1000, 2)
                if c.vad_end_for_turn is not None:
                    c.pending["vad_stop_to_first_audio_ms"] = round((now - c.vad_end_for_turn) * 1000, 2)
                changed = True
        elif isinstance(frame, BotStartedSpeakingFrame) and direction == FrameDirection.UPSTREAM:
            print("Bot audio playback started.", flush=True)
            c.session.speaking()
            changed = True
        elif isinstance(frame, BotStoppedSpeakingFrame) and direction == FrameDirection.UPSTREAM:
            c.session.spoken()
            c.pending = None
            changed = True
        elif direction == FrameDirection.DOWNSTREAM and isinstance(frame, MetricsFrame):
            for metric in frame.data:
                if type(metric).__name__ in {"TTFBMetricsData", "ProcessingMetricsData"}:
                    c.session.latency.append({"at": utc(), "kind": "provider",
                                              "metric": type(metric).__name__,
                                              "processor": metric.processor,
                                              "model": metric.model,
                                              "value_ms": round(metric.value * 1000, 2)})
                    changed = True
        if changed:
            c.store.save(c.session)
        await self.push_frame(frame, direction)
