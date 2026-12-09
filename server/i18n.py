"""Spoken phrases for the guide, in English and French (other languages fall back to
English; the vision model answers questions and translates signs in any language).
Pure logic, no I/O."""
from __future__ import annotations

PHRASES: dict[str, dict[str, str]] = {
    "en": {
        "welcome": "Wayfarer is ready. Tap the screen to talk. Say, for example: take me to room 204.",
        "heard_nothing": "Sorry, I didn't catch that. Tap and try again.",
        "not_understood": "Sorry, I didn't understand. You can say: take me to room 204, what's in front of me, read the signs, or take me back.",
        "help": "You can say: take me to room 204. What's in front of me? Read the signs. Take me back. Where am I? Or stop.",
        "stt_missing": "Speech recognition is not available on the laptop. Ask a helper to type the command.",
        "lang_set": "I will speak English now.",
        "describe_none": "I don't see anything close in front of you.",
        "describe_list": "I can see {items}.",
        "thinking": "Let me look.",
        "no_vision": "I can't describe the scene right now. The vision model is not running.",
        "no_signs": "I can't read any signs right now. Try turning slowly.",
        "sign_says": "Sign: {text}, {where}.",
        "sign_says_tr": "The sign says {text}, {meaning}, {where}.",
        "sign_says_script": "Sign in {language}: {meaning}, {where}.",
        "nothing_to_repeat": "I haven't said anything yet.",
        "stopped": "Guidance stopped. Tell me where to go when you are ready.",
        "resumed": "Okay, carrying on.",
        "not_navigating": "We're not going anywhere yet. Say, for example: take me to room 204.",
        "where_none": "I don't know where we are yet.",
        "route_saved": "Route saved.",
        "handover_building": "You're at the building. Looking for the entrance.",
        "guide_lost": "Guide lost, please stop.",
        "fast_down": "Warning: hazard detection is not running. Use your cane with extra care.",
        "handover_room": "We're at the entrance.",
        # navigator
        "nav_start_room": "Okay, going to room {room}. I'll read signs and room numbers as we walk. Walk slowly.",
        "nav_start_floor": "Okay, going to floor {floor}. I'll look for stairs or a lift.",
        "nav_start_place": "Okay, looking for the {place}. I'll read the signs as we walk.",
        "nav_floor_hint": "Room {room} should be on floor {floor}.",
        "arrived_room": "You're at room {room}. The door is {side}.",
        "arrived_place": "{place}: {side}{dist}.",
        "door_target": "Room {room} is the next door {side}{dist}.",
        "door_passing": "Room {seen} {side}. Keep going straight.",
        "door_wrong_way": "Room numbers are going away from {room}. Please stop, and turn around slowly.",
        "door_wrong_floor": "These are floor {here} rooms. Room {room} is on floor {floor}. Let's find the stairs or a lift.",
        "sign_follow": "Sign: {text}. {direction}",
        "go_up": "We need to go up to floor {floor}.",
        "go_down": "We need to go down to floor {floor}.",
        "change_floor": "We need to change floor.",
        "stairs_seen": "Stairs {where}{dist}. {action}",
        "stairs_up": "Go up. Use the handrail.",
        "stairs_down": "Go down. Use the handrail.",
        "lift_seen": "Lift {where}{dist}. Press the button for floor {floor}.",
        "on_floor": "We're on floor {floor} now. Look for room {room}.",
        "keep_looking": "Keep walking slowly. I'm looking for signs and room numbers.",
        "unsure": "I'm not sure which way to go. Please stop, and turn slowly so I can look around.",
        "keep_going": "Keep going straight.",
        "still_on_it": "Still going. {last}",
        # return trip
        "back_none": "I have no landmarks from the way in, so I can't take you back. I'll describe what I see instead.",
        "back_start": "Okay, taking you back. {n} landmarks to go. Turn around slowly.",
        "back_next": "Next{steps}: {what}.",
        "back_confirmed": "{what}. Confirmed.",
        "back_done": "You're back at the start.",
        "back_not_found": "I haven't found the {what} yet. Please stop, and turn slowly.",
    },
    "fr": {
        "welcome": "Wayfarer est prêt. Touchez l'écran pour parler. Dites par exemple : emmène-moi à la salle 204.",
        "heard_nothing": "Désolé, je n'ai pas compris. Touchez et réessayez.",
        "not_understood": "Désolé, je n'ai pas compris. Dites : emmène-moi à la salle 204, qu'y a-t-il devant moi, lis les panneaux, ou ramène-moi.",
        "help": "Dites : emmène-moi à la salle 204. Qu'y a-t-il devant moi ? Lis les panneaux. Ramène-moi. Où suis-je ? Ou stop.",
        "stt_missing": "La reconnaissance vocale n'est pas disponible. Demandez à quelqu'un de taper la commande.",
        "lang_set": "Je parle français maintenant.",
        "describe_none": "Je ne vois rien de proche devant vous.",
        "describe_list": "Je vois {items}.",
        "thinking": "Je regarde.",
        "no_vision": "Je ne peux pas décrire la scène pour le moment.",
        "no_signs": "Je ne lis aucun panneau. Tournez lentement.",
        "sign_says": "Panneau : {text}, {where}.",
        "sign_says_tr": "Le panneau dit {text}, {meaning}, {where}.",
        "sign_says_script": "Panneau en {language} : {meaning}, {where}.",
        "nothing_to_repeat": "Je n'ai encore rien dit.",
        "stopped": "Guidage arrêté. Dites-moi où aller quand vous êtes prêt.",
        "resumed": "D'accord, on continue.",
        "not_navigating": "Nous n'allons nulle part. Dites par exemple : emmène-moi à la salle 204.",
        "where_none": "Je ne sais pas encore où nous sommes.",
        "route_saved": "Itinéraire enregistré.",
        "handover_building": "Vous êtes au bâtiment. Je cherche l'entrée.",
        "guide_lost": "Guide perdu, arrêtez-vous.",
        "fast_down": "Attention : la détection des obstacles ne fonctionne pas. Utilisez votre canne avec encore plus de prudence.",
        "handover_room": "Nous sommes à l'entrée.",
        "nav_start_room": "D'accord, direction salle {room}. Je lis les panneaux et les numéros. Marchez lentement.",
        "nav_start_floor": "D'accord, direction étage {floor}. Je cherche l'escalier ou l'ascenseur.",
        "nav_start_place": "D'accord, je cherche : {place}. Je lis les panneaux en marchant.",
        "nav_floor_hint": "La salle {room} devrait être à l'étage {floor}.",
        "arrived_room": "Vous êtes à la salle {room}. La porte est {side}.",
        "arrived_place": "{place} : {side}{dist}.",
        "door_target": "La salle {room} est la prochaine porte {side}{dist}.",
        "door_passing": "Salle {seen} {side}. Continuez tout droit.",
        "door_wrong_way": "Les numéros s'éloignent de {room}. Arrêtez-vous et faites demi-tour lentement.",
        "door_wrong_floor": "Ici ce sont les salles de l'étage {here}. La salle {room} est à l'étage {floor}. Cherchons l'escalier ou l'ascenseur.",
        "sign_follow": "Panneau : {text}. {direction}",
        "go_up": "Il faut monter à l'étage {floor}.",
        "go_down": "Il faut descendre à l'étage {floor}.",
        "change_floor": "Il faut changer d'étage.",
        "stairs_seen": "Escalier {where}{dist}. {action}",
        "stairs_up": "Montez. Tenez la rampe.",
        "stairs_down": "Descendez. Tenez la rampe.",
        "lift_seen": "Ascenseur {where}{dist}. Appuyez sur le bouton de l'étage {floor}.",
        "on_floor": "Nous sommes à l'étage {floor}. Cherchons la salle {room}.",
        "keep_looking": "Continuez lentement. Je cherche les panneaux et les numéros.",
        "unsure": "Je ne sais pas où aller. Arrêtez-vous et tournez lentement pour que je regarde autour.",
        "keep_going": "Continuez tout droit.",
        "still_on_it": "On continue. {last}",
        "back_none": "Je n'ai aucun repère de l'aller, je ne peux pas vous ramener.",
        "back_start": "D'accord, retour. {n} repères. Faites demi-tour lentement.",
        "back_next": "Ensuite{steps} : {what}.",
        "back_confirmed": "{what}. Confirmé.",
        "back_done": "Vous êtes revenu au point de départ.",
        "back_not_found": "Je n'ai pas encore trouvé : {what}. Arrêtez-vous et tournez lentement.",
    },
}

