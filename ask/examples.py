"""Makes questions to learn from, each with the search it means. As many as wanted, and the same ones every time.

The people, subjects and days are others than in questions/. A question is put together from parts: who added it, what
it is about, what kind of file, and when. The parts exist in several languages, because that is what the fixed rules
cannot do. Claude wrote them, and nobody who speaks these languages every day has checked them.
"""

# ruff: noqa: E501
from __future__ import annotations

import random
from calendar import month_name, monthrange
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from archive import KINDS, World

PEOPLE = [
    "Anita",
    "Bilal",
    "Chitra",
    "Daniel",
    "Elena",
    "Farhan",
    "Gopal",
    "Hannah",
    "Imran",
    "Jaya",
    "Karthik",
    "Lakshmi",
    "Manoj",
    "Nadia",
    "Omar",
    "Pooja",
    "Qasim",
    "Rahul",
    "Sunita",
    "Tara",
    "Usha",
    "Vikram",
    "Wendy",
    "Xavier",
    "Yusuf",
    "Zara",
    "Arjun",
    "Bhavna",
    "Carlos",
    "Deepa",
    "Emil",
    "Geeta",
    "Harish",
    "Isha",
    "Jonas",
    "Kavita",
    "Lucas",
    "Mohan",
    "Neha",
    "Olivia",
    "Pavan",
    "Rosa",
    "Suresh",
    "Thomas",
    "Uma",
    "Varun",
    "Mom",
    "Dad",
    "Grandad",
    "Auntie",
    "Nana",
    "Amma",
]
IN_HINDI = {
    "Anita": "अनीता", "Gopal": "गोपाल", "Imran": "इमरान", "Jaya": "जया", "Lakshmi": "लक्ष्मी", "Manoj": "मनोज",
    "Pooja": "पूजा", "Rahul": "राहुल", "Sunita": "सुनीता", "Tara": "तारा", "Vikram": "विक्रम", "Neha": "नेहा",
    "Suresh": "सुरेश", "Mohan": "मोहन",
}  # fmt: skip

SEEN, PAPER, HEARD, NUMBERS = (
    ("photo", "video"),
    ("document", "photo"),
    ("sound", "video"),
    ("document", "table"),
)
SUBJECTS: dict[str, tuple[str, ...]] = {
    "Ooty lake": SEEN, "Hampi ruins": SEEN, "Pondicherry street": SEEN, "Desert camp": SEEN, "River rafting": SEEN,
    "Picnic by the dam": SEEN, "Zoo visit": SEEN, "Museum tour": SEEN, "Ganesh procession": SEEN, "Onam flowers": SEEN,
    "Christmas dinner": SEEN, "Eid lunch": SEEN, "Pongal morning": SEEN, "Naming ceremony": SEEN,
    "Housewarming": SEEN, "Reunion": SEEN, "Sports day": SEEN, "Science fair": SEEN, "Swimming lesson": SEEN,
    "Chess tournament": SEEN, "Kite flying": SEEN, "First day of school": SEEN, "Football trophy": SEEN,
    "Parrot": SEEN, "Dog Rocky": SEEN, "Rabbit": SEEN, "Mango orchard": SEEN, "Balcony plants": SEEN,
    "New bicycle": SEEN, "Old scooter": SEEN, "Grandfather's shop": SEEN, "Sunset at the pier": SEEN,
    "Guitar recital": HEARD, "Poem reading": HEARD, "Bhajan evening": HEARD, "Radio interview": HEARD,
    "Birthday song": HEARD, "Piano exam": HEARD, "Speech": HEARD, "Grandmother's stories": HEARD,
    "Birth certificate": PAPER, "Marriage certificate": PAPER, "Degree certificate": PAPER, "Will": PAPER,
    "Driving test": PAPER, "Eye prescription": PAPER, "Vaccination card": PAPER, "Blood test": PAPER,
    "Sambar recipe": PAPER, "Knitting pattern": PAPER, "House plan": PAPER, "Warranty card": PAPER,
    "Train tickets": PAPER, "Newspaper cutting": PAPER, "Job offer": PAPER, "Court notice": PAPER,
    "Phone bill": NUMBERS, "School fees": NUMBERS, "Home loan": NUMBERS, "Wedding budget": NUMBERS,
    "Pension papers": NUMBERS, "Grocery list": NUMBERS, "Guest list": NUMBERS, "Investment plan": NUMBERS,
}  # fmt: skip
OF_SOMEONE = (
    "birthday",
    "graduation",
    "farewell party",
    "surgery",
    "new house",
    "wedding",
    "poem",
    "first job",
)
"""Together with a name these are subjects too, so that "Tara's birthday" is not taken for files by Tara."""

