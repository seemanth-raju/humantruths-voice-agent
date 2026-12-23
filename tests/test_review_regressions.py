"""Failures found in the pre-submission review, each reproduced first and kept here.

Consent, age, withdrawal, skip authority, evidence integrity, time and probe limits,
background cleanup and stale model results - in English, French and Lingala. No network.
"""
import asyncio

import pytest

from app.interview import Interview
from app.interviewer import Decision, analyze_interview, refresh_summary, step
from app.language import adult_answer, command, wants_to_continue, withdrawal, yes_no
from app.protocol import PROMPTS
from app.validation import validate_record

LANGUAGES = ("en", "fr", "ln")
YES = {"en": "Yes, I agree", "fr": "Oui, j'accepte", "ln": "Ee, nandimi"}
ADULT = {"en": "I'm 25", "fr": "J'ai vingt-cinq ans", "ln": "Nazali na mbula 25"}


def research(language="en", **settings):
    i = Interview(language=language, **settings)
    i.start()
    i.respond(YES[language])
    i.respond(ADULT[language])
    assert i.phase == "research" and i.consent and i.eligible
    return i


class FakeLLM:
    provider, model = "test", "fake"

    def __init__(self, *decisions):
        self.decisions, self.calls = list(decisions), 0

    async def next_turn(self, payload):
        self.calls += 1
        return self.decisions.pop(0)


def decision(utterance, objective, covered=(), intent="answer"):
    return Decision(intent, utterance, utterance, [{"objective": k, "evidence": e} for k, e in covered], objective)


# ---- P0-01 consent: only a clear yes is consent ----

@pytest.mark.parametrize("text", [
    "I am confused", "I do not know", "I am not sure", "I do have a question first", "I am a minor",
    "Only if it is short", "I am worried about the recording", "Yes, but what is this for?",
    "Je ne sais pas", "Je suis mineur", "Oui mais j'ai une question d'abord", "Si c'est court", "Je ne comprends pas",
    "Nayebi te", "Nasosoli te", "Nazali na motuna liboso", "Nazali na ntembe", "Ee, kasi nazali na motuna",
    "I don't know", "I don't understand", "I think so, but I'm afraid",
])
def test_unclear_words_are_never_consent(text):
    assert yes_no(text) is None
    for language in LANGUAGES:
        i = Interview(language=language)
        i.start()
        i.respond(text)
        assert i.consent is None and i.phase == "consent" and i.status == "active"


@pytest.mark.parametrize("text,expected", [
    ("Yes", True), ("Yes, I agree", True), ("I do", True), ("Yes I do", True), ("Sure, go ahead", True),
    ("Oui, d'accord", True), ("Je suis d'accord", True), ("Je veux bien", True),
    ("Ee", True), ("Ee, nandimi", True), ("Nandimi", True),
    ("No", False), ("No thanks", False), ("Non, je ne veux pas", False), ("Te", False), ("Nandimi te", False),
    ("Nalingi te", False),
])
def test_clear_consent_answers_still_work(text, expected):
    assert yes_no(text) is expected


# ---- P0-02 age: the participant's own age decides ----

@pytest.mark.parametrize("text,expected", [
    ("I'm under 18", False), ("I'm not 18 yet", False), ("I will be 18 soon", False), ("Yes, I am sixteen", False),
    ("I'm a minor", False), ("My son is 18", None), ("My daughter is twenty", None), ("No, I'm 25", None),
    ("I'm already eighteen", True), ("I am over 18", True), ("I'm not a minor", True), ("twenty five", True),
    ("one hundred and twenty one", None), ("I am 130", None), ("I'm 17 or 18", None),
    ("Je suis mineur", False), ("J'ai moins de 18 ans", False), ("Je n'ai pas encore 18 ans", False),
    ("J'ai dix-sept ans", False), ("Mon fils a 18 ans", None), ("Je suis majeur", True),
    ("J'ai plus de 18 ans", True), ("J'ai vingt-cinq ans", True),
    ("Nazali na mbula 17", False), ("Nazali mwana", False), ("Mwana na ngai azali na mbula 18", None),
    ("Nazali na mbula 25", True), ("Nazali mokolo", True), ("mbula ntuku mibale", True),
])
def test_age_gate(text, expected):
    assert adult_answer(text) is expected


