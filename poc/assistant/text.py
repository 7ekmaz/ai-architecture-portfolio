"""Arabic and English text helpers, shared by indexing and by questions so both sides match."""
import re

DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
LETTER_FORMS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ـ": None})
DIACRITICS = re.compile("[\u064b-\u0652]")
WORD = re.compile(r"[a-z]{1,4}-\d+|[a-z0-9]+|[\u0621-\u064a]+")      # "e-417" stays one word
ARABIC = re.compile("[\u0621-\u064a]")

STOPWORDS = set(
    "a an and any are as at be been by can could do does for from has have how i if in is it its long many me much my "
    "now of on or our please say should tell that the their them then there they this to us was we what when where "
    "which who will with would you your "
    "في من علي الي عن هل ما ماذا هو هي هذا هذه كم مع او ان اذا لا كيف متي".split()
)


def normalise(text):
    text = text.lower().translate(DIGITS)
    return DIACRITICS.sub("", text).translate(LETTER_FORMS)


def stem(word):
    """A deliberately crude stemmer: enough for a demo, applied the same way to documents and questions."""
    if ARABIC.search(word):
        for prefix in ("وال", "بال", "كال", "فال", "لل", "ال", "ل", "ب", "و"):
            if word.startswith(prefix) and len(word) - len(prefix) >= 3:
                word = word[len(prefix):]
                break
        for suffix in ("ها", "هم", "ات", "ون", "ين", "يه", "ه", "ي", "ا"):
            if word.endswith(suffix) and len(word) - len(suffix) >= 3:
                return word[:-len(suffix)]
        return word
    if "-" in word:
        return word.replace("-", "")
    if word.endswith("ies") and len(word) > 4:
        word = word[:-3] + "y"
    elif word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    return word[:6]                      # delivery, delivered, deliver -> "delive"


def tokens(text):
    return [stem(word) for word in WORD.findall(normalise(text)) if word not in STOPWORDS]


def numbers(text):
    """Every number in the text, written one way: "1,500" and "١٥٠٠" both become "1500"."""
    plain = re.sub(r"(?<=\d),(?=\d{3})", "", text.translate(DIGITS))
    return set(re.findall(r"\d+(?:\.\d+)?", plain))


def sentences(text):
    parts = re.split(r"(?<=[.!?؟])\s+|\n+", text)
    return [part.strip() for part in parts if part.strip()]


def is_arabic(text):
    letters = re.findall(r"[a-zA-Z\u0621-\u064a]", text)
    return bool(letters) and sum(1 for c in letters if ARABIC.match(c)) > len(letters) / 2


def estimate_tokens(text):
    """Rough size in LLM tokens: about 4 characters each in English, about 2.5 in Arabic."""
    return round(len(text) / (2.5 if is_arabic(text) else 4))