ABROAD: dict[str, dict[str, str]] = {
    "Christmas dinner": {"es": "la cena de Navidad", "fr": "le dîner de Noël", "de": "Weihnachtsessen"},
    "Zoo visit": {"hi": "चिड़ियाघर", "hx": "chidiyaghar", "es": "la visita al zoo", "de": "Zoobesuch", "te": "జూ"},
    "Birth certificate": {
        "hi": "जन्म प्रमाण पत्र", "hx": "janam praman patra", "es": "el certificado de nacimiento",
        "fr": "l'acte de naissance", "de": "Geburtsurkunde", "te": "జనన ధృవీకరణ పత్రం",
    },
    "Old scooter": {"hi": "पुराना स्कूटर", "hx": "purana scooter", "te": "పాత స్కూటర్", "es": "la moto vieja"},
    "Sports day": {"hi": "खेल दिवस", "hx": "khel divas", "fr": "la journée sportive", "de": "Sporttag"},
    "Mango orchard": {"hi": "आम का बाग", "hx": "aam ka bagh", "te": "మామిడి తోట", "tx": "mamidi thota"},
    "Phone bill": {"hi": "फ़ोन का बिल", "hx": "phone ka bill", "es": "la factura del teléfono", "de": "Telefonrechnung"},
    "School fees": {"hi": "स्कूल की फ़ीस", "hx": "school ki fees", "te": "స్కూల్ ఫీజు", "fr": "les frais scolaires"},
    "Rabbit": {"hi": "खरगोश", "hx": "khargosh", "te": "కుందేలు", "es": "el conejo", "fr": "le lapin", "de": "Hase"},
    "Parrot": {"hi": "तोता", "hx": "tota", "te": "చిలుక", "es": "el loro", "fr": "le perroquet", "de": "Papagei"},
    "Kite flying": {"hi": "पतंग", "hx": "patang", "te": "గాలిపటం", "es": "las cometas", "fr": "le cerf-volant"},
    "Birthday song": {"hi": "जन्मदिन का गाना", "hx": "janamdin ka gaana", "de": "Geburtstagslied"},
    "Home loan": {"hi": "घर का लोन", "hx": "ghar ka loan", "es": "la hipoteca", "fr": "le prêt immobilier"},
    "Train tickets": {"hi": "ट्रेन के टिकट", "hx": "train ke ticket", "es": "los billetes de tren", "de": "Zugtickets"},
}  # fmt: skip


# --- when -----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class When:
    """A span of days, how English says it, and what it is called in the other languages."""

    since: date | None
    until: date | None
    said: str
    name: str = ""
    year: int = 0


def _month(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, monthrange(year, month)[1])


