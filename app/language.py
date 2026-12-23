"""Conservative multilingual gate, withdrawal and command parsing; lexical language evidence."""
import re
import unicodedata

ALIASES = {"eng": "en", "fra": "fr", "fre": "fr", "lin": "ln", "en": "en", "fr": "fr", "ln": "ln"}

_GLUED_TE = re.compile(r"\b((?:na|o|a|to|bo|ba)(?:ndimi|lingi|koki|yebi|zali|yoki))te\b")


def normalize(text):
    text = unicodedata.normalize("NFKD", text.lower().replace("ɛ", "e").replace("ɔ", "o"))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = " ".join(re.sub(r"[^\w\s]", " ", text).split())
    # Recognisers glue the Lingala negation onto its verb ("nalingite" = "nalingi te").
    return _GLUED_TE.sub(r"\1 te", text)

def language_code(value):
    return ALIASES.get(str(value or "").lower().split("-")[0])

def contains(text, phrase):
    return bool(re.search(r"(?<!\w)" + re.escape(normalize(phrase)) + r"(?!\w)", text))

CUES = {
    "ln": ("mbote", "nazali", "nandimi", "ndimi", "ee", "te", "mbula", "makanisi", "mingi", "mpo", "nini", "biso", "ngai", "ndenge", "mangwele", "mingimingi", "matondi", "na yo", "pesa", "elingi", "molangi", "nabangi", "ndako", "mondongo", "nakoki", "nazwaka", "nalingi"),
    "fr": ("oui", "non", "je", "j ai", "j accepte", "vous", "parce que", "il faut", "je suis", "merci", "pas", "effets secondaires", "confiance", "information", "medecin", "transport", "vaccins", "famille", "s il vous plait", "francais"),
    "en": ("yes", "no", "i", "the", "please", "thank", "because", "my", "years old", "doctor", "side effects"),
}

def detect_languages(text, provider_languages=()):
    t = normalize(text)
    scores = {lang: sum(contains(t, word) for word in words) for lang, words in CUES.items()}
    lexical = {lang for lang, score in scores.items() if score >= 1}
    provider = {code for lang in provider_languages if (code := language_code(lang))}
    return sorted(lexical | provider), scores

def requested_language(text):
    t = normalize(text)
    phrases = {
        "fr": ("parlez francais", "parlons francais", "en francais", "parle francais", "parler francais", "switch to french", "speak french", "lobela ngai na francais", "toloba na francais"),
        "ln": ("parlez lingala", "parlons lingala", "en lingala", "parler lingala", "switch to lingala", "speak lingala", "lobela ngai na lingala", "toloba na lingala"),
        "en": ("switch to english", "speak english", "in english please", "parlez anglais"),
    }
    # Do not interpret ordinary mentions of a language as a switch request.
    return next((lang for lang, values in phrases.items() if any(t == normalize(p) or t in {normalize(p)+" s il vous plait", normalize(p)+" please", "please "+normalize(p)} for p in values)), None)

def reply_language(current, text, provider_languages=()):
    explicit = requested_language(text)
    if explicit:
        return explicit, "requested"
    if current == "en":
        return current, None
    _, scores = detect_languages(text, provider_languages)
    provider = {language_code(x) for x in provider_languages}
    # Borrowed words in a Lingala sentence should not cause a language flip.
    if scores["fr"] >= 3 and scores["ln"] == 0 and "ln" not in provider:
        return "fr", "french_turn"
    if scores["ln"] >= 2 and scores["fr"] == 0:
        return "ln", "lingala_turn"
    return current, None

_NEUTRAL = ("no problem", "no worries", "no objection", "no issue", "pas de probleme", "pas de souci", "likambo te")
_YES_FIRST = {"yes", "yeah", "yep", "oui", "ouais", "ee", "e", "iyo"}
# Agreement must be explicit. "I am" and "I do" only count as the whole answer: inside a
# sentence they say nothing ("I am confused", "I do have a question").
_YES_PHRASES = ("i agree", "i do agree", "i consent", "i do consent", "i accept", "of course", "happy to", "glad to",
                "willing to", "go ahead", "fine with me", "okay with me", "ok with me", "fine with that", "okay with that",
                "ok with that", "good with that", "that s fine", "that is fine",
                "that s okay", "that is okay", "j accepte", "d accord", "je consens", "je veux bien", "bien sur",
                "nandimi", "ndimi")
# "Okay" and "it's okay" alone stay out: one is a listening sound, the other can mean "no thanks".
_YES_EXACT = {"i do", "i am", "i will", "nazali", "sure", "absolutely", "definitely", "certainly", "sounds good"}
_BEFORE_YES = re.compile(r"^(?:(?:okay|ok|sure|alright|well|so) )+(?=(?:yes|yeah|yep)\b)")
_NO_FIRST = {"no", "nope", "non", "te"}
_REFUSALS = (
    "do not agree", "don t agree", "dont agree", "do not consent", "don t consent", "dont consent",
    "do not want to", "don t want to", "dont want to", "not interested", "i disagree", "i decline",
    "i refuse", "i will not participate", "ne veux pas", "n accepte pas", "pas d accord", "je refuse",
    # Unable or unwilling, however the sentence begins ("Yes, I can't consent").
    "can t", "cant", "cannot", "can not", "unable", "not able", "won t", "wont", "will not", "refuse", "decline",
    "ne peux pas", "ne peut pas", "ne vais pas", "pas possible", "impossible",
)
# What may follow an opening "yes" and still be plain agreement. Anything else ("Yes, I would
# prefer to leave") is asked again, because no list of refusals is ever complete.
_AGREEABLE = set("""i am m do did will can may we you it is s that this the a to with me my for and all now so just
    please sure okay ok fine good great alright right well absolutely definitely certainly course perfect sounds very
    thanks thank happy glad take part participate join save record answers responses start begin ready let go ahead
    hello hi sir madam ma maam mam man dear would be works cool completely proceed already totally understood older over adult years old one
    merci bien sur tout a fait absolument vous pouvez allez y je j ai suis ca c est va pret prete commencer participer
    volontiers parfait enregistrer mes reponses majeur majeure bonjour madame monsieur
    malamu matondi mingi na nazali nalingi tokoki okoki kobanda kosangana ya solo yo ngai mokolo mbote penza mpenza
    """.split()) | _YES_FIRST