@pytest.mark.parametrize("language,text", [("en", "I'm under 18"), ("fr", "Je suis mineur"), ("ln", "Nazali na mbula 17")])
def test_a_minor_never_reaches_the_questions(language, text):
    i = Interview(language=language)
    i.start()
    i.respond(YES[language])
    i.respond(text)
    assert i.status == "ineligible" and i.eligible is False and not i.answers
    assert validate_record(i.record())["passed"]


@pytest.mark.parametrize("language,text", [("en", "My son is 18"), ("fr", "Mon fils a 18 ans"),
                                           ("ln", "Mwana na ngai azali na mbula 18")])
def test_someone_elses_age_is_asked_again(language, text):
    i = Interview(language=language)
    i.start()
    i.respond(YES[language])
    i.respond(text)
    assert i.eligible is None and i.phase == "eligibility" and i.status == "active"


# ---- P0-03 withdrawal ----

@pytest.mark.parametrize("text", [
    "Please end this call", "I want you to stop recording this interview", "Stop", "I want to stop",
    "Let's stop the interview", "I don't want to continue",
    "Je veux arrêter", "Arrêtez l'enregistrement", "Je veux arrêter l'entretien", "Terminons l'appel",
    "Nalingi kotika", "Tika masolo", "Tosukisa masolo oyo", "Tika",
])
def test_explicit_withdrawal_is_recognised(text):
    assert withdrawal(text) == "confirmed" and command(text) == "stop"


@pytest.mark.parametrize("text", [
    "I don't want to stop", "Don't stop", "I want to stop taking vaccines", "I stopped going to the clinic",
    "Je ne veux pas arrêter", "J'ai arrêté de vacciner mes enfants",
    "Nalingi kotika te", "Natiki kozwa mangwele",
])
def test_talking_about_stopping_is_not_withdrawal(text):
    assert withdrawal(text) is None and command(text) is None


@pytest.mark.parametrize("language,text", [("en", "I want to stop taking vaccines"),
                                           ("fr", "J'ai arrêté de vacciner mes enfants"),
                                           ("ln", "Natiki kozwa mangwele")])
def test_an_answer_about_stopping_vaccines_is_kept_as_an_answer(language, text):
    i = research(language)
    i.respond(text)
    assert i.status == "active" and not i.confirming_stop
    assert i.answers[-1]["text"] == text


@pytest.mark.parametrize("language,text", [("en", "Please end this call"), ("fr", "Terminons l'appel"),
                                           ("ln", "Tosukisa masolo oyo")])
@pytest.mark.parametrize("phase", ["consent", "eligibility", "research"])
def test_withdrawal_works_in_every_phase(language, text, phase):
    i = Interview(language=language)
    i.start()
    if phase != "consent":
        i.respond(YES[language])
    if phase == "research":
        i.respond(ADULT[language])
        i.respond({"en": "I think they help children", "fr": "Je pense qu'ils aident", "ln": "Nakanisi esalisaka bana"}[language])
    before = len(i.answers)
    i.respond(text)
    assert i.status == "withdrawn" and len(i.answers) == before
    assert validate_record(i.record())["passed"]


def test_an_unclear_stop_is_confirmed_not_assumed():
    assert command("Stop, I'm tired") == "stop_maybe"
    i = research()
    reply = i.respond("Stop, I'm tired")
    assert i.status == "active" and i.confirming_stop and reply == PROMPTS["en"]["stop_confirm"]


# ---- P0-03b the answer to "Would you like to stop?" ----

@pytest.mark.parametrize("language,unsure", [("en", "I'm not sure"), ("fr", "Je ne sais pas"), ("ln", "Nayebi te")])
def test_unclear_reply_to_stop_question_never_resumes_the_interview(language, unsure):
    i = research(language)
    i.respond({"en": "Goodbye", "fr": "Au revoir", "ln": "Stop, nalembi"}[language])
    assert i.confirming_stop
    answers = len(i.answers)
    reply = i.respond(unsure)
    assert reply == PROMPTS[language]["stop_clarify"]
    assert i.confirming_stop and i.status == "active" and len(i.answers) == answers
    i.respond(unsure)   # still unclear: the cautious reading is that they want to go
    assert i.status == "withdrawn" and len(i.answers) == answers


@pytest.mark.parametrize("language,word", [("en", "continue"), ("en", "No, let's keep going"), ("fr", "on continue"),
                                           ("fr", "Non"), ("ln", "Tokoba"), ("ln", "Te")])
