"""Versioned, reviewable interview guide: research objectives and the fixed prompts.

Fixed prompts cover everything that must not vary (consent, eligibility, withdrawal,
silence, close) and are the fallback when the LLM interviewer is unavailable.
Lingala wording is a draft for native review.
"""

# Objective id -> what the researcher wants to learn. The id is also the key of the
# reviewed opening question for that objective in every language.
OBJECTIVES = {
    "perceptions": "What the participant personally thinks and feels about vaccines, in their own words.",
    "experiences": "Concrete experiences, their own or of people close to them, that shaped those views.",
    "trust": "Who and what they rely on for information and advice about vaccines, whom they trust or distrust and why, and who influences such decisions in their household or community.",
    "barriers": "What makes getting a vaccine easier or harder in practice: distance, cost, time, language, how they are treated, social pressure.",
}
PROMPTS = {
    "en": {
        "greeting": "Hi, thanks for joining. I'm an AI interviewer, here to listen to your views on vaccines. I'll save your answers for research, and you can skip anything or stop at any time. Is that okay with you?",
        "consent_clarify": "Sorry, I just need a clear yes or no. Are you happy to take part and have your answers saved?",
        "age": "Great, thank you. And just to check, are you 18 or older?",
        "age_clarify": "Sorry, I need a yes or no on this one. Are you at least 18 years old?",
        "declined": "That is completely fine. Thank you for your time.",
        "ineligible": "Thank you for letting me know. This interview is only for adults. Take care.",
        "close": "That's everything from me. Thank you so much for talking with me today. Take care!",
        "perceptions": "Lovely. So, to start us off: when you hear the word vaccines, what comes to mind?",
        "experiences": "Can you tell me about an experience that shaped how you feel about vaccines?",
        "trust": "Where do you usually get information about vaccines, and why?",
        "barriers": "What might make it easier or harder for you to get a vaccine?",
        "probe_general": "I see. Can you tell me a bit more about that?",
        "clarify_answer": "Could you tell me a little more, or say skip if you prefer not to answer?",
    },
    "fr": {
        "greeting": "Bonjour, et merci d'être là. Je suis une intelligence artificielle, et j'aimerais écouter votre avis sur les vaccins. Vos réponses seront conservées pour la recherche, et vous pouvez passer une question ou arrêter à tout moment. Êtes-vous d'accord pour participer ?",
        "consent_clarify": "Pour confirmer, acceptez-vous de participer et que vos réponses soient conservées ? Dites oui ou non, s'il vous plaît.",
        "age": "Merci. Avez-vous 18 ans ou plus ?",
        "age_clarify": "Pour confirmer, avez-vous au moins 18 ans ? Dites oui ou non, s'il vous plaît.",
        "declined": "Pas de problème. Merci pour votre temps.",
        "ineligible": "Merci de me l'avoir dit. Cet entretien est réservé aux adultes. Prenez soin de vous.",
        "close": "Merci d'avoir partagé votre point de vue et de nous avoir consacré votre temps. Prenez soin de vous.",
        "perceptions": "À quoi pensez-vous quand vous entendez parler des vaccins ?",
        "experiences": "Pouvez-vous me raconter une expérience qui a influencé votre opinion sur les vaccins ?",
        "trust": "Où obtenez-vous habituellement des informations sur les vaccins, et pourquoi ?",
        "barriers": "Qu'est-ce qui pourrait faciliter ou rendre difficile votre accès à un vaccin ?",
        "probe_general": "Je vois. Pouvez-vous m'en dire un peu plus ?",
        "clarify_answer": "Pouvez-vous m'en dire un peu plus, ou dire passer si vous préférez ne pas répondre ?",
    },
    "ln": {
        "greeting": "Mbote, matondi na yo. Nazali motuna ya mayele ya kosala na ordinatɛrɛ, mpo na koyeba makanisi na yo na ntina ya mangwele. Tokobomba biyano na yo. Okoki koleka motuna to kotika ntango nyonso. Ondimi kosangana mpe ete tobomba biyano na yo?",
        "consent_clarify": "Mpo na koyeba malamu, ondimi kosangana mpe ete tobomba biyano na yo? Lobá ɛɛ to te.",
        "age": "Matondi. Ozali na mbula zomi na mwambe to koleka?",
        "age_clarify": "Mpo na koyeba malamu, ozali na mbula 18 to koleka? Lobá ɛɛ to te.",
        "declined": "Likambo te. Matondi mpo na ntango na yo.",
        "ineligible": "Matondi mpo oyebisi ngai. Masolo oyo ezali kaka mpo na mikóló. Tikala malamu.",
        "close": "Matondi mingi mpo okaboli makanisi na yo. Matondi mpo na ntango na yo. Tikala malamu.",
        "perceptions": "Okanisaka nini ntango oyoki balobeli mangwele, to ba vaccins?",
        "experiences": "Okoki koyebisa ngai likambo moko oyo esalaki ete ozala na makanisi wana mpo na mangwele?",
        "trust": "Ozwaka nsango ya mangwele wapi, mpe mpo na nini?",
        "barriers": "Nini ekoki kosala ete kozwa mangwele ezala pɛtɛɛ to mpasi mpo na yo?",
        "probe_general": "Matondi. Mpo na nini ozali na likanisi wana?",
        "clarify_answer": "Okoki koloba mwa mingimingi, to koleka motuna soki olingi te koyanola?",
    },
}