# Asking to know more first is not agreement ("Yes, tell me more").
_ASKS_MORE = re.compile(
    r"\b(?:more|tell me|explain|what|why|how|who|which|information|info|details|understand|clarify|"
    r"plus d|dites moi|expliquez|explique|expliquer|pourquoi|comment|quoi|qui|renseignements|comprendre|"
    r"limbola|limbwela|koyeba|nini|ndenge nini|nani)\b")
# Doubt, a condition or a question in the same breath: ask again instead of assuming.
_HEDGES = ("not", "maybe", "perhaps", "i think", "i guess", "depends", "but", "if", "unless", "only", "first",
           "before", "wait", "confused", "unsure", "uncomfortable", "hesitant", "worried", "afraid", "question", "minor",
           "inquiet", "inquiete", "peur", "nabangi", "don t know",
           "dont know", "peut etre", "pas", "mais", "si", "avant", "d abord", "je pense", "je crois", "ca depend",
           "mineur", "mineure", "kasi", "nayebi", "soki", "liboso")
# What a trailing "te" can refuse: I agree, I want, I can, I am pleased to.
_REFUSABLE = {"nandimi", "nandima", "nalingi", "nakoki", "nakolinga", "nasepeli", "ndimi"}


# "Uh, yes" is a yes. "Uh-uh", "mm-mm" and "uh-huh" mean something themselves, so they stay.
# So does a hesitation at the end ("Yes, um..."): the answer may not be finished.
_MEANT_HUM = re.compile(r"\b(?:uh+\W*(?:uh+|huh)|(?:m{2,}|h+m+)\W*(?:m{2,}|h+m+))\b", re.I)
_OPENING_FILLERS = re.compile(r"^(?:\W*\b(?:uh+|um+|erm?|euh+|hum|h+m+|m{2,}|ah+|oh+)\b[\s,.\u2026-]*)+(?=\w)", re.I)
_INNER_FILLERS = re.compile(r"(?<=\w)[\s,.\u2026-]+(?:(?:uh+|um+|erm|euh+)\b[\s,.\u2026-]+)+(?=\w)", re.I)


def without_fillers(text):
    """A consent or age answer without its hesitation sounds."""
    if _MEANT_HUM.search(text):
        return text
    return _INNER_FILLERS.sub(" ", _OPENING_FILLERS.sub("", text))


def yes_no(text):
    """True / False only for a clear answer; None means ask again.

    Deliberately conservative: a hedge, a condition, a question or mixed signals never
    count as agreement, and a bare negation ("I'm not against it") never counts as refusal.
    """
    text = without_fillers(text)
    t = normalize(text)
    for phrase in _NEUTRAL:
        t = " ".join(re.sub(r"(?<!\w)" + phrase + r"(?!\w)", " ", t).split())
    t = _BEFORE_YES.sub("", t)   # "Okay, yes"
    if not t:
        return None
    # "I don't know" / "I didn't understand" end in the Lingala negator but refuse nothing.
    if re.search(r"\b(?:nayebi|nasosoli|nasosolaki|nayoki|nayokaki)\b(?: \w+){0,2} te\b|\bdon t (?:know|understand)\b"
                 r"|\bne (?:sais|comprends) pas\b", t):
        return None
    words = t.split()
    core = list(words)
    while core and core[0] in _YES_FIRST:
        core.pop(0)
    while core and core[-1] in _YES_FIRST:
        core.pop()
    # Lingala negates with a trailing "te" ("nandimi te", "nazali te").
    # A misheard verb before "te" is asked again: a call must not end on words nobody understood.
    refused = words[-1] == "te" and (set(words) == {"te"} or words[-2] == "nazali"
                                    or bool(_REFUSABLE & set(words)))
    negative = (words[0] in _NO_FIRST or refused or any(w in {"no", "nope", "non"} for w in words)
                or any(contains(t, p) for p in _REFUSALS))
    positive = (words[0] in _YES_FIRST and all(w in _AGREEABLE for w in words) or " ".join(core) in _YES_EXACT
                or any(contains(t, p) for p in _YES_PHRASES))
    if negative:
        return None if words[0] in _YES_FIRST and words[-1] != "te" else False
    if positive and "?" not in text and not any(contains(t, h) for h in _HEDGES) and not _ASKS_MORE.search(t):
        return True
    return None


_UNITS = dict(zip("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(), range(20)))
_TENS = dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10)))