SIDE_WORDS = {
    "en": {"left": "on your left", "right": "on your right", "centre": "straight ahead",
           "slightly left": "slightly left", "slightly right": "slightly right", "": ""},
    "fr": {"left": "à votre gauche", "right": "à votre droite", "centre": "droit devant",
           "slightly left": "légèrement à gauche", "slightly right": "légèrement à droite", "": ""},
}
DIRECTION_WORDS = {
    "en": {"left": "to the left", "right": "to the right", "ahead": "straight ahead", "up": "upstairs",
           "down": "downstairs", "pos_left": "on your left", "pos_right": "on your right", "pos_centre": "ahead"},
    "fr": {"left": "à gauche", "right": "à droite", "ahead": "tout droit", "up": "en haut", "down": "en bas",
           "pos_left": "sur votre gauche", "pos_right": "sur votre droite", "pos_centre": "devant vous"},
}
PLACE_WORDS = {
    "en": {"toilet": "toilets", "exit": "exit", "lift": "lift", "stairs": "stairs", "reception": "reception",
           "entrance": "entrance"},
    "fr": {"toilet": "toilettes", "exit": "sortie", "lift": "ascenseur", "stairs": "escalier",
           "reception": "accueil", "entrance": "entrée"},
}
OBJ_WORDS = {
    "en": {"person": ("a person", "{n} people"), "chair": ("a chair", "{n} chairs"), "car": ("a car", "{n} cars"),
           "bicycle": ("a bicycle", "{n} bicycles"), "dining table": ("a table", "{n} tables"),
           "bench": ("a bench", "{n} benches"), "dog": ("a dog", "{n} dogs"), "backpack": ("a bag", "{n} bags"),
           "handbag": ("a bag", "{n} bags"), "potted plant": ("a plant", "{n} plants"),
           "motorcycle": ("a motorbike", "{n} motorbikes"), "bus": ("a bus", "{n} buses"),
           "truck": ("a truck", "{n} trucks"), "couch": ("a sofa", "{n} sofas")},
    "fr": {"person": ("une personne", "{n} personnes"), "chair": ("une chaise", "{n} chaises"),
           "car": ("une voiture", "{n} voitures"), "dining table": ("une table", "{n} tables"),
           "bicycle": ("un vélo", "{n} vélos"), "dog": ("un chien", "{n} chiens")},
}
AND = {"en": "and", "fr": "et"}