EXTRA = {'en': {'wrapup': "That's really helpful, thank you. Before we finish, is there anything else you'd like to add?",
        'wrapup_again': 'Anything else at all?',
        'idle_checkin': "Take your time. I'm listening whenever you're ready.",
        'idle_offer': 'Would you like me to repeat the question, or would you rather move on to another one?',
        'stop_confirm': 'Would you like to stop the interview now?',
        'stop_clarify': "No problem. Just say 'stop' to end the interview, or 'continue' to carry on."},
 'fr': {'wrapup': 'Avant de terminer, y a-t-il autre chose que vous aimeriez ajouter au sujet des vaccins ?',
        'wrapup_again': 'Autre chose à ajouter ?',
        'idle_checkin': 'Prenez votre temps, je vous écoute.',
        'idle_offer': 'Voulez-vous que je répète la question, ou préférez-vous passer à une autre ?',
        'stop_confirm': "Souhaitez-vous arrêter l'entretien maintenant ?",
        'stop_clarify': "Pas de souci. Dites « arrêter » pour terminer l'entretien, ou « continuer » pour poursuivre."},
 'ln': {'wrapup': 'Liboso tosilisa, ezali na likambo mosusu olingi kobakisa na ntina ya mangwele?',
        'wrapup_again': 'Ezali na likambo mosusu?',
        'idle_checkin': 'Zwa ntango na yo. Nazali koyoka yo.',
        'idle_offer': 'Olingi nazongela motuna, to toleka na motuna mosusu?',
        'stop_confirm': 'Olingi tótika masolo oyo sikoyo?',
        # Needs native review.
        'stop_clarify': "Likambo te. Lobá 'tika' mpo na kosukisa masolo, to 'tokoba' mpo na kokoba."}}
# Answers to a participant's own questions. The Lingala lines still need native review.
ABOUT = {'en': ("Fair question. I'm an AI interviewer, and this is a research interview about how people see vaccines. I ask so much because I want to understand your own experience, and there are no right or wrong answers. Is there anything else you'd like to ask or add?", "I'm sorry, that's not something I can answer. I'm only here to listen, and for anything about your health, a doctor or nurse is the best person to ask. Is there anything else you'd like to add?"),
         'fr': ("C'est une bonne question. Je suis une intelligence artificielle, et ceci est un entretien de recherche sur ce que les gens pensent des vaccins. Je pose ces questions pour comprendre votre expérience, et il n'y a pas de mauvaise réponse. Souhaitez-vous demander ou ajouter autre chose ?", 'Je suis désolé, je ne peux pas répondre à cela. Je suis là pour écouter, et pour votre santé, le mieux est de demander à un médecin ou à une infirmière. Souhaitez-vous ajouter autre chose ?'),
         'ln': ('Nazali motuna ya mayele ya kosala na ordinatɛrɛ. Nazali kotuna mpo na koyeba makanisi na yo na ntina ya mangwele. Ezali na likambo mosusu?', 'Bolimbisi, nakoki koyanola na motuna wana te. Tuna monganga. Ezali na likambo mosusu?')}
for lang, (about, cannot) in ABOUT.items():
    EXTRA[lang].update(about_interview=about, cannot_answer=cannot)

for lang, prompts in EXTRA.items():
    PROMPTS[lang].update(prompts)

assert all(set(table) == set(PROMPTS["en"]) for table in PROMPTS.values())
assert all(key in PROMPTS["en"] for key in OBJECTIVES)