def english_integer(text):
    """Parse a single unambiguous integer (zero through 120), never a range."""
    words = text.split()
    if not words:
        return None
    if words[:2] == ["one", "hundred"]:
        tail = words[2:]
        if tail[:1] == ["and"]:
            tail = tail[1:]
            if not tail:
                return None
        remainder = english_integer(" ".join(tail)) if tail else 0
        return 100 + remainder if remainder is not None and 0 <= remainder <= 20 else None
    if len(words) == 1:
        return _UNITS.get(words[0], _TENS.get(words[0]))
    if len(words) == 2 and words[0] in _TENS and 1 <= _UNITS.get(words[1], 0) <= 9:
        return _TENS[words[0]] + _UNITS[words[1]]
    return None


_LN_UNITS = {"moko": 1, "mibale": 2, "misato": 3, "minei": 4, "mitano": 5, "motoba": 6, "sambo": 7,
             "nsambo": 7, "mwambe": 8, "libwa": 9}


def lingala_age(t):
    """Age spelled in Lingala after "mbula" (years), or None. "Nazali na mbula zomi na mitano"
    is fifteen, and must not pass as adult because it starts with "nazali" (I am)."""
    words = t.split()
    if "mbula" not in words:
        return None
    words = [w for w in words[words.index("mbula") + 1:] if w != "na"]
    if words[:1] in (["tuku"], ["ntuku"]) and len(words) > 1 and words[1] in _LN_UNITS:
        return 10 * _LN_UNITS[words[1]] + (_LN_UNITS.get(words[2], 0) if len(words) > 2 else 0)
    if words[:1] == ["zomi"]:
        return 10 + (_LN_UNITS.get(words[1], 0) if len(words) > 1 else 0)
    return _LN_UNITS.get(words[0]) if words else None


def _french_numbers():
    ones = "un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize".split()
    ones += ["dix sept", "dix huit", "dix neuf"]
    table = {w: n for n, w in enumerate(ones, 1)}
    tens = {20: "vingt", 30: "trente", 40: "quarante", 50: "cinquante", 60: "soixante", 80: "quatre vingt"}
    for base, word in tens.items():
        table[word] = base
        for n, unit in enumerate(ones if base >= 60 else ones[:9], 1):
            table[f"{word} {unit}"] = base + n
            table[f"{word} et {unit}"] = base + n
    table["quatre vingts"] = 80
    return table


_FR_NUMBERS = _french_numbers()


def french_age(t):
    """Age spelled in French ("j'ai trente-quatre ans"), or None if absent or not one clear number."""
    ages = {_FR_NUMBERS.get(m) for m in re.findall(r"\bj ai ((?:\w+ ){1,5}?)ans\b", t.replace("  ", " ")) for m in [m.strip()]}
    return ages.pop() if len(ages) == 1 else None


def _spoken_numbers(t):
    """Every number spelled in English or French, longest match first. "one"/"un" are ignored."""
    words, found, i = t.split(), [], 0
    while i < len(words):
        for size in (4, 3, 2, 1):
            phrase = " ".join(words[i:i + size])
            value = _FR_NUMBERS.get(phrase, english_integer(phrase))
            if value is not None and i + size <= len(words):
                if phrase not in {"one", "un"}:
                    found.append(value)
                i += size
                break
        else:
            i += 1
    return found


def _with_digits(t):
    """Spoken English and French numbers, and Lingala eighteen, written as digits."""
    words, out, i = t.split(), [], 0
    while i < len(words):
        for size in (4, 3, 2, 1):
            phrase = " ".join(words[i:i + size])
            value = _FR_NUMBERS.get(phrase, english_integer(phrase)) if i + size <= len(words) else None
            if value is not None and (phrase not in {"one", "un"} or out and out[-1].isdigit()):
                out.append(str(value))   # "one" alone is a pronoun; after a number it is a digit
                i += size
                break
        else:
            out.append(words[i])
            i += 1
    return re.sub(r"\bzomi na mwambe\b", "18", " ".join(out))


_ME = r"\b(?:i am|i m|im|i ve|i have|i turned|i just turned|j ai|je suis|nazali|ngai)\b"
_SOMEONE_ELSE = re.compile(
    r"\b(?:my|his|her|their|our|mon|ma|mes|sa|ses|leur)\s+\w+(?:\s+\w+)?\s+(?:is|are|was|has|turned|a|est|ont|aura)\b"
    r"|\b(?:he|she|they|il|elle|ils|elles)\s+(?:is|are|was|has|turned|s|a|est|ont)\b|\bmwana na ngai\b|\bazali\b")
_NEGATOR = re.compile(r"\b(?:not|no longer|never|pas|ne suis plus|n est plus)\s+(?:\w+\s+){0,2}$")
_NOT_YET = re.compile(r"\bnot\b.*\byet\b|\bnot quite\b|\bpas encore\b|\bnaino\b.*\bte\b")
_SOON = re.compile(r"\b(?:turning|turn|turns|will be|ll be|going to be|gonna be|about to be|almost|nearly|soon|"
                   r"presque|bientot|vais avoir|aurai|pene)\b")
_AGE_THEN = re.compile(r"\b(\d{1,3}) (?:next|tomorrow|soon|in a|in \d+|le mois prochain|la semaine prochaine|"
                       r"l annee prochaine|demain|bientot|lobi)\b")
_UNDER = re.compile(r"\b(?:under|below|younger than|less than|moins de|en dessous de|nse ya)"
                    r"(?: the age of| l age de| mbula)? ?(\d{1,3})?\b|\bunder ?age\b")
