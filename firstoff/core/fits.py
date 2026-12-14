"""ISO 286 fits: what H7 or g6 means in millimetres.

Limits in micrometres from 3 to 400 mm, read on 14 December 2026 from roymech.co.uk/Useful_Tables/ISO_Tolerances
(ISO_286_2H.html and ISO_286_2s.html). Sizes outside that range are refused, because they were not checked.
"""
import re

TOPS = (6, 10, 18, 30, 50, 80, 120, 180, 250, 315, 400)
_ = {
    "F8": "28/10 35/13 43/16 53/20 64/25 76/30 90/36 106/43 122/50 137/56 151/62",
    "G7": "16/4 20/5 24/6 28/7 34/9 40/10 47/12 54/14 61/15 69/17 75/18",
    "H6": "8/0 9/0 11/0 13/0 16/0 19/0 22/0 25/0 29/0 32/0 36/0",
    "H7": "12/0 15/0 18/0 21/0 25/0 30/0 35/0 40/0 46/0 52/0 57/0",
    "H8": "18/0 22/0 27/0 33/0 39/0 46/0 54/0 63/0 72/0 81/0 89/0",
    "H9": "30/0 36/0 43/0 52/0 62/0 74/0 87/0 100/0 115/0 130/0 140/0",
    "H10": "48/0 58/0 70/0 84/0 100/0 120/0 140/0 160/0 185/0 210/0 230/0",
    "H11": "75/0 90/0 110/0 130/0 160/0 190/0 220/0 250/0 290/0 320/0 360/0",
    "JS7": "6/-6 7.5/-7.5 9/-9 10.5/-10.5 12.5/-12.5 15/-15 17.5/-17.5 20/-20 23/-23 26/-26 28.5/-28.5",
    "K7": "3/-9 5/-10 6/-12 6/-15 7/-18 9/-21 10/-25 12/-28 13/-33 16/-36 17/-40",
    "N7": "-4/-16 -4/-19 -5/-23 -7/-28 -8/-33 -9/-39 -10/-45 -12/-52 -14/-60 -14/-66 -16/-73",
    "P7": "-8/-20 -9/-24 -11/-29 -14/-35 -17/-42 -21/-51 -24/-59 -28/-68 -33/-79 -36/-88 -41/-98",
    "f7": "-10/-22 -13/-28 -16/-34 -20/-41 -25/-50 -30/-60 -36/-71 -43/-83 -50/-96 -56/-108 -62/-119",
    "g6": "-4/-12 -5/-14 -6/-17 -7/-20 -9/-25 -10/-29 -12/-34 -14/-39 -15/-44 -17/-49 -18/-54",
    "h6": "0/-8 0/-9 0/-11 0/-13 0/-16 0/-19 0/-22 0/-25 0/-29 0/-32 0/-36",
    "h7": "0/-12 0/-15 0/-18 0/-21 0/-25 0/-30 0/-35 0/-40 0/-46 0/-52 0/-57",
    "h9": "0/-30 0/-36 0/-43 0/-52 0/-62 0/-74 0/-87 0/-100 0/-115 0/-130 0/-140",
    "h11": "0/-75 0/-90 0/-110 0/-130 0/-160 0/-190 0/-220 0/-250 0/-290 0/-320 0/-360",
    "k6": "9/1 10/1 12/1 15/2 18/2 21/2 25/3 28/3 33/4 36/4 40/4",
    "m6": "12/4 15/6 18/7 21/8 25/9 30/11 35/13 40/15 46/17 52/20 57/21",
    "n6": "16/8 19/10 23/12 28/15 33/17 39/20 45/23 52/27 60/31 66/34 73/37",
    "p6": "20/12 24/15 29/18 35/22 42/26 51/32 59/37 68/43 79/50 88/56 98/62"}
TABLE = {k: [tuple(float(n) / 1000 for n in pair.split("/")) for pair in v.split()] for k, v in _.items()}
HOLES = [k for k in TABLE if k[0].isupper()]
SHAFTS = [k for k in TABLE if k[0].islower()]
USES = {"H7/g6": "Slides and turns freely, located", "H7/h6": "Slides by hand, no play to speak of", "H7/k6": "Located, light tap to fit", "H7/n6": "Located firmly, pressed in",
        "H7/p6": "Pressed in to stay", "H8/f7": "Runs with clearance, oiled", "H11/h11": "Loose, position does not matter"}


def limits(code, size):
    """(plus, minus) as the rest of the program writes them: largest is size + plus, smallest is size - minus."""
    if code not in TABLE:
        raise ValueError(f"{code} is not in the table. Use one of: {', '.join(TABLE)}.")
    if not 3 < size <= 400:
        raise ValueError("The table covers sizes over 3 and up to 400 mm. Type the limits as numbers instead.")
    up, low = TABLE[code][next(i for i, t in enumerate(TOPS) if size <= t)]
    return up, -low


def wider(code, size, half):
    """The next grade of the same letter that is at least ±half wide, or None. H7 becomes H8 or H9, never another letter."""
    letter, grade = re.fullmatch(r"([A-Za-z]+)(\d+)", code).groups()
    for g in range(int(grade) + 1, 12):
        if (c := f"{letter}{g}") in TABLE:
            plus, minus = limits(c, size)
            if (plus + minus) / 2 >= half - 1e-9:
                return c
    return None


def read(text):
    """What someone typed for a tolerance: "H7", "±0.05", "0.05", "+0.1 -0.02", "+0.02 / 0". Returns {"fit": ...} or {"plus", "minus"}."""
    t = text.strip().replace("−", "-").replace(",", ".")
    if t in TABLE:
        return {"fit": t}
    if m := re.fullmatch(r"(?:±|\+/?-)?\s*(\d*\.?\d+)", t):
        return {"plus": float(m[1]), "minus": float(m[1])}
    n = re.findall(r"[+-]?\s*\d*\.?\d+", t)
    if len(n) == 2:
        a, b = (float(x.replace(" ", "")) for x in n)
        up, low = max(a, b), min(a, b)
        if up > low:
            return {"plus": up, "minus": -low}
    raise ValueError("Type ±0.05, +0.1 −0.02, or a fit such as H7.")
