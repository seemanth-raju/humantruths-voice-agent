import pytest
from app.interview import Interview
from app.validation import validate_record
from simulations.scenarios import SCENARIOS
from simulations.text import run
from app.language import yes_no, adult_answer

@pytest.mark.parametrize("name", SCENARIOS.keys())
def test_scenario(name):
    result = run(name)
    assert result["status"] == SCENARIOS[name].expected_status
    assert validate_record(result)["passed"]

@pytest.mark.parametrize("text", ["Nandimi te", "Non, je ne veux pas", "I do not agree"])
def test_explicit_decline(text):
    assert yes_no(text) is False

@pytest.mark.parametrize("text,expected", [
    ("Nazali na mbula 25", True), ("J'ai 17 ans", False), ("mbula 17", False),
    ("oui", True), ("Matondi", None), ("J'ai 12 ou 18 ans", None),
])
def test_adult_gate(text, expected):
    assert adult_answer(text) is expected

def test_switch_replays_current_prompt_and_mixed_answer_is_preserved():
    i = Interview(language="ln")
    i.start()
    i.respond("Parlons français")
    assert i.phase == "consent" and i.language == "fr" and i.consent is None
    i.respond("Oui, j'accepte")
    assert i.phase == "eligibility"
    i.respond("Nalingi kotika")
    assert i.status == "withdrawn"
    assert not i.answers
    i = Interview(language="ln")
    i.start()
    i.respond("Nandimi")
    i.respond("Nazali na mbula 25")
    i.respond("Nabangi ba effets secondaires mpo nazali na mituna.", ["ln", "fr"])
    assert i.language == "ln"
    assert {"ln", "fr"} <= set(i.answers[-1]["languages"])
    idx = i.answers[-1]["evidence_index"]
    assert i.transcript[idx]["text"] == i.answers[-1]["text"]
    i.respond("Parlons français")
    assert i.active_objective == "perceptions" and i.language == "fr"
    assert i.transcript[-1]["prompt_id"] == "probe_general"
    assert i.transcript[-1]["text"].startswith("Je vois.")

def test_validator_detects_invented_answer():
    r = run("mixed")
    r["answers"][0]["text"] = "invented"
    assert not validate_record(r)["passed"]


def test_english_profile_does_not_switch_languages():
    i = Interview(language="en")
    i.start()
    i.respond("Parlons français")
    assert i.language == "en"
    assert i.phase == "consent"
    i.respond("Yes, I agree")
    assert i.phase == "eligibility"
    assert i.language == "en"


@pytest.mark.parametrize("text,expected", [
    ("twenty five", True), ("I'm twenty-five years old", True),
    ("I am seventeen", False), ("eighteen", True), ("one hundred and twenty", True),
    ("one hundred and twenty one", None), ("seventeen or eighteen", None),
    ("I am not eighteen", None),
])
def test_spoken_english_ages(text, expected):
    assert adult_answer(text) is expected


@pytest.mark.parametrize("text", ["I'm not against it", "I'm not sure", "not yet", "I haven't decided", "No problem",
                                  "I think so, but I'm not sure.", "Yes, but what is this for?"])
def test_ambiguous_consent_clarifies_without_research(text):
    i = Interview(language="en")
    i.start()
    i.respond(text)
    assert i.consent is None
    assert i.phase == "consent"
    assert not i.answers


@pytest.mark.parametrize("text", ["Oui, bien sûr, pas de problème.", "Ee, nandimi kosangana", "D'accord", "Yes, of course"])
def test_clear_consent_in_natural_phrasing(text):
    assert yes_no(text) is True


def test_lingala_label_keeps_lingala_despite_french_loanwords():
    i = Interview(language="ln")
    i.start()
    i.respond("Nandimi")
    i.respond("Nazali na mbula 30")
    i.respond("Je pense que les vaccins c'est pour protéger", ["ln"])
    assert i.language == "ln"


def lingala_research():
    i = Interview(language="ln")
    i.start()
    i.respond("Nandimi")
    i.respond("Nazali na mbula 30")
    return i


def test_garbled_lingala_labelled_french_does_not_switch():
    # Real Gladia output for a Lingala sentence, labelled French by the provider.
    i = lingala_research()
    i.respond("Nazali Koyebaba, docteur Yakin Shassa Balobaka et tes vaccins et zalibons. Kasimama Nangai. "
              "Azali n'a pas rumeur, il n'y a pas. Voici Mpe basali kolobela temingi.", ["fr"])
    assert i.language == "ln" and not i.language_switches


def test_two_clearly_french_turns_switch_to_french():
    i = lingala_research()
    i.respond("Je pense que les vaccins sont importants mais je ne suis pas sûr de tout.", ["fr"])
    assert i.language == "ln"
    i.respond("Je voudrais plus d'informations parce que je ne connais pas les risques.", ["fr"])
    assert i.language == "fr" and i.language_switches[-1]["reason"] == "french_turn"


def test_fallback_never_reasks_an_answered_objective():
    i = lingala_research()
    i.respond("Nabangi ba effets secondaires.")      # perceptions answered once
    i.active_objective = "experiences"                # the model moved on mid-way
    i.objectives["experiences"]["status"] = "exploring"
    for key in ("trust", "barriers"):
        i.objectives[key]["status"] = "covered"
    i.respond("Ndeko na ngai azalaki na lopitalo.")
    i.respond("Azalaki na fièvre.")
    asked = [t["prompt_id"] for t in i.transcript if t["role"] == "assistant"]
    assert asked.count("perceptions") == 1 and i.phase == "wrapup"