def _when(dice: random.Random, today: date) -> When:
    monday, first = today - timedelta(days=today.weekday()), today.replace(day=1)
    before = first - timedelta(days=1)
    year = dice.randint(today.year - 3, today.year)
    month = dice.randint(1, 12)
    month_year = today.year - (month > today.month)
    begin, end = _month(month_year, month)
    called = month_name[month]
    ago = dice.choice((2, 3))
    days = dice.choice((3, 5, 10, 30))
    y0, y1 = date(year, 1, 1), date(year, 12, 31)
    pick = dice.choice
    simple = [
        When(today, None, pick(("today", "from today", "added today")), "today"),
        When(today - timedelta(days=1), today - timedelta(days=1), pick(("yesterday", "from yesterday")), "yesterday"),
        When(monday, None, pick(("this week", "from this week", "since Monday")), "this week"),
        When(monday - timedelta(days=7), monday - timedelta(days=1), pick(("last week", "from last week")), "last week"),
        When(first, None, pick(("this month", "from this month", "so far this month")), "this month"),
        When(before.replace(day=1), before, pick(("last month", "from last month", "the past month")), "last month"),
        When(date(today.year, 1, 1), None, pick(("this year", "from this year", "so far this year")), "this year"),
        When(date(today.year - 1, 1, 1), date(today.year - 1, 12, 31),
             pick(("last year", "from last year", "of last year")), "last year"),
    ]  # fmt: skip
    years = [
        When(y0, y1, pick((f"from {year}", f"in {year}", f"of {year}", f"{year}", f"{year} only")), "in", year),
        When(None, y0 - timedelta(days=1), pick((f"before {year}", f"older than {year}")), "before", year),
        When(y1 + timedelta(days=1), None, f"after {year}", "after", year) if year < today.year
        else When(y0, None, f"since {year}", "since", year),
        When(y0, None, pick((f"since {year}", f"from {year} on", f"not older than {year}")), "since", year),
    ]  # fmt: skip
    rest = [
        When(begin, end, pick((f"in {called}", f"from {called}", f"of {called}")))
        if (month_year, month) != (today.year, today.month) else When(first, None, "this month", "this month"),
        When(begin, None, pick((f"since {called}", f"from {called} on"))),
        When(None, y1, pick((f"until {year}", f"up to {year}", f"up to the end of {year}", f"{year} or older"))),
        When(date(today.year - ago, 1, 1), date(today.year - ago, 12, 31),
             pick((f"from {('two', 'three')[ago - 2]} years ago", f"{ago} years ago"))),
        When(today - timedelta(days=days), None, pick((f"from the last {days} days", f"in the past {days} days"))),
    ]  # fmt: skip
    old, m2 = dice.randint(today.year - 3, today.year - 1), dice.randint(1, 12)
    o1, o2 = _month(old, m2)
    rest += [
        When(
            o1,
            o2,
            pick((f"from {month_name[m2]} {old}", f"in {month_name[m2]} {old}", f"{month_name[m2]} {old}")),
        ),
        When(o1, None, f"since {month_name[m2]} {old}"),
        When(None, o1 - timedelta(days=1), f"before {month_name[m2]} {old}"),
        When(
            date(old, 1, 1),
            date(old, 6, 30),
            pick((f"from the first half of {old}", f"from early {old}, up to June")),
        ),
        When(date(old, 7, 1), date(old, 12, 31), f"in the second half of {old}"),
        When(
            date(old - 1, 1, 1), date(old, 12, 31), pick((f"from {old - 1} and {old}", f"{old - 1} to {old}"))
        ),
    ]
    if m2 < 10:
        last = m2 + dice.randint(1, 2)
        rest.append(When(o1, _month(old, last)[1], f"between {month_name[m2]} and {month_name[last]} {old}"))
    return dice.choice(dice.choice((simple, years, rest)))


# --- English --------------------------------------------------------------------------------------------

NOUNS = {
    "photo": ["photos", "pictures", "pics", "images", "snaps", "photographs", "shots"],
    "video": ["videos", "clips", "footage", "films", "movies"],
    "sound": ["recordings", "audio", "voice notes", "sound recordings", "audio files", "songs"],
    "document": ["documents", "papers", "paperwork", "pdfs", "scans", "docs", "PDF files"],
    "table": ["spreadsheets", "excel sheets", "tables", "excel files", "spreadsheet"],
    None: ["files", "stuff", "things", "everything", "anything", "all files", "uploads"],
}


