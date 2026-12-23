"""The LLM interviewer proposes; the interview policy decides. No network."""
import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.interview import Interview
from app.interviewer import (Decision, GroqInterviewer, analyze_interview, build_interviewer,
                             refresh_summary, step, turn_payload, validate_decision)
from app.validation import validate_record


class FakeLLM:
    provider = "test"
    model = "fake"

    def __init__(self, *decisions, fail=False):
        self.decisions = list(decisions)
        self.payloads = []
        self.fail = fail

    async def next_turn(self, payload):
        self.payloads.append(payload)
        if self.fail:
            raise TimeoutError()
        return self.decisions.pop(0)


def decision(utterance="What happened then?", objective="perceptions", covered=(), intent="answer"):
    return Decision(intent, utterance, utterance, [{"objective": k, "evidence": e} for k, e in covered], objective)


def research(min_probes=0):
    i = Interview(min_probes=min_probes)
    i.start()
    i.respond("yes")
    i.respond("yes")
    return i


@pytest.mark.asyncio
async def test_no_model_before_both_gates():
    llm = FakeLLM()
    i = Interview()
    i.start()
    await step(i, llm, "I'm not sure")
    await step(i, llm, "yes")
    await step(i, llm, "seventeen")
    assert llm.payloads == [] and i.status == "ineligible" and not i.answers


@pytest.mark.asyncio
async def test_follow_the_thread_and_cover_with_verbatim_evidence():
    i = research()
    llm = FakeLLM(decision("How does your wife's view affect decisions you make together?", "trust",
                           [("perceptions", "I don't really have a problem with them")]))
    reply, meta = await step(i, llm, "I don't really have a problem with them, but my wife doesn't trust them.")
    assert meta["status"] == "applied" and meta["covered"] == ["perceptions"]
    assert reply.startswith("How does your wife")
    assert i.objectives["perceptions"]["status"] == "covered"
    assert i.objectives["perceptions"]["evidence"][0]["transcript_index"] == len(i.transcript) - 2
    assert i.active_objective == "trust" and i.objectives["trust"]["status"] == "exploring"
    assert validate_record(i.record())["passed"]


@pytest.mark.asyncio
async def test_invented_evidence_does_not_close_an_objective():
    i = research()
    llm = FakeLLM(decision("What happened then?", "experiences", [("perceptions", "vaccines are dangerous")]))
    _, meta = await step(i, llm, "My neighbour's daughter got sick.")
    assert meta["rejected_evidence"] == 1
    assert i.objectives["perceptions"]["status"] == "unexplored" or i.objectives["perceptions"]["status"] == "exploring"


@pytest.mark.asyncio
async def test_model_cannot_ask_about_a_closed_objective():
    i = research()
    i.objectives["trust"]["status"] = "skipped"
    i._undo = None
    llm = FakeLLM(decision("Who do you trust?", "trust"))
    reply, meta = await step(i, llm, "I worry about side effects.")
    assert meta["status"] == "fallback"
    assert i.transcript[-1]["prompt_id"] == "probe_general" and reply == i.last_prompt


@pytest.mark.asyncio
async def test_all_objectives_covered_goes_to_wrapup():
    i = research()
    text = "I trust the nurse, my mother decides, the clinic is far and I had a fever once."
    llm = FakeLLM(decision("Anything else?", "barriers",
                           [(k, "I trust the nurse") for k in ("perceptions", "experiences", "trust", "barriers")]))
    reply, meta = await step(i, llm, text)
    assert i.phase == "wrapup" and i.transcript[-1]["prompt_id"] == "wrapup"
    await step(i, llm, "No, that's all.")
    assert i.status == "completed"
    assert validate_record(i.record())["passed"]


@pytest.mark.asyncio
async def test_model_detected_withdrawal_is_confirmed_not_assumed():
    i = research()
    llm = FakeLLM(decision("Shall we stop?", "perceptions", intent="stop"))
    await step(i, llm, "Honestly I've had enough of this conversation.")
    assert i.status == "active" and i.transcript[-1]["prompt_id"] == "stop_confirm"
    await step(i, llm, "Yes.")
    assert i.status == "withdrawn"


@pytest.mark.asyncio
async def test_provider_failure_keeps_reviewed_fallback():
    i = research()
    reply, meta = await step(i, FakeLLM(fail=True), "I am worried about side effects.")
    assert meta["status"] == "fallback" and meta["error"] == "TimeoutError"
    assert i.transcript[-1]["prompt_id"] == "probe_general"
    assert validate_record(i.record())["passed"]