def lang_of(lang: str | None) -> str:
    lang = (lang or "en")[:2].lower()
    return lang if lang in PHRASES else "en"


def t(key: str, lang: str = "en", **kw) -> str:
    lang = lang_of(lang)
    tmpl = PHRASES[lang].get(key) or PHRASES["en"][key]
    return tmpl.format(**kw).replace(" .", ".").replace("..", ".").strip()


def side_words(side: str | None, lang: str = "en") -> str:
    lang = lang_of(lang)
    return SIDE_WORDS[lang].get(side or "", SIDE_WORDS["en"].get(side or "", side or ""))


LANGUAGE_NAMES = {
    "en": {"en": "English", "fr": "French", "es": "Spanish", "de": "German", "pt": "Portuguese", "ar": "Arabic",
           "zh": "Chinese", "ja": "Japanese", "ru": "Russian", "ko": "Korean"},
    "fr": {"en": "anglais", "fr": "français", "es": "espagnol", "de": "allemand", "pt": "portugais",
           "ar": "arabe", "zh": "chinois", "ja": "japonais", "ru": "russe", "ko": "coréen"},
}


def language_name(code: str, lang: str = "en") -> str:
    return LANGUAGE_NAMES[lang_of(lang)].get(code, code)


def direction_words(key: str, lang: str = "en") -> str:
    return DIRECTION_WORDS[lang_of(lang)].get(key, DIRECTION_WORDS["en"].get(key, ""))


def place_word(place: str, lang: str = "en") -> str:
    return PLACE_WORDS[lang_of(lang)].get(place, place)


def join_list(items: list[str], lang: str = "en") -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + f" {AND[lang_of(lang)]} " + items[-1]


def describe_detections(seen: list[dict], lang: str = "en", max_items: int = 4) -> str:
    """'I can see a chair straight ahead and 2 people on your left.' from fast-loop detections.

    seen: [{"cls": "chair", "side": "centre"}, ...]
    """
    lang = lang_of(lang)
    groups: dict[tuple[str, str], int] = {}
    for d in seen:
        k = (d["cls"], d.get("side", "centre"))
        groups[k] = groups.get(k, 0) + 1
    if not groups:
        return t("describe_none", lang)
    # Things in the walking path first, then left, then right.
    order = {"centre": 0, "left": 1, "right": 2}
    items = []
    for (cls, side), n in sorted(groups.items(), key=lambda kv: (order.get(kv[0][1], 3), -kv[1])):
        words = OBJ_WORDS[lang].get(cls) or OBJ_WORDS["en"].get(cls) or (f"a {cls}", "{n} " + cls + "s")
        noun = words[0] if n == 1 else words[1].format(n=n)
        items.append(f"{noun} {side_words(side, lang)}")
        if len(items) >= max_items:
            break
    return t("describe_list", lang, items=join_list(items, lang))
