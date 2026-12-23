from app.interview import Interview
from app.protocol import OBJECTIVES
from app.storage import Store


def test_consent_gate():
    i = Interview()
    i.start()
    i.respond("maybe")
    assert i.phase == "consent" and i.consent is None
    i.respond("no")
    assert i.status == "consent_declined" and not i.answers
    assert i.respond("vaccines are good") is None


def test_eligibility_gate():
    i = Interview()
    i.start()
    i.respond("yes")
    i.respond("17")
    assert i.status == "ineligible" and not i.answers
    assert all(t["text"] != "17" for t in i.transcript)


def test_interview_complete_and_persistence(tmp_path):
    i = Interview()
    i.start()
    i.respond("yes")
    i.respond("yes")
    i.respond("I worry about side effects")
    assert i.last_prompt_key == "probe_general"
    i.respond("My family had a bad experience")
    i.respond("skip")
    i.respond("I ask a doctor")
    i.respond("Because she knows us")
    i.respond("Transport costs money")
    i.respond("The clinic is far")
    assert i.phase == "wrapup"
    i.respond("No, that is all.")
    assert i.status == "completed"
    assert {a["objective"] for a in i.answers} == set(OBJECTIVES)
    assert i.objectives["experiences"]["status"] == "skipped"
    assert "safety" in i.record()["themes"]
    s = Store(tmp_path / "test.sqlite")
    s.save(i)
    assert s.read(i.id) == i.record()


def test_interruption_and_repeat():
    i = Interview()
    greeting = i.start()
    i.speaking()
    i.interrupted()
    assert i.transcript[-1]["delivery"] == "interrupted"
    assert i.respond("please repeat") == greeting
    assert i.phase == "consent"
    assert len(i.interruptions) == 1


def test_withdrawal():
    i = Interview()
    i.start()
    i.respond("yes")
    i.respond("yes")
    i.respond("please stop")
    assert i.status == "withdrawn"
    assert not i.answers


def test_ambiguous_acknowledgement_is_not_consent():
    i = Interview()
    i.start()
    i.respond("okay")
    assert i.consent is None and i.phase == "consent"


def research(language="en"):
    i = Interview(language=language)
    i.start()
    i.respond("yes" if language == "en" else "oui")
    i.respond("yes" if language == "en" else "oui")
    return i


def test_withdrawal_mid_sentence_in_french():
    i = research("fr")
    i.respond("Je fais confiance au médecin.")
    i.respond("Je veux arrêter maintenant.")
    assert i.status == "withdrawn"
    assert i.transcript[-1]["prompt_id"] == "close"
    assert len(i.answers) == 1


def test_withdrawal_during_consent_and_eligibility():
    i = Interview()
    i.start()
    i.respond("I want to stop")
    assert i.status == "withdrawn" and i.consent is None
    i = Interview(language="fr")
    i.start()
    i.respond("Oui")
    i.respond("Non, je ne veux plus continuer")
    assert i.status == "withdrawn"


def test_skip_phrase_does_not_become_an_answer():
    i = research()
    i.respond("I don't want to answer that.")
    assert i.objectives["perceptions"]["status"] == "skipped"
    assert i.answers[-1]["kind"] == "skipped" and i.answers[-1]["text"] is None
    assert i.active_objective == "experiences"


def test_mention_of_stopping_is_research_data():
    i = research()
    i.respond("They should stop giving vaccines without explaining them")
    assert i.status == "active"
    assert i.answers[-1]["text"].startswith("They should stop")


def test_silence_checkins_then_close():
    i = research()
    question = i.last_prompt
    assert i.idle() == i.transcript[-1]["text"]
    assert i.transcript[-1]["prompt_id"] == "idle_checkin"
    i.idle()
    assert i.transcript[-1]["prompt_id"] == "idle_offer"
    # "repeat" after a check-in repeats the real question, not the check-in
    assert i.respond("please repeat") == question
    i.idle(); i.idle(); i.idle()
    assert i.status == "no_response"
    assert i.transcript[-1]["prompt_id"] == "close"


def test_silence_at_consent_reasks_consent():
    i = Interview()
    i.start()
    i.idle()
    assert i.transcript[-1]["prompt_id"] == "consent_clarify"
    i.respond("yes")
    assert i.phase == "eligibility"


def test_time_limit_moves_to_wrapup(monkeypatch):
    i = research()
    i.max_duration_seconds = 0
    i.respond("I worry about side effects")
    assert i.phase == "wrapup" and i.time_limit_reached
    i.respond("No.")
    assert i.status == "completed"


def test_objective_left_mid_way_is_revisited_before_wrapup():
    i = research()
    i.objectives["trust"]["status"] = "exploring"   # the model moved away from it earlier
    i.objectives["experiences"]["status"] = "covered"
    i.objectives["barriers"]["status"] = "covered"
    i.respond("I worry about side effects")
    i.respond("Because of a story I heard")
    assert i.active_objective == "trust" and i.phase == "research"


def test_no_followed_by_content_at_wrapup_is_kept():
    i = research()
    i.max_duration_seconds = 0
    i.respond("I worry about side effects")
    i.respond("No, but the clinic only speaks French and that worries me.")
    assert i.status == "completed" and i.answers[-1]["objective"] == "closing"
