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

_NEUTRAL = ("no problem", "pas de probleme", "pas de souci", "likambo te")
_YES_FIRST = {"yes", "yeah", "yep", "oui", "ouais", "ee", "e", "iyo"}
_YES_PHRASES = ("i agree", "i consent", "i do", "i am", "of course", "j accepte", "d accord", "je consens",
                "bien sur", "nandimi", "ndimi", "nazali")
_NO_FIRST = {"no", "nope", "non", "te"}
_REFUSALS = (
    "do not agree", "don t agree", "dont agree", "do not consent", "don t consent", "dont consent",
    "do not want to", "don t want to", "dont want to", "not interested", "i disagree", "i decline",
    "i refuse", "i will not participate", "ne veux pas", "n accepte pas", "pas d accord", "je refuse",
)
_HEDGES = ("not", "maybe", "perhaps", "i think", "i guess", "depends", "but", "peut etre", "pas", "mais",
           "je pense", "je crois", "ca depend", "kasi", "nayebi", "soki")


def yes_no(text):
    """True / False only for a clear answer; None means ask again.

    Deliberately conservative: a hedge, a question or mixed signals never count as
    consent, and a bare negation ("I'm not against it") never counts as refusal.
    """
    t = normalize(text)
    for phrase in _NEUTRAL:
        t = " ".join(re.sub(r"(?<!\w)" + phrase + r"(?!\w)", " ", t).split())
    if not t:
        return None
    words = t.split()
    # Lingala negates with a trailing "te" ("nandimi te", "nazali te").
    negative = (words[0] in _NO_FIRST or words[-1] == "te"
                or any(contains(t, p) for p in _REFUSALS))
    positive = words[0] in _YES_FIRST or any(contains(t, p) for p in _YES_PHRASES)
    if negative:
        return None if positive and words[0] in _YES_FIRST and words[-1] != "te" else False
    if positive and "?" not in text and not any(contains(t, h) for h in _HEDGES):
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


def adult_answer(text):
    t = normalize(text)
    # The number decides, not the "yes" in front of it: "Yes, I'm sixteen" is not an adult.
    t = re.sub(r"^(?:(?:yes|yeah|yep|oui|ouais|ee|no|non|te) )+(?=.*\w)", "", t)
    age = lingala_age(t)
    if age is None:
        age = french_age(t)
    if age is not None:
        return age >= 18
    m = re.fullmatch(r"(?:i am aged |im aged |i am |i m |im |j ai |nazali na mbula |mbula )?(.+?)(?: years old| years| ans| mbula)?", t)
    if m:
        value = m.group(1)
        age = int(value) if re.fullmatch(r"\d{1,3}", value) else english_integer(value)
        age = _FR_NUMBERS.get(value) if age is None else age
        if age is not None:
            return age >= 18 if age <= 120 else None
    numbers = re.findall(r"\d+", t)
    if len(numbers) == 1 and len(numbers[0]) <= 3 and not english_integer(" ".join(w for w in t.split() if w in _UNITS or w in _TENS)):
        return int(numbers[0]) >= 18 if int(numbers[0]) <= 120 else None
    if numbers or any(n < 18 for n in _spoken_numbers(t)):
        return None
    return yes_no(text)

# Withdrawal must never depend on exact wording or on a model. Phrases match anywhere
# in the turn; single-word cues only count in a very short turn, so "they should stop
# the campaign" stays research data.
STOP_PHRASES = (
    "i want to stop", "want to stop", "stop the interview", "stop this interview", "end the interview",
    "end interview", "end this interview", "don t want to continue", "do not want to continue",
    "withdraw my consent", "i withdraw", "want to withdraw", "let s stop", "i m done", "i am done",
    "je veux arreter", "je voudrais arreter", "je souhaite arreter", "je prefere arreter", "on peut arreter",
    "arretez l entretien", "arreter l entretien", "je ne veux plus continuer", "je ne veux pas continuer",
    "je ne veux plus", "je retire mon consentement", "mettre fin",
    "nalingi kotika", "nalingi natika", "nalingi tótika", "nalingi totika", "tokata masolo", "tika masolo",
    "nalingi lisusu te", "nalingi kokoba te", "nakoki kokoba te", "tosukisa awa",
)
STOP_WORDS = {"stop", "quit", "arretez", "arrete", "arretons", "stoppez", "tika", "totika"}
FAREWELL = {"bye", "goodbye", "kende", "tokomonana"}
REPEAT = ("repeat", "please repeat", "what", "sorry", "pardon", "comment", "say that again", "can you repeat",
          "can you repeat that", "could you repeat", "i didn t hear", "i did not hear", "repetez",
          "pouvez vous repeter", "vous pouvez repeter", "je n ai pas entendu", "je n ai pas compris",
          "zongela", "zongela lisusu", "loba lisusu", "nayoki te")
SKIP_PHRASES = (
    "prefer not to answer", "don t want to answer", "do not want to answer", "don t want to talk about",
    "do not want to talk about", "rather not say", "rather not answer", "next question",
    "je prefere ne pas repondre", "je ne veux pas repondre", "je ne veux pas en parler", "question suivante",
    "nalingi koyanola te", "nalingi kolobela yango te", "leka motuna", "motuna mosusu",
)
SKIP_WORDS = {"skip", "next", "pass", "passer", "passons", "leka", "toleka"}


def is_stop(text):
    t = normalize(text)
    words = t.split()
    return (any(contains(t, p) for p in STOP_PHRASES)
            or len(words) <= 4 and any(w in STOP_WORDS for w in words))


def command(text):
    t = normalize(text)
    words = t.split()
    if is_stop(text):
        return "stop"
    # "Bye" may be a real goodbye or a recogniser's guess from noise: confirm, never act on it.
    if len(words) <= 4 and (any(w in FAREWELL for w in words) or contains(t, "au revoir")):
        return "farewell"
    if any(contains(t, p) for p in SKIP_PHRASES) or len(words) <= 3 and any(w in SKIP_WORDS for w in words):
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


def _near(a, b):
    """At most one letter different, missing or extra."""
    if abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    return a[i + 1:] == b[i + 1:] or a[i:] == b[i + 1:] or a[i + 1:] == b[i:]


def lingala_commands(text):
    """Respell a transcript for the consent, age, stop and skip checks only.

    Recognisers spell short Lingala answers by ear ("Iii, Nandumi" for "Ee, nandimi",
    "T. Matondi" for "Te, matondi"). The record keeps what was actually recognised.
    """
    fold = lambda w: re.sub(r"(.)\1+", r"\1", w.replace("qu", "k").replace("c", "k").replace("gui", "gi"))
    words = []
    for word in normalize(text).split():
        plain = fold(word)
        if re.fullmatch(r"i+|e+h?", word):
            words.append("ee")
        elif word in {"t", "teh"} or not words and re.fullmatch(r"te+|che+", word):
            words.append("te")  # "Che! Matondi", "Tɛɛ": a drawn-out "te"
        elif len(plain) >= 8 and plain.endswith("te") and any(_near(plain[:-2], k) for k in _LN_KEYWORDS[:3]):
            words += [next(k for k in _LN_KEYWORDS[:3] if _near(plain[:-2], k)), "te"]
        else:
            words.append(next((k for k in _LN_KEYWORDS if plain == fold(k)
                               or len(k) >= 5 and _near(plain, fold(k))), word))
    said = " ".join(words)
    # A question mark on "nandimi?" is the recogniser's punctuation, not doubt.
    return said + "?" if "?" in text and not ("nandimi" in words and len(words) <= 3) else said