def _english(
    dice: random.Random, kind: str | None, by: str | None, about: str | None, when: When | None
) -> str:
    pick, noun = dice.choice, dice.choice(NOUNS[kind])
    subject = about and pick((about, about.lower()))
    if about and not (kind or by or when):
        return pick(("{}", "{}", "anything about {}", "show me {}", "where is the {}", "I need the {}",
                     "do we have something on {}?", "everything on {}", "looking for {}")).format(subject)  # fmt: skip
    if by == "me":
        front, back = pick((("my", ""), ("my own", ""), ("", "I added"), ("", "I uploaded"), ("", "that I put here"),
                            ("", "I shared"), ("", "from me")))  # fmt: skip
    elif by:
        front, back = pick(((f"{by}'s", ""), (f"{by}'s", ""), ("", f"from {by}"), ("", f"by {by}"),
                            ("", f"that {by} shared"), ("", f"{by} added"), ("", f"{by} sent me"),
                            ("", f"{by} uploaded"), ("", f"{by} took" if kind in SEEN else f"{by} gave us")))  # fmt: skip
    else:
        front = back = ""
    if noun in ("everything", "anything") and front:
        noun = "files"
    if subject and pick((True, False)) and kind:
        middle = f"{subject} {noun}"
    elif subject and not kind and front and pick((True, False)):
        middle = f"{subject} files"
    elif subject:
        middle = (
            f"{noun} {pick(('of', 'about', 'from', 'of the', 'about the', 'on', 'to do with'))} {subject}"
        )
    else:
        middle = noun
    time = when.said if when else ""
    parts = pick(([front, middle, back, time], [front, middle, time, back], [front, middle, back, time]))
    ahead = bool(time) and pick((True, False, False, False, False, False))
    if ahead:
        parts = [f"{time}:", front, middle, back]
    asked = " ".join(part for part in parts if part)
    if by and by != "me" and not kind and not front and pick((True, False)):
        rest = f" about {subject}" if subject else ""
        asked = f"{pick(('what did', 'did'))} {by} {pick(('add', 'share', 'upload', 'send'))}"
        asked += (rest or " anything" if asked.startswith("did") else rest) + (f" {time}" if time else "")
    lead = pick(
        ("", "", "", "show me ", "find ", "I need ", "where are ", "can you find ", "give me ", "just the ")
    )
    if ahead or asked.startswith(("what", "did")):
        lead = ""
    return lead + asked + pick(("", "", "", "?", " please"))


# --- other languages ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Language:
    kinds: dict[str | None, tuple[str, ...]]
    times: dict[str, tuple[str, ...]]
    """With {} for a year, where there is one."""
    by: tuple[str, ...]
    mine: tuple[str, ...]
    about: tuple[str, ...]
    ends: tuple[str, ...]
    order: tuple[str, ...]