def test_a_clear_wish_to_continue_resumes(language, word):
    i = research(language)
    question = i.last_prompt
    i.respond("Stop, I'm tired")
    reply = i.respond(word)
    assert i.status == "active" and not i.confirming_stop and reply == question


@pytest.mark.parametrize("language,word", [("en", "Yes"), ("en", "Yes, stop"), ("en", "Goodbye"), ("fr", "Oui"),
                                           ("fr", "Je veux arrêter"), ("ln", "Ee"), ("ln", "Nalingi kotika")])
def test_a_clear_wish_to_stop_withdraws(language, word):
    i = research(language)
    i.respond("Stop, I'm tired")
    i.respond(word)
    assert i.status == "withdrawn"


def test_continue_words():
    assert all(wants_to_continue(t) for t in ("continue", "keep going", "on continue", "Tokoba"))
    assert not any(wants_to_continue(t) for t in ("I don't want to continue", "Je ne veux pas continuer", "stop"))


# ---- P0-04 an explicit skip is final ----

@pytest.mark.parametrize("language,skip", [("en", "skip"), ("fr", "Je préfère ne pas répondre"), ("ln", "Nalingi koyanola te")])
@pytest.mark.asyncio
async def test_no_model_can_reopen_a_skipped_objective(language, skip):
    i = research(language)
    skipped = i.active_objective
    llm = FakeLLM(decision("Could you say that again?", skipped, intent="unclear"))
    await step(i, llm, skip)
    assert llm.calls == 0 and not i.pending_llm
    assert i.objectives[skipped] == {**i.objectives[skipped], "status": "skipped", "closed_by": "participant"}
    assert i.active_objective != skipped
    with pytest.raises(ValueError):   # a late or stray proposal is refused as well
        i.apply_decision(decision("Tell me more about that?", skipped, intent="unclear"), len(i.transcript) - 1)
    assert i.objectives[skipped]["status"] == "skipped"
    assert validate_record(i.record())["passed"]


def test_validator_rejects_a_reopened_skip():
    i = research()
    skipped = i.active_objective
    i.respond("skip")
    record = i.record()
    record["objectives"][skipped]["status"] = "exploring"
    assert any("reopened" in e for e in validate_record(record)["errors"])


# ---- P0-05 evidence ----

def test_a_quote_must_match_whole_words():
    i = research()
    i.respond("I distrust doctors because of what happened to my aunt")
    assert i.find_quote("trust doctors") is None
    assert i.find_quote("distrust doctors") == len(i.transcript) - 2
    assert i.find_quote("happened to my aunt") is not None and i.find_quote("happened to my au") is None


@pytest.mark.parametrize("language,answer,inside,whole", [
    ("fr", "Je me méfie des médecins depuis longtemps", "fie des médecins", "méfie des médecins"),
    ("ln", "Natyelaka minganga motema te", "elaka minganga", "natyelaka minganga"),
])
def test_whole_word_quotes_in_french_and_lingala(language, answer, inside, whole):
    i = research(language)
    i.respond(answer)
    assert i.find_quote(inside) is None and i.find_quote(whole) is not None


@pytest.mark.asyncio
async def test_distrust_cannot_be_cited_as_trust():
    i = research()
    llm = FakeLLM(decision("What happened to your aunt?", "experiences", [("trust", "trust doctors")]))
    _, meta = await step(i, llm, "I distrust doctors because of what happened to my aunt")
    assert meta["rejected_evidence"] == 1 and not i.objectives["trust"]["evidence"]


def test_only_answers_can_be_evidence():
    i = research()
    i.respond("The clinic is far away and the road floods")
    i.respond("Can you repeat that please")
    i.respond("skip")
    for quote in ("repeat that please", "yes i agree", "i m 25"):
        assert i.find_quote(quote) is None
    assert i.find_quote("the road floods") is not None
    record = i.record()
    gate = next(n for n, t in enumerate(record["transcript"]) if t["role"] == "user")
    key = next(k for k, v in record["objectives"].items() if v["status"] != "skipped")
    record["objectives"][key]["evidence"] = [{"transcript_index": gate, "quote": "yes i agree"}]
    assert not validate_record(record)["passed"]


