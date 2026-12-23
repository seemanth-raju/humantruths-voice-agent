"""Synthetic scripted participants. No real participant data or credentials."""
from dataclasses import dataclass

@dataclass(frozen=True)
class Scenario:
    language: str
    turns: tuple[str, ...]
    expected_status: str
    interrupt_greeting: bool = False
    min_duration_seconds: int = 0

SCENARIOS = {
    "mixed": Scenario("ln", (
        "Zongela lisusu", "Nandimi", "Nazali na mbula 25",
        "Nabangi ba effets secondaires mpo nazali na mituna.",
        "Je ne connais pas tous les risques et je voudrais plus d'informations.",
        "Parlons Lingala",  # replays the current question; not counted as an answer
        "Ndeko na ngai azalaki na lopitalo.", "Nazali na confiance na monganga.",
        "Parlons français",  # replay trust prompt
        "Je demande au médecin parce que je lui fais confiance.",
        "Transport ezali mpasi mpe mbongo ezali moke.", "Lopitalo ezali mosika mingi na ndako.", "Moto oyo azali kosunga biso azali mosika.", "Te, matondi.",
    ), "completed", True),
    "english": Scenario("en", (
        "please repeat", "yes", "yes", "I worry about side effects.",
        "My sister had a fever and I wanted more information.", "My family discussed vaccines.",
        "I wanted to hear from a nurse.", "I trust my doctor.", "Transport costs money.", "The clinic is far from my house.", "Buses are rare in the afternoon.", "No, that is all.",
    ), "completed", True),
    "refusal": Scenario("ln", ("Nandimi te",), "consent_declined"),
    "minor": Scenario("ln", ("Nandimi", "J'ai 17 ans"), "ineligible"),
    "ambiguous": Scenario("ln", ("Matondi", "Nandimi", "Nazali na mbula 25", "Nalingi kotika"), "withdrawn"),
    "skip": Scenario("fr", ("Oui", "Oui", "Passer", "Passer", "Passer", "Passer", "Non"), "completed"),
}
