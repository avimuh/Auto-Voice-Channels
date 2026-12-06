import string
import unicodedata
from functools import lru_cache
from utils import match_case

mc = match_case

digits = {
    "0": "Zero",
    "1": "One",
    "2": "Two",
    "3": "Three",
    "4": "Four",
    "5": "Five",
    "6": "Six",
    "7": "Seven",
    "8": "Eight",
    "9": "Nine",
}


def uwu(s):
    """Sources:
    https://github.com/QuazzyWazzy/UwU-fy
    https://github.com/mackyclemen/uwu-cpp
    https://github.com/mackyclemen/uwu-android
    """

    # Rs & Ls to Ws
    s = s.translate(str.maketrans("rlRL", "wwWW"))

    # Japanize?
    trans = [
        [["wove"], "wuv"],
        [["wewcome"], "youkoso"],
        [["is that so"], "naruhodo"],
        [["that's why", "thats why"], "dakara"],
        [["what"], "nani"],
        [["when"], "itsu"],
        [["the"], "za"],
        [["wowwd"], "warudo"],
        [["good morning"], "ohayou"],
        [["good aftewnoon"], "konnichiwa"],
        [["good night"], "oyasumi"],
        [["thank you", "thanks", "tnx", "ty"], "arigatou"],
        [["bye bye", "bye", "goodbye"], "sayonara"],
        [["sowwy", "apowogies"], "gomenasai"],
        [["my bad"], "warukatta"],
        [["excuse me"], "sumimasen"],
        [["wife"], "waifu"],
        [["husband"], "hasubando"],
        [["cute"], "kawaii"],
        [["nice"], "suteki"],
        [["bad"], "warui"],
        [["coow"], "sugoi"],
        [["handsome"], "kakkoi"],
        [["idiot"], "baka"],
        [["dumb", "dumbass"], "aho"],
        [["undewstand"], "wakarimasu"],
        [["undewstood"], "wakatta"],
        [["dead"], "deddo"],
        [["shut up", "shut the fuck up", "stfu", "shutup", "shattap"], "urusai"],
        [["fuck"], "fack"],
        [["fucked"], "facked"],
        [["fucking"], "facking"],
        [["this is bad", "oh no", "that's bad", "thats bad"], "yabai"],
        [["name"], "namae"],
        [["sistew"], "oneesan"],
        [["bwothew"], "oniichan"],
        [["wittwe sistew"], "imouto"],
        [["wittwe bwothew"], "otouto"],
        [["fwiends"], "fwends"],
        [["fwiend"], "fwend"],
        [["awwy", "awwies", "comnrade", "comrades"], "nakama"],
        [["enemy", "enemies", "nemesis"], "teki"],
        [["see you", "see ya"], "mata ne"],
        [["good wuck", "goodwuck", "do your best", "you got this"], "ganbatte"],
        [["dog"], "inu"],
        [["cat"], "neko"],
        [["with"], "wid"],
        [["without"], "widout"],
    ]
    trans_d = {}
    for t in trans:
        for w in t[0]:
            trans_d[w] = t[1]
    s = " ".join([mc(trans_d[w.lower()], w) if w.lower() in trans_d else w for w in s.split(" ")])

    replacements = {
        "no": "nyo",
        "mo": "myo",
        "No": "Nyo",
        "Mo": "Myo",
        "NO": "NYO",
        "MO": "MYO",
        "hu": "hoo",
        "Hu": "Hoo",
        "HU": "HOO",
        "th": "d",
        "Th": "D",
        "TH": "D",
    }
    for r, rv in replacements.items():
        s = s.replace(r, rv)

    return s


def _build_small_caps_table():
    chars = {}
    for c in string.ascii_lowercase:
        try:
            chars[c] = unicodedata.lookup("LATIN LETTER SMALL CAPITAL " + c)
        except KeyError:
            pass
    return str.maketrans(chars)


_SMALL_CAPS_TABLE = _build_small_caps_table()


def small_caps(s):
    return s.translate(_SMALL_CAPS_TABLE)


@lru_cache(maxsize=None)
def _math_table(mode):
    chars = {}
    for c in string.ascii_letters + string.digits:
        if c.isdigit():
            case, nc = "Digit", digits[c]
        elif c.islower():
            case, nc = "Small", c
        else:
            case, nc = "Capital", c
        try:
            chars[c] = unicodedata.lookup("Mathematical {} {} {}".format(mode, case, nc))
        except KeyError:
            pass
    return str.maketrans(chars)


def mathematical_unicode(mode, s):
    return s.translate(_math_table(mode))


STYLES = {
    "bold": "Bold",
    "italic": "Italic",
    "bolditalic": "Bold Italic",
    "script": "Script",
    "boldscript": "Bold Script",
    "fraktur": "Fraktur",
    "boldfraktur": "Bold Fraktur",
    "double": "Double-Struck",
    "sans": "Sans-Serif",
    "boldsans": "Sans-Serif Bold",
    "italicsans": "Sans-Serif Italic",
    "bolditalicsans": "Sans-Serif Bold Italic",
    "mono": "Monospace",
}
