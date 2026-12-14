"""Vocabulary for the offline engines: genres, places, names, story beats.

The offline screenwriter and designer read the brief, pick up the setting,
the protagonist's job and the key object from these lists, and build the
script around them. A real model replaces all of this when a key is set.
"""
from __future__ import annotations

NAMES = {
    "f": ["Mara", "Iris", "June", "Ada", "Noor", "Lena", "Rosa", "Kit", "Yara", "Tess", "Mei", "Ola"],
    "m": ["Elias", "Tomas", "Ravi", "Owen", "Felix", "Jonah", "Sami", "Leo", "Hugo", "Dev", "Ari", "Ben"],
}

# keyword -> (location name, interior, props, floor, wall, size)
PLACES = {
    "lighthouse": ("Lighthouse lamp room", True, ["lamp", "desk", "chair", "window", "crate"], "#6d6259", "#a99f92", (8, 8)),
    "ship": ("Ship deck", False, ["crate", "crate", "mast", "rail", "barrel"], "#6b5a48", "#8b9aa6", (14, 8)),
    "station": ("Orbital station corridor", True, ["console", "pillar", "pillar", "window", "crate"], "#4f5660", "#9aa3ad", (12, 7)),
    "space": ("Spacecraft bridge", True, ["console", "console", "chair", "window", "pillar"], "#474d57", "#8e98a6", (12, 9)),
    "kitchen": ("Family kitchen", True, ["table", "chair", "chair", "counter", "window"], "#8a7663", "#c9bca9", (9, 7)),
    "cafe": ("Corner cafe", True, ["table", "chair", "table", "chair", "counter"], "#7c6552", "#c2b199", (11, 8)),
    "school": ("Empty classroom", True, ["desk", "desk", "desk", "board", "window"], "#7d7466", "#c6c0b0", (11, 9)),
    "office": ("Late-night office", True, ["desk", "chair", "cabinet", "window", "lamp"], "#5e6168", "#a7aab0", (11, 8)),
    "lab": ("Research lab", True, ["bench", "bench", "console", "cabinet", "lamp"], "#5c6466", "#b5bdbd", (12, 9)),
    "forest": ("Forest clearing", False, ["tree", "tree", "tree", "rock", "rock"], "#4f5a3e", "#6f7f5b", (16, 12)),
    "beach": ("Grey beach", False, ["rock", "rock", "boat", "post", "crate"], "#a49a84", "#9fb2bd", (18, 12)),
    "desert": ("Desert road", False, ["rock", "post", "car", "rock", "sign"], "#b09a76", "#c7b493", (18, 12)),
    "city": ("Rooftop above the city", False, ["vent", "vent", "rail", "water tank", "crate"], "#5d5d5f", "#7d8796", (14, 10)),
    "train": ("Night train carriage", True, ["bench", "bench", "pole", "window", "window"], "#5b5149", "#9d9286", (14, 4)),
    "apartment": ("Small apartment", True, ["sofa", "table", "lamp", "window", "shelf"], "#7a6a5c", "#bdb2a2", (9, 8)),
    "hospital": ("Hospital room", True, ["bed", "chair", "cabinet", "window", "lamp"], "#8d9294", "#d3d7d6", (9, 8)),
    "library": ("Old library", True, ["shelf", "shelf", "table", "chair", "lamp"], "#6b5847", "#a8957c", (12, 9)),
    "garden": ("Overgrown garden", False, ["tree", "bench", "rock", "post", "tree"], "#55613f", "#7f9168", (14, 11)),
    "museum": ("Museum gallery", True, ["plinth", "plinth", "bench", "pillar", "pillar"], "#8b857b", "#d0cabf", (14, 10)),
}

GENRE_PLACES = {
    "drama": ["apartment", "kitchen", "hospital", "garden", "cafe"],
    "sci-fi": ["station", "space", "lab", "city", "desert"],
    "mystery": ["library", "office", "museum", "train", "apartment"],
    "thriller": ["office", "city", "train", "lab", "desert"],
    "comedy": ["cafe", "kitchen", "school", "apartment", "office"],
    "romance": ["cafe", "garden", "beach", "train", "city"],
    "fantasy": ["forest", "library", "garden", "lighthouse", "museum"],
    "horror": ["hospital", "library", "forest", "apartment", "lighthouse"],
}

JOBS = ["keeper", "detective", "student", "scientist", "pilot", "chef", "teacher", "nurse",
        "engineer", "painter", "musician", "thief", "astronaut", "doctor", "writer", "robot",
        "soldier", "farmer", "fisherman", "librarian", "inventor", "courier", "mechanic", "girl", "boy"]

OBJECTS = ["letter", "message", "bottle", "key", "map", "photograph", "photo", "signal", "box",
           "watch", "phone", "book", "ring", "recording", "tape", "diary", "drawing", "song",
           "machine", "robot", "seed", "egg", "painting", "ticket", "coin", "compass", "camera"]

GENRE_OBJECT = {"drama": "letter", "sci-fi": "signal", "mystery": "key", "thriller": "drive",
                "comedy": "cake", "romance": "ticket", "fantasy": "map", "horror": "recording"}