LANGUAGES = {
    "hx": Language(
        {"photo": ("photos", "photo", "tasveeren", "tasvir"), "video": ("video", "videos"),
         "sound": ("recording", "recordings", "gaane", "awaaz ki recording"),
         "document": ("documents", "kaagaz", "kaagzaat", "dastavez"), "table": ("spreadsheet", "excel sheet"),
         None: ("files", "sab kuch", "cheezen", "file")},
        {"today": ("aaj ki", "aaj ke"), "yesterday": ("kal ki", "kal ke"), "this week": ("is hafte ki", "iss hafte ke"),
         "last week": ("pichle hafte ki", "pichhle hafte ke"), "this month": ("is mahine ki", "iss mahine ke"),
         "last month": ("pichle mahine ki", "pichhle maheene ke"), "this year": ("is saal ki", "iss saal ke"),
         "last year": ("pichle saal ki", "pichhle saal ke", "pichle saal"), "in": ("{} ki", "{} ke", "{} mein"),
         "before": ("{} se pehle ki", "{} se pehle ke"), "after": ("{} ke baad ki", "{} ke baad ke"),
         "since": ("{} se ab tak ki", "{} se lekar ab tak ke")},
        ("{} ki", "{} ke", "{} ne bheji", "{} ne jo bheje", "{} ki bheji hui", "{} ke daale hue", "{} ne jo dali"),
        ("meri", "mere", "maine jo dali", "maine daale hue", "mera"), ("{} ki", "{} ke", "{} wali", "{} ka"),
        ("", "", "dikhao", "dikhaiye", "kahan hai", "chahiye"), ("twsn", "wtsn", "tswn"),
    ),
    "hi": Language(
        {"photo": ("तस्वीरें", "फ़ोटो", "फोटो"), "video": ("वीडियो",), "sound": ("रिकॉर्डिंग", "गाने", "ऑडियो"),
         "document": ("दस्तावेज़", "काग़ज़", "कागज़ात", "डॉक्यूमेंट"), "table": ("स्प्रेडशीट", "एक्सेल शीट"),
         None: ("फ़ाइलें", "फाइलें", "सब कुछ", "चीज़ें")},
        {"today": ("आज की", "आज के"), "yesterday": ("कल की", "कल के"), "this week": ("इस हफ़्ते की", "इस हफ्ते के"),
         "last week": ("पिछले हफ़्ते की", "पिछले हफ्ते के"), "this month": ("इस महीने की", "इस महीने के"),
         "last month": ("पिछले महीने की", "पिछले महीने के"), "this year": ("इस साल की", "इस साल के"),
         "last year": ("पिछले साल की", "पिछले साल के"), "in": ("{} की", "{} के", "{} में"),
         "before": ("{} से पहले की", "{} से पहले के"), "after": ("{} के बाद की", "{} के बाद के"),
         "since": ("{} से अब तक की", "{} से अब तक के")},
        ("{} की", "{} के", "{} ने भेजी", "{} की भेजी हुई", "{} के डाले हुए", "{} ने जो डाली"),
        ("मेरी", "मेरे", "मैंने जो डाली", "मेरे डाले हुए"), ("{} की", "{} के", "{} वाली", "{} का"),
        ("", "", "दिखाओ", "दिखाइए", "कहाँ हैं", "चाहिए"), ("twsn", "wtsn", "tswn"),
    ),
    "tx": Language(
        {"photo": ("photolu", "photos", "fotolu"), "video": ("videolu", "videos"), "sound": ("recordings", "paatalu"),
         "document": ("patralu", "documents", "kaagitalu"), "table": ("spreadsheets", "excel sheet"),
         None: ("files", "anni", "filelu")},
        {"today": ("ee roju", "eeroju"), "yesterday": ("ninna", "ninnati"), "this week": ("ee vaaram", "ee varam"),
         "last week": ("poyina vaaram", "gatha vaaram"), "this month": ("ee nela",),
         "last month": ("poyina nela", "gatha nela"), "this year": ("ee samvatsaram", "ee yedadi"),
         "last year": ("poyina samvatsaram", "gatha samvatsaram", "nirudu"), "in": ("{} lo", "{}"),
         "before": ("{} ki mundu", "{} mundu"), "after": ("{} tarvata",), "since": ("{} nunchi",)},
        ("{} pampina", "{} pettina", "{}", "{} ichina", "{} tisina"), ("naa", "nenu pettina", "nenu pampina"),
        ("{}", "{} gurinchi"), ("", "", "choopinchu", "kaavali", "ekkada unnayi"), ("twsn", "wtsn", "tswn"),
    ),
    "te": Language(
        {"photo": ("ఫోటోలు", "చిత్రాలు"), "video": ("వీడియోలు",), "sound": ("రికార్డింగులు", "పాటలు"),
         "document": ("పత్రాలు", "డాక్యుమెంట్లు"), "table": ("స్ప్రెడ్‌షీట్లు", "ఎక్సెల్ షీట్"),
         None: ("ఫైళ్లు", "అన్నీ", "ఫైల్స్")},
        {"today": ("ఈరోజు", "ఈ రోజు"), "yesterday": ("నిన్న", "నిన్నటి"), "this week": ("ఈ వారం",),
         "last week": ("గత వారం", "పోయిన వారం"), "this month": ("ఈ నెల",), "last month": ("గత నెల", "పోయిన నెల"),
         "this year": ("ఈ సంవత్సరం", "ఈ ఏడాది"), "last year": ("గత సంవత్సరం", "పోయిన సంవత్సరం", "గత ఏడాది"),
         "in": ("{} లో", "{}"), "before": ("{} కి ముందు",), "after": ("{} తర్వాత",), "since": ("{} నుంచి", "{} నుండి")},
        ("{} పంపిన", "{} పెట్టిన", "{}", "{} తీసిన"), ("నా", "నేను పెట్టిన", "నేను పంపిన"), ("{}", "{} గురించి"),
        ("", "", "చూపించు", "కావాలి", "ఎక్కడ"), ("twsn", "wtsn", "tswn"),
    ),
    "tm": Language(
        {"photo": ("photos", "pugaipadangal", "படங்கள்", "புகைப்படங்கள்"), "video": ("videos", "வீடியோக்கள்"),
         "sound": ("recordings", "பாடல்கள்"), "document": ("documents", "aavanangal", "ஆவணங்கள்"),
         "table": ("spreadsheet", "excel sheet"), None: ("files", "ellam", "கோப்புகள்")},
        {"today": ("innaiku", "இன்று"), "yesterday": ("nethu", "நேற்று"), "this week": ("indha vaaram", "இந்த வாரம்"),
         "last week": ("pona vaaram", "போன வாரம்"), "this month": ("indha maasam", "இந்த மாதம்"),
         "last month": ("pona maasam", "போன மாதம்"), "this year": ("indha varusham", "இந்த வருடம்"),
         "last year": ("pona varusham", "போன வருடம்", "கடந்த ஆண்டு"), "in": ("{}", "{} la"),
         "before": ("{} ku munnadi",), "after": ("{} ku apram",), "since": ("{} lerndhu",)},
        ("{} anuppiya", "{} pota", "{} அனுப்பிய", "{} oda"), ("en", "en oda", "naan pota", "என்", "நான் போட்ட"),
        ("{}", "{} pathi"), ("", "", "kaattu", "venum", "enga", "காட்டு"), ("twsn", "wtsn", "tswn"),
    ),
    "es": Language(
        {"photo": ("fotos", "las fotos", "imágenes"), "video": ("vídeos", "los videos"),
         "sound": ("grabaciones", "audios", "canciones"), "document": ("documentos", "los papeles"),
         "table": ("hojas de cálculo", "tablas"), None: ("archivos", "todo", "los archivos")},
        {"today": ("de hoy",), "yesterday": ("de ayer",), "this week": ("de esta semana",),
         "last week": ("de la semana pasada",), "this month": ("de este mes",), "last month": ("del mes pasado",),
         "this year": ("de este año",), "last year": ("del año pasado",), "in": ("de {}", "del {}", "en {}"),
         "before": ("de antes de {}", "anteriores a {}"), "after": ("después de {}",), "since": ("desde {}",)},
        ("de {}", "que añadió {}", "que subió {}", "que mandó {}"), ("que subí yo", "que añadí", "míos"),
        ("de {}", "sobre {}"), ("", "", "por favor"), ("nswt", "nstw", "nwst"),
    ),
    "fr": Language(
        {"photo": ("photos", "les photos", "les images"), "video": ("vidéos", "les vidéos"),
         "sound": ("enregistrements", "les chansons"), "document": ("documents", "les papiers"),
         "table": ("les tableaux", "feuilles de calcul"), None: ("fichiers", "tout", "les fichiers")},
        {"today": ("d'aujourd'hui",), "yesterday": ("d'hier",), "this week": ("de cette semaine",),
         "last week": ("de la semaine dernière",), "this month": ("de ce mois-ci",), "last month": ("du mois dernier",),
         "this year": ("de cette année",), "last year": ("de l'année dernière", "de l'an dernier"),
         "in": ("de {}", "en {}"), "before": ("d'avant {}",), "after": ("après {}",), "since": ("depuis {}",)},
        ("de {}", "ajoutés par {}", "que {} a envoyés", "que {} a partagés"), ("que j'ai ajoutés", "à moi"),
        ("de {}", "sur {}"), ("", "", "s'il te plaît"), ("nswt", "nstw", "nwst"),
    ),
    "de": Language(
        {"photo": ("Fotos", "Bilder", "die Fotos"), "video": ("Videos", "Filme"), "sound": ("Aufnahmen", "Lieder"),
         "document": ("Dokumente", "Unterlagen", "Papiere"), "table": ("Tabellen", "Excel-Tabellen"),
         None: ("Dateien", "alles", "alle Dateien")},
        {"today": ("von heute",), "yesterday": ("von gestern",), "this week": ("von dieser Woche",),
         "last week": ("von letzter Woche",), "this month": ("von diesem Monat",), "last month": ("vom letzten Monat",),
         "this year": ("von diesem Jahr",), "last year": ("vom letzten Jahr", "von letztem Jahr"),
         "in": ("aus {}", "von {}"), "before": ("von vor {}",), "after": ("nach {}",), "since": ("seit {}",)},
        ("von {}", "die {} hinzugefügt hat", "die {} geschickt hat"), ("von mir", "die ich hochgeladen habe"),
        ("über {}", "zu {}"), ("", "", "bitte"), ("nswt", "nstw", "nwst"),
    ),
}  # fmt: skip