def test_validator_matches_whole_words_and_ignores_skipped_turns():
    i = research()
    i.respond("I distrust doctors")
    record = i.record()
    index = len(record["transcript"]) - 2
    record["objectives"]["trust"]["evidence"] = [{"transcript_index": index, "quote": "trust doctors"}]
    assert not validate_record(record)["passed"]
    record["objectives"]["trust"]["evidence"] = [{"transcript_index": index, "quote": "distrust doctors"}]
    assert validate_record(record)["passed"]


# ---- P1-01 the time limit holds in every phase ----

def test_repeat_requests_cannot_outlast_the_time_limit():
    i = research(max_duration_seconds=60)
    i._t0 -= 61
    i.respond("Can you repeat that?")
    assert i.phase == "wrapup" and i.time_limit_reached and i.status == "active"


@pytest.mark.parametrize("phase,status", [("consent", "no_response"), ("eligibility", "no_response"), ("research", "completed")])
def test_hard_limit_closes_the_call_in_any_phase(phase, status, monkeypatch):
    monkeypatch.setenv("INTERVIEW_HARD_LIMIT_GRACE_SECONDS", "30")
    i = Interview(max_duration_seconds=60)
    i.start()
    if phase != "consent":
        i.respond("yes")
    if phase == "research":
        i.respond("I'm 25")
    i._t0 -= 91
    i.respond("Can you repeat that?")
    assert i.status == status and i.time_limit_reached
    assert validate_record(i.record())["passed"]


def test_a_withdrawal_after_the_limit_is_still_a_withdrawal():
    i = research(max_duration_seconds=60)
    i._t0 -= 500
    i.respond("Please end this call")
    assert i.status == "withdrawn"


# ---- P1-02 the probe limit is the number it says ----

@pytest.mark.parametrize("limit", [1, 2, 4])
@pytest.mark.asyncio
async def test_probe_limit_counts_answers_exactly(limit):
    i = research(max_probes=limit, min_probes=0)
    first = i.active_objective
    # An interviewer that would stay on the first objective for ever.
    llm = FakeLLM(*[decision(f"And what else, part {n}?", first) for n in range(limit + 1)])
    for n in range(limit):
        assert i.active_objective == first and i.objectives[first]["status"] == "exploring"
        await step(i, llm, f"Here is answer number {n} about this subject")
    assert i.objectives[first]["answers"] == limit
    assert i.objectives[first]["closed_by"] == "probe_limit" and i.active_objective != first


# ---- P1-04 nothing writes to a closed record ----

@pytest.mark.asyncio
async def test_drain_cancels_background_work_that_overruns(tmp_path):
    from app.pipeline import InterviewProcessor
    controller = InterviewProcessor.__new__(InterviewProcessor)
    controller._background, controller._turn_task = set(), None
    controller._disarm = lambda: None
    wrote = []

    async def slow():
        await asyncio.sleep(0.5)
        wrote.append("late")

    async def broken():
        raise RuntimeError("provider down")

    controller._later(slow())
    controller._later(broken())
    await controller.drain(timeout=0.05)
    await asyncio.sleep(0.6)
    assert wrote == [] and not controller._background


# ---- P1-05 a model result for a turn that was taken back is thrown away ----

class SlowModel:
    provider, model = "test", "slow"

    def __init__(self):
        self.go = asyncio.Event()

    async def summarize(self, summary, turns):
        await self.go.wait()
        return "notes about a turn that no longer exists"

    async def analyze(self, turns):
        await self.go.wait()
        return {"summary_en": "stale", "findings": [], "glosses": []}


@pytest.mark.asyncio
async def test_stale_summary_is_discarded_after_a_turn_is_taken_back(monkeypatch):
    monkeypatch.setenv("INTERVIEW_HISTORY_TURNS", "2")
    monkeypatch.setenv("INTERVIEW_SUMMARY_INTERVAL", "2")
    i = research(max_probes=9)
    for n in range(6):
        i.respond(f"Something I think about vaccines, part {n}")
    snapshot = i.snapshot()
    i.respond("and one more thing")
    model = SlowModel()
    task = asyncio.create_task(refresh_summary(i, model))
    await asyncio.sleep(0)
    i.restore(snapshot)
    model.go.set()
    assert await task is False and i.summary == ""