_MINOR = re.compile(r"\b(?:minor|mineur|mineure)\b|\b(?:i am|i m|im|je suis|nazali)(?: still| just| only| encore)?"
                    r"(?: a| an| un| une)? (?:child|kid|teenager|enfant|adolescent|adolescente|mwana)\b")
_OVER = re.compile(r"\b(?:over|above|older than|more than|at least|past|plus de|au moins|au dessus de) (\d{1,3})\b"
                   r"|\b(\d{1,3}) (?:or|and|ou|et|to) (?:older|over|above|more|up|plus|koleka)\b|\b(\d{1,3}) plus\b")
_ADULT = re.compile(r"\b(?:adult|adulte|majeur|majeure|grown up|of age|mokolo)\b")
_FILLER = r"(?:already |now |just |only |actually |really |deja |seulement |juste )*"
_MY_AGE = re.compile(r"\b(?:i am|i m|im|i turned|i just turned|i became|aged|age is|j ai|j ai eu|nazali na mbula|mbula) "
                     + _FILLER + r"(\d{1,3})\b|\b(\d{1,3}) (?:years old|year old|years|yrs|ans|mbula)\b")
_BARE_AGE = re.compile(r"(?:i am aged |im aged |i am |i m |im |j ai |nazali na mbula |mbula |my age is |age )?" + _FILLER
                       + r"(\d{1,3})(?: years old| year old| years| ans| an| mbula)?(?: now| already| deja| old)?")


_UNSURE_AGE = re.compile(r"\b(?:think|guess|maybe|perhaps|probably|possibly|might|may be|about|around|roughly|"
                         r"approximately|not sure|unsure|don t know|suppose|crois|pense|peut etre|environ|a peu pres|"
                         r"probablement|sais pas|ntango mosusu|nakanisi|nayebi)\b")


def adult_answer(text):
    """True (18 or older), False (younger) or None (ask again). Eligibility is granted
    only when nothing in the answer says otherwise: an age below 18 beats "I'm an adult",
    and doubt ("I think I'm 18") or any other number below 18 is asked again."""
    text = without_fillers(text)
    result = _adult_answer(text)
    if result is True:
        d = _with_digits(normalize(text))
        ages = [int(n) for n in re.findall(r"\d+", d)] + [a for a in [lingala_age(normalize(text))] if a is not None]
        if _UNSURE_AGE.search(d) or any(a < 18 for a in ages):
            return None
    return result


def _adult_answer(text):
    """True (18 or older), False (younger) or None (ask again).

    Order matters: what they say about their age beats any number in the sentence, and a
    number beats a "yes". "I'm under 18", "I'm 18 next month" and "Yes, I'm sixteen" are
    all no; "my son is 18" and "I'm not 18" are not answers.
    """
    t = normalize(text)
    refused = bool(re.match(r"(?:no|nope|non|te)\b", t))
    # The number decides, not the "yes" in front of it: "Yes, I'm sixteen" is not an adult.
    t = re.sub(r"^(?:(?:yes|yeah|yep|oui|ouais|ee|no|nope|non|te) )+(?=.*\w)", "", t)
    d = _with_digits(t)
    numbers = [int(n) for n in re.findall(r"\d+", d)]
    negated = lambda m: bool(_NEGATOR.search(d[:m.start()])) or d.endswith(" te")
    if _SOMEONE_ELSE.search(d) and not re.search(_ME, d.replace("na ngai", "")):
        return None                                  # "My son is 18" is not their own age
    if _NOT_YET.search(d):                           # "I'm not 18 yet", "pas encore majeur"
        return False if 18 in numbers or _ADULT.search(d) else None
    if _SOON.search(d) or _AGE_THEN.search(d):       # "turning 18", "18 next month"
        return (numbers[0] > 18) if len(numbers) == 1 else None
    # An age they state for themselves comes before any description: "I'm an adult, I'm 17".
    # Another number of 18 or more in the same breath ("17 or 18") is asked again.
    stated = [int(g) for m in _MY_AGE.finditer(d) if not re.search(r"\b(?:not|pas|never|jamais)\s+$", d[:m.start()])
              for g in m.groups() if g]
    if lingala_age(t) is not None:
        stated.append(lingala_age(t))
    if any(a < 18 for a in stated) and not d.endswith(" te"):
        return False if all(n < 18 for n in numbers + stated) else None
    m = _UNDER.search(d)
    if m:
        limit = int(m.group(1)) if m.group(1) else 18
        if negated(m):
            return True if limit == 18 else None     # "I'm not under 18"
        return False if limit <= 18 else None        # "under 30" says nothing about 18
    m = _MINOR.search(d)
    if m:
        return bool(negated(m))
    m = _OVER.search(d)
    if m:
        limit = int(next(g for g in m.groups() if g))
        if negated(m):
            return False if limit == 18 else None
        return True if 18 <= limit <= 120 else None
    m = _ADULT.search(d)
    if m:
        return not negated(m)
    if numbers and (d.endswith(" te") or re.search(r"\b(?:not|never|pas|jamais)\b", d)):
        return None                                  # "I'm not 18": younger or older?
    age = lingala_age(t)
    if age is None and len(numbers) == 1:
        m = _MY_AGE.search(d)
        if m or _BARE_AGE.fullmatch(d) or len(d.split()) <= 3:
            age = numbers[0]
    if age is not None:
        if age > 120 or (refused and age >= 18):     # "No, I'm 25" contradicts itself
            return None
        return age >= 18
    if numbers:
        return None                                  # several numbers, or a number about something else
    return yes_no(text)