def test_echo_and_noise_detection():
    from app.language import likely_echo_or_noise, is_stop
    q = "Just to confirm, do you agree to take part and have your responses saved?"
    assert likely_echo_or_noise("Thank you.", q)
    assert not likely_echo_or_noise("Thank you.", q, closing=True)
    assert likely_echo_or_noise("do you agree to take part", q, overlapped=True)
    # A real answer that reuses the question's words, spoken after the bot finished.
    assert not likely_echo_or_noise("Yes I agree to take part", q, overlapped=False)
    assert not likely_echo_or_noise("My doctor told me to get it", q)
    from app.language import command
    assert command("Thank you. Bye.") == "farewell" and command("au revoir") == "farewell"
    assert command("Bye-bye, my friend said vaccines are bad") is None


def test_bye_mid_interview_is_confirmed_and_at_wrapup_completes():
    from app.interview import Interview
    i = Interview(language="en"); i.start(); i.respond("yes"); i.respond("yes")
    i.respond("Thank you. Bye.")
    assert i.confirming_stop and i.status == "active" and i.transcript[-1]["prompt_id"] == "stop_confirm"
    question = i.last_prompt
    assert i.respond("No, let's continue") == question and i.status == "active"
    i.phase = "wrapup"
    i.respond("Bye.")
    assert i.status == "completed"


def test_participant_question_at_the_end_is_answered_before_goodbye():
    from app.interview import Interview
    i = Interview(language="en"); i.start(); i.respond("yes"); i.respond("yes")
    i.phase = "wrapup"
    reply = i.respond("Who are you guys? What do you do? Why are you asking me all these questions?")
    assert i.status == "active" and "AI interviewer" in reply
    assert "doctor or nurse" in i.respond("Is the vaccine safe for my baby?") and i.status == "active"
    i.respond("No, that's all.")
    assert i.status == "completed"


def test_tag_questions_are_not_questions():
    from app.language import asks_question
    assert not asks_question("It is normal, everyone gets it. You know?")
    assert asks_question("I am fine. Why do you ask?")


def test_glued_lingala_negation_is_still_a_no():
    from app.language import normalize, unfinished, yes_no
    assert normalize("Nalingite") == "nalingi te"
    assert yes_no("Nandimite.") is False and yes_no("Nandimi.") is True
    assert unfinished("Yeah, I'm...") and not unfinished("Yeah, I'm 18.")


def test_lingala_written_in_cyrillic_is_spelled_back():
    from app.language import to_latin
    assert to_latin("Эзали минэне.") == "Ezali minene."
    assert to_latin("Nalingi te, c'est vrai.") == "Nalingi te, c'est vrai."


def test_lingala_gates_accept_how_recognisers_spell_short_answers():
    from app.interview import Interview
    from app.language import adult_answer, command, lingala_commands as ln, yes_no
    for heard, expected in (("Iii, Nandumi.", True), ("E, nandimi ?", True), ("T, Nalingi te!", False),
                            ("T. Matondi.", False), ("Nandimi te.", False), ("Nandumite.", False),
                            ("Nayebi te.", None), ("Eh, kasi nabangi.", None), ("Mpo na nini?", None)):
        assert yes_no(ln(heard)) is expected, heard
    assert command(ln("Tica Masolo.")) == "stop"
    assert adult_answer(ln("Eh, na zali na mbulu tuku misatu na mine.")) is True
    assert adult_answer("Nazali na mbula zomi na mitano") is False
    assert adult_answer("Nazali na mbula zomi na mwambe") is True
    i = Interview(language="ln"); i.start(); i.respond("Iii, Nandumi.")
    assert i.consent is True and i.phase == "eligibility"


@pytest.mark.parametrize("text,expected", [
    ("J'ai trente-quatre ans. Je préfère parler français, s'il vous plaît.", True),
    ("J'ai dix-huit ans", True), ("Oui, j'ai seize ans", False), ("J'ai dix-sept ans", False),
    ("J'ai soixante et onze ans", True), ("J'ai quatre-vingt-dix ans", True),
    ("J'ai douze ou dix-huit ans", None), ("J'ai dix-sept dix-huit ans", None),
])
def test_french_ages_in_words(text, expected):
    from app.language import lingala_commands
    assert adult_answer(text) is expected
    assert adult_answer(lingala_commands(text)) is expected


@pytest.mark.parametrize("text", ["Che! Matondi.", "Chee, matondi.", "Tɛɛ."])
def test_a_drawn_out_te_is_a_refusal(text):
    from app.language import lingala_commands
    assert yes_no(lingala_commands(text)) is False


@pytest.mark.parametrize("text,expected", [
    ("Yes, I am sixteen", False), ("Yes, I'm sixteen years old", False), ("Oui, seize ans", False),
    ("Yes, 16", False), ("Yeah, I'm thirty two", True), ("Yes, I'm over eighteen", True),
    ("Oui, j'ai plus de dix-huit ans", True), ("Oui, j'ai douze ou dix-huit ans", None),
    ("Yes, I turned seventeen last week", False), ("Yes, I am", True), ("Yes", True), ("Oui", True),
    ("No", False), ("No, I'm fifteen", False), ("Yes, I'm the one", True),
])
def test_the_number_decides_not_the_yes(text, expected):
    assert adult_answer(text) is expected


@pytest.mark.parametrize("text,question", [
    ("Not really. I just want my children to be healthy, you know?", False), ("C'est loin, tu sais?", False),
    ("Is it safe for my baby, you know?", True), ("The vaccine is safe, right?", True),
    ("What do you know?", True), ("Why, you know, are you asking?", True),
])
def test_you_know_at_the_end_is_not_a_question(text, question):
    from app.language import asks_question
    assert asks_question(text) is question