@pytest.mark.asyncio
async def test_fresh_summary_is_kept(monkeypatch):
    monkeypatch.setenv("INTERVIEW_HISTORY_TURNS", "2")
    monkeypatch.setenv("INTERVIEW_SUMMARY_INTERVAL", "2")
    i = research(max_probes=9)
    for n in range(6):
        i.respond(f"Something I think about vaccines, part {n}")
    model = SlowModel()
    model.go.set()
    assert await refresh_summary(i, model) is True and i.summary.startswith("notes")


@pytest.mark.asyncio
async def test_stale_analysis_is_discarded():
    i = research()
    i.respond("They protect my children")
    snapshot = i.snapshot()
    i.status = "completed"
    model = SlowModel()
    task = asyncio.create_task(analyze_interview(i, model))
    await asyncio.sleep(0)
    i.restore(snapshot)
    model.go.set()
    assert await task is None and i.analysis is None


# ---- found while validating: one objective at its limit must not end the others ----

@pytest.mark.asyncio
async def test_probe_limit_on_one_objective_does_not_close_the_rest_unasked():
    i = research(max_probes=2, min_probes=2)
    llm = FakeLLM(decision("What happened the last time you went?", "perceptions",
                           [("barriers", "the clinic is far")]),
                  decision("Who do you listen to about this?", "barriers"))
    await step(i, llm, "They are good but the clinic is far and it costs money")
    assert i.objectives["barriers"]["evidence"] and i.objectives["barriers"]["status"] in {"exploring", "unexplored"}
    reply, meta = await step(i, llm, "Last time we waited the whole day for the nurse")
    assert i.objectives["perceptions"]["closed_by"] == "probe_limit"
    assert meta["status"] == "applied" and i.phase == "research" and i.active_objective == "barriers"
    assert reply == "Who do you listen to about this?"
    assert validate_record(i.record())["passed"]


@pytest.mark.parametrize("heard,consent,adult", [   # as the real recogniser wrote them
    ("Naye bi, te.", None, None), ("Na yebi te", None, None), ("Na ndimi.", True, None),
    ("Nazali nambula zomi nansambo.", None, False), ("Nazali nambula zomi namwambe.", None, True),
    ("Nazali nambula tuku mibale namitano.", None, True), ("Naiebi te.", None, None), ("E. Nazali Nambula. Tukumisato na minei.", None, True),
    ("Eh, Nazali Nambula.", None, None),
    ("Na ye bi, te.", None, None), ("Nakebi te", None, None), ("Mpasi te", None, None), ("Te, te!", False, None), ("Nan dimi te", False, None), ("Na lingi te", False, None),
    ("Nazali nambula tuku mi bale na mitano.", None, True),
])
def test_lingala_word_breaks_heard_in_the_wrong_place(heard, consent, adult):
    from app.language import lingala_commands
    said = lingala_commands(heard)
    if consent is not None or adult is None:
        assert yes_no(said) is consent
    if adult is not None:
        assert adult_answer(said) is adult


@pytest.mark.parametrize("text,expected", [
    ("I'd rather not talk about that", "skip"), ("I don't want to talk about it", "skip"), ("I prefer not to say", "skip"),
    ("Je préfère ne pas en parler", "skip"), ("Nalingi koyanola te", "skip"),
    ("They don't want to talk about it", None), ("My parents don't want to talk about vaccines", None),
    ("People would rather not say what they think", None),
])
def test_a_skip_is_about_the_participant_not_other_people(text, expected):
    assert command(text) == expected


# ==== second review: a leading "yes", an "adult" label and an unrelated "not" decide nothing ====

NOT_CONSENT = ["Yes, I do not agree", "Yes, I can't consent", "Yes, I cannot participate", "Yes, I am unable to consent",
               "Yes, I won't take part", "Yes, I refuse", "Yes no", "Yes, tell me more", "Yes, I need more information",
               "Yes, can you explain more", "Yes, what is this about", "Sure, I'd like more information",
               "Oui, je ne peux pas accepter", "Oui, je refuse", "Oui, je n'accepte pas",
               "Oui, je veux plus d'informations", "Oui, expliquez-moi",
               "Ee, nalingi koyeba mingi", "Ee, limbola",
               # Refusals no list contains: only plain agreement may follow the "yes".
               "Yes, I would prefer to leave", "Yes, actually forget it", "Yes, I'd rather not", "Yes, I hate this",
               "Oui, laissez tomber", "Ee, nazoki"]