# Withdrawal must never depend on exact wording or on a model. Phrases match anywhere
# in the turn; single-word cues only count in a very short turn, so "they should stop
# the campaign" stays research data.
_END_NOUN = (r"(?:call|interview|conversation|recording|survey|session|study|discussion|appel|entretien|"
             r"enregistrement|etude|masolo|telefone)")
_STOP_EXPLICIT = re.compile(
    r"\b(?:end|stop|terminate|quit|leave|cancel|arreter|arretez|arretons|arrete|terminer|terminez|terminons|couper|"
    r"coupez|stopper|stoppez|kata|tokata|kokata|tika|totika|kotika|sukisa|tosukisa)\b (?:\w+ ){0,2}" + _END_NOUN + r"\b"
    r"|\bstop (?:\w+ )?recording\b|\bhang up\b|\braccroch\w*\b|\bwithdraw my consent\b|\bi withdraw\b"
    r"|\bwant to withdraw\b|\bretire mon consentement\b|\bmettre fin\b|\bend interview\b"
    r"|\bnalingi lisusu te\b|\b(?:nalingi|nakoki) (?:lisusu )?kokoba (?:lisusu )?te\b|\btosukisa awa\b")
# "I don't wish to continue" ends the call; "I don't want to continue vaccinating my kids" is
# an answer. What follows decides, and it must be the participant speaking for themselves.
_NOT_CONTINUING = re.compile(
    r"\bi (?:really |just )?(?:(?:don t|dont|do not) (?:really )?(?:want|wish|care|feel able) to|"
    r"no longer (?:want|wish) to|(?:d|would) (?:rather|prefer) not(?: to)?|prefer not to|can t|cannot|can not|won t|will not) "
    r"(?:continue|go on|carry on|keep going)\b"
    r"|\bi (?:(?:want|wish|need) to|(?:d|would) like to) discontinue\b"
    r"|\bje ne (?:veux|souhaite|desire|peux) (?:plus|pas) continuer\b"
    r"|\bje prefere(?:rais)? ne (?:pas|plus) continuer\b")
# These say it only when nothing else follows: "I want to leave the village" is an answer.
_LEAVING = re.compile(r"\bi (?:(?:don t|dont|do not) want to do (?:this|it) any ?more|"
                      r"(?:(?:want|wish) to|(?:d|would) like to) leave)\b"
                      r"|\bje (?:veux|voudrais|souhaite) partir\b")
# "I don't want to stop" is the opposite of a withdrawal.
_STOP_NEGATED = re.compile(
    r"\b(?:don t|dont|do not|never|didn t|did not|won t|wouldn t|not) "
    r"(?:(?:really|actually|want|wish|mean|need|going|trying|like|have|asking|planning|intend) )*(?:to )?"
    r"(?:stop|quit|end|withdraw)\b"
    r"|\b(?:ne|n) (?:\w+ ){0,2}pas (?:\w+ ){0,2}(?:arreter|stopper|terminer)\b"
    r"|\b(?:kotika|natika|totika)(?: masolo)?(?: oyo)? te\b")
# Phrases that end in the verb: what follows decides. "I want to stop" is a withdrawal,
# "I want to stop taking vaccines" is an answer.
STOP_PHRASES = (
    "i want to stop", "want to stop", "like to stop", "wish to stop", "need to stop", "have to stop",
    "can we stop", "could we stop", "let s stop", "let us stop", "i m done", "i am done", "i quit",
    "je veux arreter", "je voudrais arreter", "je souhaite arreter", "je prefere arreter", "on peut arreter",
    "on arrete", "je veux stopper", "je ne veux plus",
    "nalingi kotika", "nalingi natika", "nalingi totika",
)
_POLITE_PHRASES = ("right now", "tout de suite", "s il vous plait", "s il te plait", "thank you", "for now")
_POLITE = {"now", "here", "please", "today", "thanks", "sir", "madam", "immediately", "there", "ok", "okay", "sorry",
           "this", "that", "it", "all", "maintenant", "ici", "merci", "svp", "la", "sasaipi", "sikoyo", "awa", "boye",
           "oyo", "yes", "no", "oui", "non", "ee", "te", "i", "we", "let", "s", "us", "can", "just", "je", "on",
           "to", "want", "anymore", "any", "more", "longer", "further", "with", "and", "plus", "avec", "ca"}
_ABOUT_THE_CALL = {"call", "interview", "conversation", "recording", "survey", "session", "study", "discussion",
                   "questions", "appel", "entretien", "enregistrement", "etude", "masolo", "telefone", "mituna",
                   "talking", "answering", "asking", "participating", "speaking", "parler", "repondre", "participer",
                   "enregistrer", "kosolola", "koyanola"}
_OTHER_ACTIVITY = {"vaccine", "vaccines", "vaccination", "vaccinations", "vaccin", "vaccins", "vaccination", "shot",
                   "shots", "injection", "injections", "mangwele", "piqure", "piqures", "medicine", "medication",
                   "medicament", "medicaments", "treatment", "traitement", "kisi", "de", "d", "les", "des", "le",
                   "prendre", "kozwa", "komela"}


