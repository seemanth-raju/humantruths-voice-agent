"""Interview state and the rules no model may override.

This module owns consent, 18+ eligibility, withdrawal, skipping, silence, the time
limit and which research objectives are still open. It always produces a reviewed
fallback prompt on its own. When an LLM interviewer is configured, its proposal for
the next question is checked in `apply_decision` and replaces the fallback only if
it passes.
"""
import os
import time
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from uuid import uuid4

from app.language import (lingala_commands, asks_about_interview, asks_question, statements, adult_answer, command, detect_languages, is_stop, minimal, normalize, wants_to_continue,
                          reply_language, requested_language, themes, yes_no)
from app.protocol import OBJECTIVES, PROMPTS

OPEN = ("unexplored", "exploring")
PRIVATE = ("last_prompt", "last_prompt_key", "pending_llm", "confirming_stop", "idle_checkins")


def utc():
    return datetime.now(timezone.utc).isoformat()


def _setting(name, default):
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def _objectives():
    return {key: {"status": "unexplored", "answers": 0, "closed_by": None, "evidence": []}
            for key in OBJECTIVES}


@dataclass
class Interview:
    id: str = field(default_factory=lambda: str(uuid4()))
    language: str = "en"
    started_at: str = field(default_factory=utc)
    ended_at: str | None = None
    status: str = "active"
    phase: str = "consent"  # consent -> eligibility -> research -> wrapup -> closed
    consent: bool | None = None
    eligible: bool | None = None
    objectives: dict = field(default_factory=_objectives)
    active_objective: str | None = None
    summary: str = ""
    summary_through: int = 0
    transcript: list = field(default_factory=list)
    answers: list = field(default_factory=list)
    analysis: dict | None = None
    latency: list = field(default_factory=list)
    interruptions: list = field(default_factory=list)
    idle_events: list = field(default_factory=list)
    started_language: str | None = None
    language_switches: list = field(default_factory=list)
    time_limit_reached: bool = False
    duration_seconds: float | None = None
    demo_recording: dict | None = None
    max_duration_seconds: int = field(default_factory=lambda: _setting("INTERVIEW_MAX_DURATION_SECONDS", 1800))
    max_probes: int = field(default_factory=lambda: _setting("INTERVIEW_MAX_PROBES_PER_TOPIC", 4))
    # An objective is not "covered" by one sentence: stay with it for a few exchanges.
    min_probes: int = field(default_factory=lambda: _setting("INTERVIEW_MIN_PROBES_PER_TOPIC", 2))
    last_prompt: str = ""
    last_prompt_key: str = "greeting"
    pending_llm: bool = False
    confirming_stop: bool = False
    idle_checkins: int = 0
    withdrawn: list = field(default_factory=list)  # questions the agent began while the participant was not done
    recognition_confidence: float | None = None  # lowest segment confidence in the latest turn
    unclear_turns: int = 0  # in a row
    dropped_segments: list = field(default_factory=list)  # stray recogniser phrases left out of answers
    questions_answered: int = 0  # participant questions answered at the end
    continuations: int = 0  # times the agent yielded and joined a resumed answer
    _agent_index: int | None = field(default=None, repr=False)
    _question_index: int | None = field(default=None, repr=False)
    _undo: tuple | None = field(default=None, repr=False)
    _french_turns: int = field(default=0, repr=False)
    _stop_asks: int = field(default=0, repr=False)
    _revision: int = field(default=0, repr=False)   # goes up when a turn is taken back
    _t0: float = field(default_factory=time.monotonic, repr=False)

    def __post_init__(self):
        if self.language not in PROMPTS:
            raise ValueError("Unsupported interview language; use en, ln or fr")
        self.started_language = self.language
        self.last_prompt = PROMPTS[self.language]["greeting"]

    # ---- prompts and delivery -------------------------------------------------

    def prompt(self, key, *, text=None, source=None, gloss=None, question=True):
        text = text or PROMPTS[self.language][key]
        entry = {"role": "assistant", "text": text, "at": utc(), "delivery": "generated",
                 "language": self.language, "prompt_id": key}
        if source:
            entry["prompt_source"] = source
        if gloss:
            entry["gloss_en"] = gloss
        self.transcript.append(entry)
        self._agent_index = len(self.transcript) - 1
        if question:  # check-ins are spoken but "repeat" still means the real question
            self.last_prompt, self.last_prompt_key = text, key
            self._question_index = self._agent_index
        return text

    def _delivery(self, allowed, new):
        if self._agent_index is not None:
            item = self.transcript[self._agent_index]
            if item["delivery"] in allowed:
                item["delivery"] = new
                return True
        return False

    def speaking(self):
        self._delivery({"generated"}, "started")

    def spoken(self):
        self._delivery({"started"}, "completed")

    def interrupted(self):
        if self._delivery({"started", "generated"}, "interrupted"):
            self.interruptions.append({"at": utc(), "assistant_index": self._agent_index})
            return True
        return False

    def mark_unconfirmed(self):
        self._delivery({"started", "generated"}, "unconfirmed")

    def elapsed(self):
        return time.monotonic() - self._t0

    def finish(self, status):
        self.status = status
        self.phase = "closed"
        self.pending_llm = False
        self.ended_at = utc()
        self.duration_seconds = round(self.elapsed(), 1)

    def start(self):
        self._t0 = time.monotonic()
        return self.prompt("greeting")

    def _close(self, status, key="close"):
        self.finish(status)
        return self.prompt(key)

    def _replay(self):
        """Repeat the last real question, in the current language."""
        previous = self.transcript[self._question_index] if self._question_index is not None else {}
        if previous.get("prompt_source") == "llm":
            if previous.get("language") == self.language:
                return self.prompt(previous["prompt_id"], text=previous["text"], source="llm",
                                   gloss=previous.get("gloss_en"))
            # Language changed under a generated question: fall back to the reviewed
            # opening for this objective and let the interviewer re-ask in the new language.
            self._undo = (deepcopy(self.objectives), self.active_objective, self.phase)
            self.pending_llm = True
            return self.prompt(self.active_objective)
        return self.prompt(self.last_prompt_key)

    # ---- silence ----------------------------------------------------------------

    def idle(self):
        """Called when the participant has said nothing for the idle timeout."""
        if self.status != "active":
            return None
        self.idle_checkins += 1
        limit = _setting("INTERVIEW_MAX_IDLE_CHECKINS", 2)
        self.idle_events.append({"at": utc(), "phase": self.phase, "checkin": self.idle_checkins})
        if self.idle_checkins > limit:
            return self._close("no_response")
        # At a gate, re-ask the gate itself so a "yes" can only mean one thing.
        if self.phase == "consent":
            return self.prompt("consent_clarify")
        if self.phase == "eligibility":
            return self.prompt("age_clarify")
        return self.prompt("idle_checkin" if self.idle_checkins == 1 else "idle_offer", question=False)

    # ---- participant turns --------------------------------------------------------

    def respond(self, text, observed_languages=()):
        text = text.strip()
        if not text or self.status != "active":
            return None
        self.pending_llm = False
        self.idle_checkins = 0
        detected, _ = detect_languages(text, observed_languages)
        # The English regression interviewer is deliberately monolingual.
        next_language, reason = (("en", None) if self.started_language == "en"
                                 else reply_language(self.language, text, observed_languages))
        # Speech recognisers often label Lingala as French and spell it like French, so
        # one French-looking turn is weak evidence. Follow a participant into French only
        # when they ask, or after two clearly French turns in a row.
        if reason == "french_turn":
            self._french_turns += 1
            if self._french_turns < 2:
                next_language, reason = self.language, None
        else:
            self._french_turns = 0
        if next_language != self.language:
            self.language_switches.append({"at": utc(), "from": self.language, "to": next_language,
                                           "reason": reason, "phase": self.phase})
            self.language = next_language
        # Only store participant speech after both gates. Gate answers are redacted.
        user_index = None
        if self.consent is True and self.eligible is True:
            user_index = len(self.transcript)
            self.transcript.append({"role": "user", "text": text, "at": utc(), "languages": detected,
                                    "recognition_confidence": self.recognition_confidence,
                                    "provider_languages": sorted(set(observed_languages))})
        said = lingala_commands(text) if self.language == "ln" else text
        action = command(said)
        # Withdrawal comes before everything else, in every phase.
        if action == "stop":
            return self._close("withdrawn")
        if self.confirming_stop:
            return self._stop_answer(said, action)
        # Not clearly a withdrawal ("Stop, I'm tired", "Bye"): the participant decides.
        if action == "stop_maybe" or action == "farewell" and self.phase == "research":
            self.confirming_stop, self._stop_asks = True, 0
            return self.prompt("stop_confirm", question=False)
        if action == "farewell" and self.phase != "wrapup":
            return self._close("withdrawn")
        # The time limit holds in every phase, not only when an answer is recorded.
        late = self.elapsed() - self.max_duration_seconds
        if late >= _setting("INTERVIEW_HARD_LIMIT_GRACE_SECONDS", 120):
            self.time_limit_reached = True
            return self._close("completed" if self.phase in {"research", "wrapup"} else "no_response")
        if requested_language(text) or action == "repeat":
            if late >= 0 and self.phase == "research":
                self.time_limit_reached = True
                return self._wrapup()
            return self._replay()
        if self.phase == "consent":
            self.consent = yes_no(said)
            if self.consent is None:
                return self.prompt("consent_clarify")
            self.transcript.append({"role": "user", "text": "[consent: yes]" if self.consent else "[consent: no]", "at": utc()})
            if not self.consent:
                return self._close("consent_declined", "declined")
            self.phase = "eligibility"
            return self.prompt("age")
        if self.phase == "eligibility":
            self.eligible = adult_answer(said)
            if self.eligible is None:
                return self.prompt("age_clarify")
            self.transcript.append({"role": "user", "text": "[18+: yes]" if self.eligible else "[18+: no]", "at": utc()})
            if not self.eligible:
                return self._close("ineligible", "ineligible")
            self.phase = "research"
            return self._advance()
        if self.phase == "wrapup":
            # Their question deserves an answer before any goodbye (bounded, so it always ends).
            if asks_question(text) and self.questions_answered < 4:
                self.questions_answered += 1
                if len(statements(text).split()) >= 4:
                    self._answer("closing", "answer", text, user_index, detected)
                return self.prompt("about_interview" if asks_about_interview(text) else "cannot_answer")
            if yes_no(said) is True and minimal(said) and self.last_prompt_key != "clarify_answer":
                return self.prompt("clarify_answer")
            # "No, that's all" is not research data; "No... but the clinic is far" is.
            short_no = yes_no(said) is False and len(normalize(text).split()) <= 4
            if action != "skip" and not minimal(said) and not short_no:
                self._answer("closing", "answer", text, user_index, detected)
            return self._close("completed")
        return self._research(text, action, user_index, detected)

    def _stop_answer(self, said, action):
        """Their reply to "Would you like to stop?". Research resumes only on a clear
        "no" or "continue"; anything unclear is asked once more, then the call ends."""
        verdict = yes_no(said)
        if wants_to_continue(said) or verdict is False and action is None:
            self.confirming_stop = False
            return self._replay()
        if verdict is True or action in {"farewell", "stop_maybe"}:
            return self._close("withdrawn")
        self._stop_asks += 1
        if self._stop_asks >= 2:
            return self._close("withdrawn")
        return self.prompt("stop_clarify", question=False)

    def _answer(self, objective, kind, text, index, languages):
        self.answers.append({"objective": objective, "kind": kind, "text": text,
                             "themes": themes(text) if text else [], "evidence_index": index,
                             "languages": languages})

    def _research(self, text, action, user_index, detected):
        key = self.active_objective
        state = self.objectives[key]
        if action == "skip":
            state["status"], state["closed_by"] = "skipped", "participant"
            self._answer(key, "skipped", None, user_index, detected)
        else:
            self._answer(key, "answer" if state["answers"] == 0 else "followup", text, user_index, detected)
            state["answers"] += 1
            if state["answers"] >= self.max_probes:   # the limit counts answers on this objective
                state["status"], state["closed_by"] = "covered", "probe_limit"
        if self.elapsed() >= self.max_duration_seconds:
            self.time_limit_reached = True
            return self._wrapup()
        if action == "skip":
            # Their word is final: no model is consulted, so none can reopen the topic.
            self._undo = None
            return self._advance()
        # Everything below is the fallback; the LLM interviewer may replace it.
        self._undo = (deepcopy(self.objectives), key, self.phase)
        self.pending_llm = True
        if state["status"] == "exploring":
            if state["answers"] < 2 and not minimal(text):
                return self.prompt("probe_general")
            if minimal(text) and self.last_prompt_key != "clarify_answer":
                return self.prompt("clarify_answer")
            state["status"], state["closed_by"] = "covered", "fallback"
        reply = self._advance()
        # Closing is only the fallback here: the interviewer may have more to ask on the
        # last objective, until its probe limit.
        # The same holds when this objective reached its limit but others were only touched on.
        if self.phase == "wrapup" and (state["answers"] < self.max_probes
                                       or any(v["status"] in OPEN for v in self._undo[0].values())):
            self.pending_llm = True
        return reply

    def _advance(self):
        # Unexplored first, then any the conversation left before it was answered.
        # An objective that already has answers is closed rather than re-opened with
        # its opening question: asking that again sounds like a form.
        for wanted in OPEN:
            for key, state in self.objectives.items():
                if state["status"] != wanted or key == self.active_objective:
                    continue
                if state["answers"]:
                    state["status"], state["closed_by"] = "covered", "fallback"
                    continue
                state["status"] = "exploring"
                self.active_objective = key
                return self.prompt(key)
        return self._wrapup()

    def _wrapup(self):
        self.phase = "wrapup"
        self.pending_llm = False
        return self.prompt(self._wrapup_key())

    def _wrapup_key(self):
        """If they already heard the closing question begin, do not recite it again."""
        heard = {PROMPTS[self.language]["wrapup"], PROMPTS[self.language]["wrapup_again"]}
        return "wrapup_again" if any(w["text"] in heard for w in self.withdrawn) else "wrapup"

    # ---- LLM proposals --------------------------------------------------------------

    def find_quote(self, quote, index=None):
        """Transcript index of the participant turn containing this verbatim excerpt."""
        needle = normalize(quote or "")
        if len(needle.split()) < 2:
            return None
        # Only turns recorded as answers can be evidence: not a skip, a stop request, a
        # "repeat that" or a turn the interviewer could not understand.
        answered = {a["evidence_index"] for a in self.answers if a["kind"] not in {"skipped", "unclear"}}
        candidates = [index] if index is not None else range(len(self.transcript) - 1, -1, -1)
        for i in candidates:
            if not isinstance(i, int) or i not in answered or not 0 <= i < len(self.transcript):
                continue
            item = self.transcript[i]
            # Whole words only: "trust doctors" is not a quote from "I distrust doctors".
            if (item["role"] == "user" and not item["text"].startswith("[")
                    and f" {needle} " in f" {normalize(item['text'])} "):
                return i
        return None

    def _rewrite(self, index, key, text, source, gloss=None):
        entry = self.transcript[index]
        entry.update(text=text, prompt_id=key, prompt_source=source, language=self.language)
        entry.pop("gloss_en", None)
        if gloss:
            entry["gloss_en"] = gloss
        self.last_prompt, self.last_prompt_key = text, key

    def apply_decision(self, decision, assistant_index):
        """Accept or reject the interviewer model's proposal for this turn.

        Raises ValueError to keep the reviewed fallback. Coverage is accepted only with a
        verbatim participant quote, and the interview cannot continue past the objectives
        or the limits this class enforces.
        """
        if not self.pending_llm or self._undo is None:
            raise ValueError("no proposal is expected for this turn")
        objectives, active, _ = deepcopy(self._undo)
        if decision.intent == "stop":
            # A model may notice a withdrawal the phrase list missed, but it may not
            # end the interview by itself: ask, and let the participant decide.
            self.objectives, self.active_objective, self.phase = objectives, active, "research"
            self.confirming_stop = True
            self.pending_llm = False
            self._rewrite(assistant_index, "stop_confirm", PROMPTS[self.language]["stop_confirm"], "policy")
            return {"intent": "stop", "covered": [], "rejected_evidence": 0}
        if decision.intent == "skip" and objectives[active]["status"] in OPEN:
            objectives[active]["status"], objectives[active]["closed_by"] = "skipped", "participant"
        target = decision.next_objective
        if decision.intent == "unclear" and objectives[active]["status"] == "skipped":
            raise ValueError("the participant skipped this objective")
        if decision.intent == "unclear" and self.unclear_turns < 2:
            # Not an answer: nothing is covered, and the question is still open.
            self.unclear_turns += 1
            objectives[active]["answers"] = max(0, objectives[active]["answers"] - 1)
            objectives[active]["status"], objectives[active]["closed_by"] = "exploring", None
            if self.answers:
                self.answers[-1]["kind"] = "unclear"
            self.objectives, self.active_objective, self.phase = objectives, active, "research"
            self.pending_llm = False
            self._rewrite(assistant_index, f"llm:{active}", decision.utterance, "llm", decision.utterance_en)
            return {"intent": "unclear", "covered": [], "rejected_evidence": 0}
        self.unclear_turns = 0
        accepted, rejected, shallow = [], 0, 0
        for item in decision.covered:
            key = item["objective"]
            if key not in objectives or objectives[key]["status"] not in OPEN:
                continue
            index = self.find_quote(item["evidence"])
            if index is None:
                rejected += 1
                continue
            objectives[key]["evidence"].append({"transcript_index": index, "quote": item["evidence"]})
            if objectives[key]["answers"] < self.min_probes and not self._short_on_time():
                shallow += 1   # evidence kept, but one remark is not a conversation
                continue
            if key != target:  # still asking about it means it is not finished
                objectives[key]["status"], objectives[key]["closed_by"] = "covered", "llm"
                accepted.append(key)
        remaining = [k for k, v in objectives.items() if v["status"] in OPEN]
        # The target itself was evidenced as covered and nothing else is open: finish.
        if (remaining == [target] and objectives[target]["evidence"]
                and (objectives[target]["answers"] >= self.min_probes or self._short_on_time())
                and any(c["objective"] == target for c in decision.covered)):
            objectives[target]["status"], objectives[target]["closed_by"] = "covered", "llm"
            accepted.append(target)
            remaining = []
        result = {"intent": decision.intent, "covered": accepted, "rejected_evidence": rejected,
                  "kept_open": shallow}
        if not remaining:
            self.objectives, self.phase = objectives, "wrapup"
            self.pending_llm = False
            key = self._wrapup_key()
            self._rewrite(assistant_index, key, PROMPTS[self.language][key], "policy")
            return result
        if target not in remaining:
            raise ValueError("proposed objective is closed")
        asked = {normalize(t["text"]) for i, t in enumerate(self.transcript)
                 if t["role"] == "assistant" and i != assistant_index}
        if normalize(decision.utterance) in asked:
            raise ValueError("question was already asked")
        objectives[target]["status"] = "exploring"
        self.objectives, self.active_objective, self.phase = objectives, target, "research"
        self.pending_llm = False
        self._rewrite(assistant_index, f"llm:{target}", decision.utterance, "llm", decision.utterance_en)
        return result

    def _short_on_time(self):
        return self.max_duration_seconds - self.elapsed() < 120

    # ---- yielding the floor ----------------------------------------------------

    _KEEP = ("latency", "interruptions", "idle_events", "continuations", "withdrawn", "dropped_segments", "_revision")

    def snapshot(self):
        """State before a participant turn, so the turn can be taken back."""
        return {k: deepcopy(v) for k, v in self.__dict__.items() if k not in self._KEEP}

    def restore(self, snapshot):
        """The participant was not finished: forget the reply to the partial answer."""
        self.__dict__.update(deepcopy(snapshot))
        self.continuations += 1
        self._revision += 1   # background work started for the forgotten turn is now stale

    def record(self):
        data = asdict(self)
        for key in [k for k in data if k.startswith("_") or k in PRIVATE]:
            data.pop(key)
        data["schema_version"] = "3.0"
        data["study_id"] = "vaccine-perceptions"
        data["themes"] = sorted({t for a in self.answers for t in a["themes"]})
        return data