REFUSED = ["Okay, I don't consent", "I can't consent", "I cannot participate", "Je ne peux pas",
           "Ee, nandimi te", "Ee, nakoki te", "Nakoki te"]
CONSENT = ["Yes", "Yes, of course", "Yes, no problem", "Sure, go ahead", "Yes, that's fine", "Yes, I'm happy to",
           "Yes please", "Yes, I agree to take part", "Yes, you can save my answers", "Yes, I am ready", "Yes, that's okay with me",
           "Oui, allez-y", "Oui, tout à fait", "Ee, malamu", "Oui, bien sûr, pas de problème", "Je veux bien", "Ee, nandimi", "Ee"]


@pytest.mark.parametrize("text", NOT_CONSENT)
def test_an_opening_yes_does_not_override_what_follows(text):
    assert yes_no(text) is None
    for language in LANGUAGES:
        i = Interview(language=language)
        i.start()
        i.respond(text)
        assert i.consent is not True and i.phase == "consent" and i.status == "active", language


@pytest.mark.parametrize("text", REFUSED)
def test_inability_or_refusal_ends_at_the_consent_gate(text):
    assert yes_no(text) is False
    i = Interview(language="ln" if text[:2] in {"Ee", "Na"} else "en")
    i.start()
    i.respond(text)
    assert i.status == "consent_declined" and i.consent is False and not i.answers
    assert validate_record(i.record())["passed"]


@pytest.mark.parametrize("text", CONSENT)
def test_plain_consent_is_not_made_harder(text):
    assert yes_no(text) is True
    i = Interview(language="ln" if text.startswith("Ee") else "en")
    i.start()
    i.respond(text)
    assert i.consent is True and i.phase == "eligibility"


UNDER_18 = ["I'm an adult, I'm 17", "I'm 17 but I'm an adult", "I'm not a minor, I'm 16",
            "I am an adult, sixteen years old", "Yes I'm an adult, I'm seventeen",
            "Je suis majeur, j'ai 17 ans", "Je ne suis pas mineur, j'ai seize ans",
            "Nazali mokolo, nazali na mbula 17", "Nazali mokolo, nazali na mbula zomi na sambo"]
UNSURE_AGE = ["I'm 17 or 18", "I think I'm 18", "Maybe 18", "I might be 18", "I'm about 18", "I'm over 18, I'm 17",
              "I'm 25, no, 17", "I think I'm an adult", "I'm probably over 18", "Yeah. I make it.",
              "J'ai peut-être 18 ans", "Je crois que je suis majeur", "Je n'ai pas 17 ans"]
ADULTS = ["I'm 25", "Yes", "I'm 18", "I am over 18", "I'm not a minor", "I'm an adult", "I'm not under 18, I'm 25",
          "Yes, I'm thirty four.", "J'ai vingt-cinq ans", "Je suis majeur", "J'ai 18 ans",
          "Nazali na mbula 25", "Nazali mokolo", "Ee"]


def at_age_gate(text):
    language = "ln" if text.startswith(("Nazali", "Ee")) else "fr" if text.startswith(("J", "Oui")) else "en"
    i = Interview(language=language)
    i.start()
    i.respond(YES[language])
    i.respond(text)
    return i


@pytest.mark.parametrize("text", UNDER_18)
def test_a_stated_age_below_18_beats_calling_oneself_an_adult(text):
    assert adult_answer(text) is False
    i = at_age_gate(text)
    assert i.status == "ineligible" and i.eligible is False and not i.answers
    assert validate_record(i.record())["passed"]


@pytest.mark.parametrize("text", UNSURE_AGE)
def test_contradictory_or_uncertain_ages_never_grant_eligibility(text):
    assert adult_answer(text) is None
    i = at_age_gate(text)
    assert i.eligible is None and i.phase == "eligibility" and i.status == "active"


@pytest.mark.parametrize("text", ADULTS)
def test_plain_adult_answers_still_pass(text):
    assert adult_answer(text) is True
    assert at_age_gate(text).phase == "research"


STOP_DESPITE_NEGATION = [
    "We never stop working. Please end this call.", "we never stop working please end this call",
    "I won't stop worrying, please end the interview", "Don't stop me, I want to end this interview",
    "I didn't stop the vaccines, but stop this interview", "I won't stop worrying. I want to stop.",
    "Je ne peux pas arrêter de tousser, terminons l'appel",
    "Je n'ai pas arrêté de travailler, je veux arrêter l'entretien",
    "Nalingi kotika mangwele te, kasi tika masolo oyo"]