def _what_follows(words):
    """'confirmed' if the rest is about ending the call, None if it is about something
    else, 'possible' if it is not clear."""
    rest = " ".join(words)
    for phrase in _POLITE_PHRASES:
        rest = rest.replace(phrase, " ")
    words = rest.split()[:6]
    if any(w in _ABOUT_THE_CALL for w in words):
        return "confirmed"
    if any(w in _OTHER_ACTIVITY or (w.endswith("ing") and len(w) > 4) for w in words):
        return None
    return "confirmed" if all(w in _POLITE for w in words) else "possible"


def withdrawal(text):
    """'confirmed' (end now), 'possible' (ask them) or None.

    Never depends on a model. A clear request ends the interview at once, in any phase;
    an unclear one is confirmed with the participant; talking about stopping something
    else ("they should stop the campaign") stays research data.
    """
    t = normalize(text)
    if _STOP_NEGATED.search(t):
        # Only the negated part is set aside: "We never stop working. Please end this call."
        # still ends the call, "I don't want to stop the interview" still does not.
        rest = " ".join((_STOP_NEGATED.sub(" | ", t)).split())
        rest = re.sub(r"\| (?:(?:or|and|nor|ou|ni|et) (?:to )?(?:stop|quit|end|withdraw|arreter|stopper|terminer)\b ?)+", "| ", rest)
        return max((withdrawal(part) for part in rest.split("|") if part.strip()),
                   key=lambda v: (v == "confirmed", v == "possible"), default=None)
    words = t.split()
    if _STOP_EXPLICIT.search(t):
        return "confirmed"
    found = _NOT_CONTINUING.search(t)
    if found:
        after = t[found.end():].replace("taking part", "participating").split()
        verdict = _what_follows(after)
        # "continue to work", "continuer à vacciner": something else they do.
        return None if verdict == "possible" and after[0] in {"to", "a"} else verdict
    found = _LEAVING.search(t)
    if found and _what_follows(t[found.end():].split()) == "confirmed":
        return "confirmed"
    for phrase in STOP_PHRASES:
        found = re.search(r"(?<!\w)" + phrase + r"(?!\w)", t)
        if found:
            return _what_follows(t[found.end():].split())
    if len(words) <= 4 and any(w in STOP_WORDS for w in words):
        return _what_follows([w for w in words if w not in STOP_WORDS])
    return None


_CONTINUE = re.compile(r"\b(?:continue|continuer|continuons|continuez|keep going|go on|carry on|tokoba|kokoba|koba)\b")


def wants_to_continue(text):
    t = normalize(text)
    return bool(_CONTINUE.search(t)) and withdrawal(text) is None and not re.search(r"\b(?:not|don t|dont|pas)\b", t)


STOP_WORDS = {"stop", "quit", "arretez", "arrete", "arretons", "stoppez", "tika", "totika"}
FAREWELL = {"bye", "goodbye", "kende", "tokomonana"}
REPEAT = ("repeat", "please repeat", "what", "sorry", "pardon", "comment", "say that again", "can you repeat",
          "can you repeat that", "could you repeat", "i didn t hear", "i did not hear", "repetez",
          "pouvez vous repeter", "vous pouvez repeter", "je n ai pas entendu", "je n ai pas compris",
          "zongela", "zongela lisusu", "loba lisusu", "nayoki te")
SKIP_PHRASES = (
    "prefer not to answer", "don t want to answer", "do not want to answer", "don t want to talk about",
    "do not want to talk about", "rather not say", "rather not answer", "rather not talk about", "rather not discuss",
    "prefer not to talk about", "prefer not to say", "next question",
    "je prefere ne pas repondre", "je ne veux pas repondre", "je ne veux pas en parler", "je prefere ne pas en parler", "question suivante",
    "nalingi koyanola te", "nalingi kolobela yango te", "leka motuna", "motuna mosusu",
)
# "They don't want to talk about it" describes someone else: an answer, not a skip.
_OTHERS = re.compile(r"\b(?:they|he|she|people|who|some|many|others|everyone|husband|wife|mother|father|law|family|"
                     r"parents|neighbors?|neighbours?|friends?|nurses?|doctors?|children)\b")
# A direct request: "Please skip this question", "Can we move on?", "Passez cette question".
_SKIP_REQUEST = re.compile(
    r"\b(?:please|can we|could we|can you|could you|shall we|let s|let us|i want to|i d like to|i would like to|"
    r"i wish to|want to|pouvez vous|peut on|on peut|je veux|je voudrais|j aimerais|nalingi|tokoki) "
    r"(?:just |please |maybe )?(?:skip|pass|move on|passer|sauter|koleka|toleka)\b"
    r"|\b(?:skip|passez|passons|sautez|sautons|leka|toleka) (?:it|(?:this|that|the|to the|cette|la|a la|motuna)"
    r"(?: next| prochaine)?(?: one| question| part| topic| suivante| oyo)?)(?= please| now| for now| s il| svp|$)")
SKIP_WORDS = {"skip", "next", "pass", "passer", "passons", "leka", "toleka"}


def is_stop(text):
    return withdrawal(text) == "confirmed"


def command(text):
    t = normalize(text)
    words = t.split()
    leaving = withdrawal(text)
    if leaving:
        return "stop" if leaving == "confirmed" else "stop_maybe"
    # "Bye" may be a real goodbye or a recogniser's guess from noise: confirm, never act on it.
    if len(words) <= 4 and (any(w in FAREWELL for w in words) or contains(t, "au revoir")):
        return "farewell"
    asked = _SKIP_REQUEST.search(t)
    if asked and not _OTHERS.search(t[:asked.start()]):
        return "skip"
    if any(contains(t, p) and not _OTHERS.search(t.split(p)[0]) for p in SKIP_PHRASES) or len(words) <= 3 and any(w in SKIP_WORDS for w in words):
        return "skip"
    exact = {normalize(v) for v in REPEAT}
    if t in exact or len(words) <= 7 and any(contains(t, v) for v in exact if " " in v or v in {"repeat", "repetez", "zongela"}):
        return "repeat"
    return None