def _abroad(
    dice: random.Random, code: str, kind: str | None, by: str | None, title: str | None, about: str | None,
    when: When | None,
) -> str | None:  # fmt: skip
    language, pick = LANGUAGES[code], dice.choice
    if when and when.name not in language.times:
        return None
    subject = about
    if title and code in ABROAD.get(title, {}) and pick((True, True, False)):
        subject = ABROAD[title][code]
    if by == "me":
        who = pick(language.mine)
    elif by:
        who = pick(language.by).format(IN_HINDI.get(by, by) if code == "hi" and pick((True, False)) else by)
    else:
        who = ""
    parts = {
        "t": pick(language.times[when.name]).format(when.year) if when else "",
        "w": who,
        "s": (pick(language.about).format(subject) if kind or by or when else subject) if subject else "",
        "n": pick(language.kinds[kind]) if kind or not subject else "",
    }
    return " ".join(
        part for part in [parts[one] for one in pick(language.order)] + [pick(language.ends)] if part
    )


def _mistyped(dice: random.Random, text: str, leave: set[str]) -> str:
    words = text.split()
    could = [
        i
        for i, word in enumerate(words)
        if len(word) > 4 and word.isascii() and word.isalpha() and word not in leave
    ]
    for at in dice.sample(could, min(len(could), dice.randint(1, 2))):
        word = words[at]
        i = dice.randint(1, len(word) - 2)
        words[at] = dice.choice((word[:i] + word[i + 1 :], word[:i] + word[i + 1] + word[i] + word[i + 2 :],
                                 word[:i] + word[i] + word[i:]))  # fmt: skip
    return " ".join(words)