@pytest.mark.asyncio
async def test_commands_never_reach_the_model():
    i = research()
    llm = FakeLLM(decision())
    await step(i, llm, "My family is worried.")
    asked = len(llm.payloads)
    await step(i, llm, "please repeat")
    await step(i, llm, "stop")
    assert len(llm.payloads) == asked and i.status == "withdrawn"


@pytest.mark.asyncio
async def test_repeat_replays_generated_question():
    i = research()
    await step(i, FakeLLM(decision("What did your mother say?", "experiences")), "My mother is against it.")
    reply, _ = await step(i, FakeLLM(), "can you repeat that")
    assert reply == "What did your mother say?"


@pytest.mark.asyncio
async def test_interrupt_during_inference_keeps_policy_state():
    started, release = asyncio.Event(), asyncio.Event()

    class Slow(FakeLLM):
        async def next_turn(self, payload):
            started.set()
            await release.wait()
            return decision("Late question?", "trust")

    i = research()
    task = asyncio.create_task(step(i, Slow(), "My mother had a fever."))
    await started.wait()
    assert i.interrupted()
    release.set()
    _, meta = await task
    assert meta["status"] == "interrupted"
    assert "prompt_source" not in i.transcript[-1] and i.active_objective == "perceptions"


def test_payload_has_memory_and_no_gate_answers():
    i = research()
    i.respond("My mother decides about health in our house.")
    payload = turn_payload(i, len(i.transcript) - 1)
    texts = [t["text"] for t in payload["recent_turns"]]
    assert "My mother decides about health in our house." in texts
    assert not any(t.startswith("[") for t in texts)
    assert payload["latest_participant_message"] == "My mother decides about health in our house."
    assert {o["id"] for o in payload["objectives"]} == {"perceptions", "experiences", "trust", "barriers"}


@pytest.mark.asyncio
async def test_rolling_summary_folds_old_turns(monkeypatch):
    monkeypatch.setenv("INTERVIEW_HISTORY_TURNS", "2")
    monkeypatch.setenv("INTERVIEW_SUMMARY_INTERVAL", "2")
    i = research()
    for text in ("one two", "three four", "five six", "seven eight"):
        i.respond(text)

    class Notes:
        async def summarize(self, previous, turns):
            return f"{len(turns)} turns"

    assert await refresh_summary(i, Notes())
    assert i.summary.endswith("turns") and i.summary_through > 0


@pytest.mark.asyncio
async def test_analysis_drops_unsupported_quotes():
    i = research()
    i.respond("My mother decides about health in our house.")
    i.max_duration_seconds = 0
    i.respond("The clinic is far away.")
    i.respond("No.")
    assert i.status == "completed"

    class Analyst:
        provider, model = "test", "fake"
        async def analyze(self, turns):
            return {"summary_en": "s", "glosses": [{"index": turns[0]["index"], "en": "x"}], "findings": [
                {"theme": "family_influence", "finding_en": "Mother decides.",
                 "quotes": [{"index": turns[0]["index"], "quote": "My mother decides"}]},
                {"theme": "made_up", "finding_en": "Invented.",
                 "quotes": [{"index": 0, "quote": "vaccines cause harm"}]}]}

    result = await analyze_interview(i, Analyst())
    assert [f["theme"] for f in result["findings"]] == ["family_influence"]
    assert result["dropped_quotes"] == 1
    assert validate_record(i.record())["passed"]


@pytest.mark.parametrize("value", [
    {"language": "fr", "intent": "answer", "covered": [], "next_objective": "trust", "utterance": "Why?", "utterance_en": ""},
    {"language": "en", "intent": "answer", "covered": [], "next_objective": "trust", "utterance": "You should get vaccinated?", "utterance_en": ""},
    {"language": "en", "intent": "answer", "covered": [], "next_objective": "trust", "utterance": "First? Second?", "utterance_en": ""},
    {"language": "en", "intent": "answer", "covered": [], "next_objective": "trust", "utterance": "I see.", "utterance_en": ""},
    {"language": "en", "intent": "answer", "covered": [], "next_objective": "money", "utterance": "Why?", "utterance_en": ""},
])
def test_invalid_output_rejected(value):
    with pytest.raises(ValueError):
        validate_decision(value, "en")