def minimal(text):
    """A bare acknowledgement carries no research content."""
    return normalize(text) in {"oui", "ee", "yes", "ok", "okay", "merci", "matondi", "non", "te", "no", "d accord"}


THEMES = {
    "safety": ("safe","side effect","side effects","risk","risks","harm","scared","fear","securite","effets secondaires","risque","peur","danger","nsomo","nabangi","kobanga"),
    "trust": ("trust","doctor","nurse","government","hospital","confiance","medecin","infirmier","hopital","monganga","ndako ya monganga","bondimi"),
    "access": ("cost","travel","distance","transport","clinic","money","cout","argent","loin","clinique","mbongo","mosika"),
    "information": ("information","news","social media","rumor","rumour","informations","rumeur","reseaux sociaux","nsango","sango"),
    "experience": ("family","friend","child","experience","famille","enfant","ami","libota","ndeko","mwana"),
}
def themes(text):
    t=normalize(text)
    return [name for name, words in THEMES.items() if any(contains(t,w) for w in words)]


# Phrases speech recognisers commonly produce from noise or the bot's own voice.
NOISE = {"thank you", "thanks", "thank you very much", "thank you so much", "you", "bye bye", "merci beaucoup"}


def likely_echo_or_noise(text, assistant_text, *, closing=False, overlapped=True):
    """True when a transcript is probably not the participant: a stock noise phrase,
    or, when the speech began while the bot was talking, mostly the bot's own words.
    Participants often reuse the question's words in a real answer, so overlap only
    counts as echo for speech that overlapped the bot."""
    t = normalize(text)
    if not t:
        return True
    if t in NOISE and not closing:
        return True
    heard = [w for w in t.split() if len(w) > 2]
    said = {w for w in normalize(assistant_text or "").split() if len(w) > 2}
    return overlapped and len(heard) >= 3 and sum(w in said for w in heard) / len(heard) >= 0.7


_LEADING_NOISE = re.compile(r"^\s*(thank you|thanks|mm+|mhm|mm hm)[.!,]?\s+(?=\S)", re.I)


_HUM = re.compile(r"(?:^|(?<=\s))(?:m+[\s-]*h+m+|mhm)\b[.,!]*(?:\s+(?:\.\.\.|…))?\s*", re.I)


def without_hums(text):
    """Drop "Mm-hmm" from inside a longer answer. The recogniser invents it at pauses; on
    its own it may be a real yes, so then it stays."""
    kept = " ".join(_HUM.sub("", text).split())
    return kept if normalize(kept) and kept != " ".join(text.split()) else text


def strip_leading_noise(text):
    """Recognisers often turn the bot's own "Mm-hm" or line noise into a leading
    "Thank you." in front of the real answer. Drop it when an answer follows."""
    cleaned = _LEADING_NOISE.sub("", text, count=1)
    return cleaned if len(cleaned.split()) >= 2 else text


DANGLING = {
    "and", "but", "so", "because", "like", "the", "a", "an", "to", "that", "is", "was", "of", "with", "um", "uh",
    "or", "for", "my", "this", "when", "if", "then", "going", "would", "we", "i", "it", "they",
    "et", "mais", "parce", "que", "donc", "de", "le", "la", "les", "un", "une", "euh", "pour", "avec", "quand", "si",
    "mpe", "kasi", "po", "mpo", "na", "ya", "to", "soki", "ntango", "pona",
}


def unfinished(text):
    """True when a transcript reads like a thought still in progress: it trails off on a
    joining word, or the recogniser did not close the sentence."""
    stripped = text.strip()
    words = normalize(stripped).split()
    if not words:
        return False
    return words[-1] in DANGLING or stripped.endswith(("...", "…")) or stripped[-1] not in ".?!"


_TAGS = {"you know", "right", "okay", "ok", "yeah", "n est ce pas", "non", "hein", "boye te"}
_ABOUT = re.compile(r"\b(who|qui|nani)\b.*\b(you|vous|yo|bino|this|behind)\b|\bwhat (do|are) you\b|\bwhat is this\b|"
                    r"\bwhy\b.*\b(ask|asking|question|questions|you|this|need)\b|\bpourquoi\b.*\b(vous|questions?|cela|ca)\b|"
                    r"\bmpo na nini\b|\b(my|mes|your) (answers?|data|responses?|reponses?)\b|\b(robot|human|real person|ai)\b")


_FILLER_TAGS = {"you know", "you see", "tu sais", "vous savez", "tu vois", "vous voyez", "hein", "oyebi"}
_QUESTION_START = re.compile(r"(?:so |and |but |et |mais )?(?:who|what|why|when|where|how|is|are|do|does|did|can|could|will|"
                             r"should|would|qui|que|quoi|pourquoi|quand|comment|est ce|nani|nini|mpo na nini)\b")