COMPLICATIONS = {
    "drama": ["an old argument resurfaces", "the money runs out", "someone keeps a secret", "a deadline arrives early"],
    "sci-fi": ["the power fails", "the signal repeats backwards", "the oxygen alarm sounds", "the clock skips an hour"],
    "mystery": ["a witness changes the story", "the lock has been changed", "a page is missing", "someone was here first"],
    "thriller": ["the phone is tapped", "the exit is blocked", "a car follows them", "the plan leaks"],
    "comedy": ["the wrong guest arrives", "the oven catches fire", "the sign is misspelled", "the cat escapes"],
    "romance": ["the train is cancelled", "a rival appears", "the letter goes to the wrong address", "it starts to rain"],
    "fantasy": ["the map redraws itself", "the forest closes behind them", "the spell asks for a price", "the river changes course"],
    "horror": ["the lights flicker out", "the door is open again", "a voice answers back", "the footprints lead inside"],
}

BEAT_ORDER = ["setup", "inciting", "rising", "climax", "resolution"]

# Dialogue patterns per beat. {P}=protagonist {A}=ally {X}=antagonist {obj} {place} {comp} {idea}
LINES = {
    "setup": [
        [("P", "Every night the same routine. Check the {place2}, write it down, sleep.", "weary"),
         ("A", "You say that like it's a bad thing.", "warm"),
         ("P", "I say it like it's all there is.", "flat")],
        [("P", "Nothing ever changes here.", "flat"),
         ("A", "Then maybe you should be the thing that changes.", "teasing"),
         ("P", "Maybe. Tomorrow.", "dry")],
        [("A", "You're up early again.", "curious"),
         ("P", "Couldn't sleep. Something felt different.", "uneasy"),
         ("A", "Different good, or different bad?", "light")],
    ],
    "inciting": [
        [("P", "{A}, come and look at this. A {obj}. It wasn't here yesterday.", "urgent"),
         ("A", "Who would leave a {obj} here?", "puzzled"),
         ("P", "Whoever it is, they knew I'd find it.", "intrigued")],
        [("A", "Where did you get that {obj}?", "suspicious"),
         ("P", "It found me. Read it. It has my name on it.", "shaken"),
         ("A", "That's not possible.", "quiet")],
        [("P", "Listen. The {obj}. It's telling us something.", "excited"),
         ("A", "It's telling us to leave it alone.", "worried"),
         ("P", "No. It's asking for help.", "certain")],
    ],
    "rising": [
        [("X", "You shouldn't have that {obj}.", "cold"),
         ("P", "Then you should have hidden it better.", "defiant"),
         ("X", "Give it back and we forget this happened.", "threatening")],
        [("A", "We have a problem. {comp_cap}.", "tense"),
         ("P", "Then we move faster.", "determined"),
         ("A", "Faster isn't a plan.", "frustrated"),
         ("P", "It is tonight.", "firm")],
        [("P", "Every answer just makes the {obj} stranger.", "frustrated"),
         ("A", "Or it means we're getting close.", "encouraging"),
         ("P", "Close to what?", "uneasy")],
        [("X", "You think you understand what you're holding.", "mocking"),
         ("P", "I understand enough to know you're afraid of it.", "steady"),
         ("X", "Afraid? I'm the one trying to save you.", "sharp")],
    ],
    "climax": [
        [("X", "Last chance. Hand me the {obj}.", "furious"),
         ("P", "No. This ends here.", "resolute"),
         ("A", "{P}, whatever you're going to do, do it now!", "panicked"),
         ("P", "Trust me.", "calm")],
        [("P", "I know what the {obj} is for now.", "breathless"),
         ("X", "Then you know what it costs.", "grim"),
         ("P", "I'll pay it.", "resolute")],
    ],
    "resolution": [
        [("A", "Is it over?", "soft"),
         ("P", "No. I think it's just starting.", "hopeful"),
         ("A", "Good. I was getting bored.", "smiling")],
        [("P", "Same view. It looks different now.", "peaceful"),
         ("A", "The view didn't change, {P}.", "warm"),
         ("P", "I know.", "content")],
    ],
}

ACTIONS = {
    "setup": ["{P} moves through the {place2} with practised, tired precision.",
              "Morning light. {P} stands at the window, not really looking at anything."],
    "inciting": ["{P} notices the {obj} and freezes.",
                 "{P} turns the {obj} over in their hands. {A} steps closer."],
    "rising": ["Tension in the room. {comp_cap}.",
               "{P} paces, the {obj} never leaving their grip.",
               "{X} enters without knocking."],
    "climax": ["Everything stops. {P} raises the {obj}.",
               "{X} lunges forward; {A} blocks the way."],
    "resolution": ["Quiet. The {obj} rests on the table between them.",
                   "{P} and {A} sit together as the light changes."],
}

MOOD_BY_BEAT = {"setup": "calm", "inciting": "curious", "rising": "tense",
                "climax": "intense", "resolution": "warm"}

TIME_BY_BEAT = {"setup": "day", "inciting": "dusk", "rising": "night", "climax": "night",
                "resolution": "dawn"}

PALETTE = ["#c0504d", "#4f81bd", "#9bbb59", "#8064a2", "#f79646", "#4bacc6", "#d4a017", "#7f6084"]

WARDROBE = ["a faded wool coat", "a work jacket with rolled sleeves", "a dark turtleneck",
            "a yellow raincoat", "a pressed grey suit", "a knitted jumper", "an oil-stained overall",
            "a long green scarf"]