# --- examples -------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Example:
    question: str
    form: dict[str, Any]
    world: World
    language: str


def one(seed: int) -> Example:
    dice = random.Random(seed)
    me, *people = dice.sample(PEOPLE[:-6], 1) + dice.sample(PEOPLE, dice.randint(3, 6))
    people = [name for name in people if name != me]
    today = date(2023, 1, 1) + timedelta(days=dice.randint(0, 6 * 365))
    subjects = {title: SUBJECTS[title] for title in dice.sample(sorted(SUBJECTS), 22)}
    owned = {name: dice.choice(OF_SOMEONE) for name in dice.sample(people, 2)}
    subjects |= {f"{name}'s {event}": SEEN for name, event in owned.items()}
    subjects |= {f"{me}'s {event}": SEEN for event in owned.values()}  # So that the name matters.
    world = World(today, me, tuple(people), subjects)

    title = dice.choice(
        [f"{name}'s {event}" for name, event in owned.items()] if dice.random() < 0.15 else sorted(subjects)
    )
    has_about = dice.random() < 0.62
    if not has_about or title.startswith(f"{me}'s "):
        title = None
    kind = dice.choice(subjects[title] if title else KINDS) if dice.random() < 0.6 else None
    by = dice.choice(("me", *people, *people)) if dice.random() < 0.5 else None
    when = _when(dice, today) if dice.random() < 0.55 else None
    if not (title or kind or by or when):
        kind = dice.choice(KINDS)
    if when and not (kind or by or title) and when.said.startswith("of "):
        when = When(when.since, when.until, when.said.replace("of ", "from ", 1), when.name, when.year)

    about = title
    words = [
        word
        for word in (title or "").replace("'s", "").lower().split()
        if word not in ("by", "the", "at", "of")
    ]
    language, question = "en", None
    if dice.random() < 0.5:
        language = dice.choice(("hx", "hx", "hi", "hi", "tx", "te", "tm", "es", "fr", "de"))
        question = _abroad(dice, language, kind, by, title, about, when)
    if question is None:
        language, question = "en", _english(dice, kind, by, about, when)
        if dice.random() < 0.2:
            question = _mistyped(dice, question, {me, *people})
    if dice.random() < 0.25:
        question = question.lower()
    form = {
        "words": words,
        "kind": kind,
        "by": by,
        "since": str(when.since) if when and when.since else None,
        "until": str(when.until) if when and when.until else None,
    }
    return Example(question, form, world, language)


def make(count: int, seed: int, *, but_not: Callable[[str], bool] = lambda _question: False) -> list[Example]:
    """This many different questions. Two calls with other seeds have none in common, except by accident."""
    made: dict[str, Example] = {}
    number = seed * 1_000_000
    while len(made) < count:
        example = one(number)
        number += 1
        if not but_not(example.question):
            made.setdefault(example.question.lower(), example)
    return list(made.values())