def asks_question(text):
    """The participant's turn ends by asking the interviewer something ("..., right?" does not count)."""
    last = [p for p in re.split(r"(?<=[.!?])\s+", text.strip()) if p][-1:]
    if not last or not last[0].endswith("?") or normalize(last[0]) in _TAGS:
        return False
    # "I just want them to be healthy, you know?" is a statement; "It is safe, right?" is not.
    head, comma, tail = last[0].rpartition(",")
    return not (comma and normalize(tail) in _FILLER_TAGS and not _QUESTION_START.match(normalize(head)))


def asks_about_interview(text):
    return bool(_ABOUT.search(normalize(text)))


def statements(text):
    """What is left of a turn once the questions are taken out."""
    return " ".join(p for p in re.split(r"(?<=[.!?])\s+", text.strip()) if not p.endswith("?"))


# Phrases the recogniser inserts where a speaker hesitates. "Amen" and "wow" are only
# treated this way in English: a Lingala speaker may well mean them.
_STRAY = {"thank you", "thanks", "thank you very much", "thank you so much"}


def stray_segment(text, language):
    """A whole recogniser segment that is only a stock phrase, not part of a sentence."""
    t = normalize(text)
    return t in _STRAY or language == "en" and t in {"amen", "wow"}


_CYRILLIC = dict(zip("абвгдежзийклмнопрстуфхцчшщъыьэюяіїєґў",
                     ("a b v g d e j z i y k l m n o p r s t u f h ts tsh sh sh _ i _ e yu ya i yi e g w").split()))


def to_latin(text):
    """ElevenLabs sometimes writes Lingala phonetically in Cyrillic ("Эзали минэне").
    The sounds are right, so spell them back in Latin letters."""
    if not re.search(r"[\u0400-\u04ff]", text):
        return text
    out = []
    for c in text:
        latin = _CYRILLIC.get(c.lower(), c).replace("_", "")
        out.append(latin.capitalize() if c.isupper() else latin)
    return "".join(out)


_LN_KEYWORDS = ("nandimi", "nalingi", "nazali", "masolo", "motuna", "matondi", "kotika", "totika", "koyanola",
                "lisusu", "zongela", "mbula", "misato", "mibale", "minei", "mitano", "motoba", "sambo", "mwambe",
                "libwa", "zomi", "tuku", "tika", "leka")


_LN_AS_HEARD = {"azali", "ozali", "tozali", "bazali"}
_CONTRACTED = {"don", "can", "won", "isn", "aren", "didn", "doesn", "wasn", "weren", "couldn", "wouldn",
               "shouldn", "haven", "hasn", "ain"}


def _near(a, b):
    """At most one letter different, missing or extra."""
    if abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    return a[i + 1:] == b[i + 1:] or a[i:] == b[i + 1:] or a[i + 1:] == b[i:]


def _word_breaks(words):
    """Undo word breaks heard in the wrong place: "Naye bi, te" is "Nayebi te" (I don't
    know, not a refusal) and "nambula zomi nansambo" is "na mbula zomi na nsambo" (17)."""
    known = {"nayebi", "nandimi", "nalingi", "nazali", "nasosoli", "mbula", *(u for u in _LN_UNITS if len(u) > 4)}
    out, i = [], 0
    while i < len(words):
        size = next((n for n in (4, 3, 2, 1)
                     if i + n <= len(words) and "".join(words[i:i + n]).replace("aie", "aye") in known), 0)
        if size:
            out.append("".join(words[i:i + size]).replace("aie", "aye"))
        elif words[i].startswith("na") and words[i][2:] in {"mbula", "tuku", "ntuku", "zomi", *_LN_UNITS}:
            out += ["na", words[i][2:]]
        elif words[i][:4] in {"tuku", "tucu"} and words[i][4:] in _LN_UNITS:   # "tukumisato": tuku misato
            out += ["tuku", words[i][4:]]
        else:
            out.append(words[i])
        i += size or 1
    return out


def lingala_commands(text):
    """Respell a transcript for the consent, age, stop and skip checks only.

    Recognisers spell short Lingala answers by ear ("Iii, Nandumi" for "Ee, nandimi",
    "T. Matondi" for "Te, matondi"). The record keeps what was actually recognised.
    """
    fold = lambda w: re.sub(r"(.)\1+", r"\1", w.replace("qu", "k").replace("c", "k").replace("gui", "gi"))
    words = []
    heard = _word_breaks(normalize(text).split())
    for word in heard:
        plain = fold(word)
        # "Iii" is "Ee" spelt by ear; a lone "I" in front of a sentence is English "I".
        if re.fullmatch(r"e+h?|ii+", word) or word == "i" and len(heard) <= 2:
            words.append("ee")
        elif word in _LN_AS_HEARD:
            words.append(word)   # "azali" (he/she is) must not become "nazali" (I am)
        elif (word in {"t", "teh"} and not (words and words[-1] in _CONTRACTED)
              or not words and re.fullmatch(r"te+|che+", word)):
            words.append("te")  # "Che! Matondi", "Tɛɛ": a drawn-out "te"; not the t of "don't"
        elif len(plain) >= 8 and plain.endswith("te") and any(_near(plain[:-2], k) for k in _LN_KEYWORDS[:3]):
            words += [next(k for k in _LN_KEYWORDS[:3] if _near(plain[:-2], k)), "te"]
        else:
            words.append(next((k for k in _LN_KEYWORDS if plain == fold(k)
                               or len(k) >= 5 and _near(plain, fold(k))), word))
    said = " ".join(words)
    # A question mark on "nandimi?" is the recogniser's punctuation, not doubt.
    return said + "?" if "?" in text and not ("nandimi" in words and len(words) <= 3) else said