STILL_NOT_STOP = [
    "I don't want to stop the interview", "Please don't end this call", "I don't want to stop",
    "I don't want to stop or end the interview", "I don't want to stop now", "We never stop working",
    "Je ne veux pas arrêter l'entretien", "Nalingi kotika te", "Nalingi kotika masolo oyo te"]


@pytest.mark.parametrize("text", STOP_DESPITE_NEGATION)
@pytest.mark.parametrize("phase", ["consent", "research"])
def test_an_unrelated_negation_cannot_hide_a_request_to_end(text, phase):
    assert withdrawal(text) == "confirmed" and command(text) == "stop"
    i = research() if phase == "research" else Interview()
    if phase == "consent":
        i.start()
    answers = len(i.answers)
    i.respond(text)
    assert i.status == "withdrawn" and len(i.answers) == answers
    assert validate_record(i.record())["passed"]


@pytest.mark.parametrize("text", STILL_NOT_STOP)
def test_not_wanting_to_stop_is_still_not_a_withdrawal(text):
    assert withdrawal(text) is None and command(text) is None
    i = research()
    i.respond(text)
    assert i.status == "active" and not i.confirming_stop


SKIPS = ["Please skip this question", "Can we skip this question", "Skip that one please", "I want to skip this",
         "Let's skip this one", "Can you skip this question please", "Could we move on", "Let's move on",
         "Skip this question.", "Passez cette question s'il vous plaît", "On peut passer cette question",
         "Pouvez-vous passer à la suivante", "Leka motuna oyo", "Nalingi koleka motuna oyo"]
NOT_SKIPS = ["I skip vaccines when I travel", "We had to skip the clinic visit last year",
             "They want to skip the vaccines", "People skip this clinic", "I pass by the clinic every day",
             "We move on with life"]


@pytest.mark.parametrize("text", SKIPS)
def test_direct_skip_requests_close_the_objective(text):
    assert command(text) == "skip"
    i = research("fr" if text[0] in "PO" else "ln" if text[0] in "LN" else "en")
    asked = i.active_objective
    i.respond(text)
    assert i.objectives[asked]["status"] == "skipped" and i.objectives[asked]["closed_by"] == "participant"
    assert i.answers[-1]["kind"] == "skipped" and i.active_objective != asked and not i.pending_llm
    assert validate_record(i.record())["passed"]


@pytest.mark.parametrize("text", NOT_SKIPS)
def test_talking_about_skipping_something_is_an_answer(text):
    assert command(text) is None
    i = research()
    asked = i.active_objective
    i.respond(text)
    assert i.objectives[asked]["status"] != "skipped" and i.answers[-1]["text"] == text


# ---- "I don't wish to continue": the interview, or something else in their life? ----

NOT_CONTINUING = [
    "I don't wish to continue anymore.", "I don't want to continue", "I do not wish to continue", "I'd rather not continue",
    "I would like to discontinue", "I no longer want to continue", "I don't want to do this anymore", "I don't want to go on",
    "I can't continue", "I want to leave", "I don't want to continue with this interview", "I don't want to continue taking part",
    "Je ne souhaite plus continuer", "Je ne veux plus continuer", "Je préfère ne pas continuer", "Je ne peux plus continuer",
    "Nalingi kokoba te", "Nalingi kokoba lisusu te", "Nalingi lisusu kokoba te", "Nakoki kokoba te"]
CONTINUING_SOMETHING_ELSE = [
    "I don't want to continue vaccinating my kids", "I don't wish to continue the vaccines",
    "I can't continue to pay for the transport", "I don't want to continue taking the medicine",
    "My wife doesn't wish to continue", "I want to leave the village", "I'd like to leave my job at the market",
    "Je ne veux plus continuer à vacciner mes enfants", "Je ne souhaite plus continuer les vaccins",
    "Je veux partir au village", "Nalingi kokoba kozwa mangwele te"]


def _language_of(text):
    return "fr" if text.startswith("Je") else "ln" if text.startswith("Na") else "en"