def test_disabled_provider(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert build_interviewer(None) is None
    monkeypatch.setenv("GEMINI_API_KEY", "fake-secret")
    assert build_interviewer(None).provider == "gemini"
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    assert build_interviewer(None) is None
    monkeypatch.setenv("GROQ_API_KEY", "fake-secret")
    monkeypatch.setenv("LLM_PROVIDER", "none")
    assert build_interviewer(None) is None


@pytest.mark.asyncio
async def test_groq_http_payload_and_result():
    payload = ('{"language":"en","intent":"answer","covered":[],"next_objective":"trust",'
               '"utterance":"Who do you usually ask?","utterance_en":"Who do you usually ask?"}')
    response = MagicMock(status=200)
    response.json = AsyncMock(return_value={"choices": [{"message": {"content": payload}}]})
    http = MagicMock()
    http.post.return_value.__aenter__ = AsyncMock(return_value=response)
    http.post.return_value.__aexit__ = AsyncMock(return_value=False)
    result = await GroqInterviewer(http, "fake-secret").next_turn({"response_language": "en"})
    assert result.next_objective == "trust"
    sent = http.post.call_args.kwargs["json"]
    assert sent["reasoning_effort"] == "none"
    assert sent["response_format"]["json_schema"]["strict"] is True


def test_echo_sentence_is_trimmed_but_real_preface_kept():
    from app.interviewer import trim_echo
    latest = "I listen to the nurse because she helped my family, but WhatsApp messages sound scary."
    text, gloss, removed = trim_echo("You listen to the nurse, but the WhatsApp messages sound scary. How do you decide which to believe?",
                                     "You listen to the nurse, but the WhatsApp messages sound scary. How do you decide which to believe?", latest)
    assert text == "How do you decide which to believe?" and gloss == text and removed == 1
    kept = "I'm here to listen, so I can't advise on that. What worries you most about it?"
    assert trim_echo(kept, kept, "Should I get the vaccine?")[0] == kept


@pytest.mark.asyncio
async def test_repeated_question_is_rejected():
    i = research()
    _, meta = await step(i, FakeLLM(decision(i.transcript[-1]["text"], "perceptions")),
                         "I am not sure.")
    assert meta["status"] == "fallback" and meta["reason"] == "question was already asked"


@pytest.mark.asyncio
async def test_one_remark_does_not_close_an_objective():
    i = research(min_probes=2)
    said = "My doctor told me to get it."
    cover = [("perceptions", said)]
    _, meta = await step(i, FakeLLM(decision("Who took you there?", "experiences", covered=cover)), said)
    assert meta["status"] == "applied" and meta["kept_open"] == 1
    assert i.objectives["perceptions"]["status"] in {"exploring", "unexplored"}
    assert i.objectives["perceptions"]["evidence"]


def test_an_invitation_counts_as_a_question():
    value = {"language": "en", "intent": "answer", "covered": [], "next_objective": "trust",
             "utterance": "Oh, a fever. Tell me about that day.", "utterance_en": ""}
    assert validate_decision(value, "en").utterance.endswith("that day.")
    with pytest.raises(ValueError):
        validate_decision({**value, "utterance": "Oh, a fever. That happens."}, "en")


@pytest.mark.asyncio
async def test_misheard_turn_is_not_an_answer_and_the_question_stays_open():
    i = research(min_probes=1)
    ask = "Eighteen, sorry, I misheard. So what comes to mind when you hear about vaccines?"
    reply, meta = await step(i, FakeLLM(decision(ask, "perceptions", intent="unclear",
                                                 covered=[("perceptions", "I said I'm 18")])), "No, I said I'm 18.")
    assert reply == ask and meta["status"] == "applied"
    assert i.active_objective == "perceptions" and i.objectives["perceptions"]["answers"] == 0
    assert i.objectives["perceptions"]["status"] == "exploring" and i.answers[-1]["kind"] == "unclear"


def test_openings_do_not_become_a_template():
    from app.interviewer import vary_opening
    assert vary_opening("Ah, your doctor. How often is he there?", "", ["Oh, eighteen. What next?"])[0] == "How often is he there?"
    assert vary_opening("Ah, your doctor. How often is he there?", "", ["How was it?"])[0].startswith("Ah")
    assert vary_opening("Ah, feverish, sorry. And then?", "", ["Oh, really. And then?"])[0].startswith("Ah")