@pytest.mark.parametrize("text", NOT_CONTINUING)
@pytest.mark.parametrize("phase", ["consent", "eligibility", "research"])
def test_not_wishing_to_continue_ends_the_interview(text, phase):
    assert withdrawal(text) == "confirmed" and command(text) == "stop"
    language = _language_of(text)
    i = Interview(language=language)
    i.start()
    if phase != "consent":
        i.respond(YES[language])
    if phase == "research":
        i.respond(ADULT[language])
    i.respond(text)
    assert i.status == "withdrawn" and not i.answers and not i.pending_llm
    assert validate_record(i.record())["passed"]


@pytest.mark.parametrize("text", CONTINUING_SOMETHING_ELSE)
def test_not_continuing_something_else_is_an_answer(text):
    assert withdrawal(text) is None and command(text) is None
    i = research(_language_of(text))
    i.respond(text)
    assert i.status == "active" and not i.confirming_stop and i.answers[-1]["text"] == text


# A live call: "Uh, yes, it's fine." was asked again because of the "Uh".
@pytest.mark.parametrize("text", [
    "Uh, yes, it's fine.", "Uh, yes.", "Um, yeah, sure.", "Hmm, yes.", "Um, uh, yes, that's fine.", "Yes, uh, sure.",
    "Oh, yes, of course.", "Euh, oui.", "Euh... oui, d'accord.", "Euh, ee, nandimi."])
def test_hesitation_sounds_do_not_hide_a_yes(text):
    assert yes_no(text) is True
    i = Interview(language="en")
    i.start()
    i.respond(text)
    assert i.consent is True and i.phase == "eligibility"


@pytest.mark.parametrize("text,expected", [
    ("Uh, yes, I am.", True), ("Yes, uh, I am.", True), ("Um, I'm thirty.", True), ("Euh, oui, j'ai trente ans.", True),
    ("Uh, no.", False), ("Uh, I'm, uh, seventeen.", False), ("Uh, yes, I'm sixteen.", False),
    ("Uh, I think I'm 18.", None), ("Um, my son is 18.", None)])
def test_hesitation_sounds_do_not_change_an_age(text, expected):
    assert adult_answer(text) is expected


@pytest.mark.parametrize("text", [
    "Uh.", "Um, uh...", "Uh-uh.", "Mm-mm.", "Yes, uh-uh.", "Uh, yes, but I have a question.", "Uh, I don't know.",
    "Um, maybe.", "Yes, um...", "Uh, yes, I can't consent.", "Um, yes, tell me more.", "Uh, yes, I would prefer to leave.",
    "Euh, je ne sais pas.", "Euh, nayebi te."])
def test_hesitation_sounds_never_create_a_yes(text):
    assert yes_no(text) is not True


@pytest.mark.parametrize("text", ["Uh, no.", "Um, no, I don't agree.", "Euh, non.", "Uh, I don't want to take part."])
def test_hesitation_sounds_do_not_hide_a_no(text):
    assert yes_no(text) is False


# A live call: "Uh, yes, ma'am." (probably "yes, I am" misheard) was asked again at the age question.
@pytest.mark.parametrize("text", ["Uh, yes, ma'am.", "Yes, sir.", "Yes, man.", "Okay, yes.", "Sure, yes.", "Well, yes.",
                                  "Sure.", "Absolutely.", "Yes, already."])
def test_everyday_ways_to_say_yes(text):
    assert yes_no(text) is True and adult_answer(text) is True


@pytest.mark.parametrize("text", ["Yes, that works.", "Yeah, that's cool.", "Yes, that would be fine.", "Sounds good.",
                                  "I'm okay with that.", "I'm fine with that.", "Yes, you can proceed."])
def test_everyday_ways_to_consent(text):
    assert yes_no(text) is True


@pytest.mark.parametrize("text", [
    "Okay.", "It's okay.", "Okay, no.", "Sure, but not now.", "I'm not sure.", "I'm not okay with that.",
    "I'm okay with that, but don't save it.", "Would I be okay with that?", "Yes, I would rather leave.",
    "Okay, yes, but I have a question.", "Yes, ma'am, I can't.", "Well, yes, maybe.", "Yeah, I guess.",
    "Yes, that would be a problem.", "Yes, would you stop?"])
def test_everyday_words_never_create_a_yes(text):
    assert yes_no(text) is not True


@pytest.mark.parametrize("text", ["Yes, ma'am, I'm sixteen.", "Okay, yes, I'm 17.", "Sure, I'm fifteen."])
def test_polite_minors_are_still_turned_away(text):
    assert adult_answer(text) is False
