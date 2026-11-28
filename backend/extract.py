"""Read a citizen profile out of free speech in Hindi, English or Hinglish.

Two layers:
  1. rules():   a fast deterministic reader for the common phrasings (always runs, costs nothing)
  2. llm():     Amazon Bedrock fills in anything the rules missed, returning strict JSON.
Rules win when both read the same field, so a model mistake can never override a clear statement.
"""
import json
import os
import re
import unicodedata


def _nfc(s):
    """Phones and speech services write some Hindi letters in two ways; compare them in one form."""
    return unicodedata.normalize("NFC", s)


# Letters, digits and Devanagari vowel signs. Python's \b treats a vowel sign as a word break, so words
# such as खेती or विधवा would never match with it. The danda (।) is left out: it ends a sentence.
_W = r"\wऀ-ॣॱ-ॿ"


def _words(alternatives):
    """Match any of the alternatives as whole words, in Latin or Devanagari script."""
    return rf"(?<![{_W}])(?:{_nfc(alternatives)})(?![{_W}])"


# "not a farmer", "don't have a pucca house" ... and "pakka ghar nahi hai", "किसान नहीं हूँ".
_NOT_BEFORE = (rf"(?<![{_W}])(?:no|not|never|without|don't|dont|do not|doesn't|doesnt|does not)"
               r"(?:\s+(?:a|an|any|have|own|got|the))*\s*$")
_NOT_AFTER = _nfc(r"(?:\s+(?:hai|he|hoon|hu|ka|ki|ke|wala|wale|hamare|humare|mere|paas|pas|apna|apne|bhi|bilkul|"
                  r"card|list|family|parivar|se|me|mein|tak|koi|"
                  r"है|हूँ|हूं|का|की|के|वाला|वाले|हमारे|मेरे|पास|अपना|अपने|भी|बिल्कुल|"
                  r"कार्ड|सूची|लिस्ट|परिवार|से|में|तक|कोई)){0,3}"
                  rf"\s+(?:nahi|nahin|नहीं|नही)(?![{_W}])")


def _said(t, pattern):
    """True if stated, False if only ever denied, None if not mentioned."""
    result = None
    for m in re.finditer(_nfc(pattern), t):
        if re.search(_NOT_BEFORE, t[:m.start()]) or re.match(_NOT_AFTER, t[m.end():]):
            result = False
        else:
            return True
    return result


_DAUGHTER = r"beti|betiyan|betiyaan|betiya|bitiya|bachchi|daughters|daughter|बेटी|बेटियाँ|बेटियां|बेटियों|बिटिया|बच्ची"
_CHILD = _DAUGHTER + r"|beta|bete|son|bachcha|child|बेटा|बेटे|बच्चा"
_UNIT = r"(?:saal|sal|years?|yrs?|साल|वर्ष)"
_SELF = r"main|mai|umar|umra|age|i am|i'm|मैं|उम्र"
_CHILD_AGE = [_nfc(p) for p in (
    # "beti ki umar 6", "son's age is 6"
    rf"(?P<child>{_words(_CHILD)})(?:'s|\s+(?:ki|ka|की|का))?\s+(?:umar|umra|age|उम्र)(?:\s+(?:is|hai|है))?"
    rf"\s+(?P<n>\d{{1,2}})(?:\s*{_UNIT})?",
    # "beti 6 saal", "daughter is 6 years"
    rf"(?P<child>{_words(_CHILD)})(?:(?!{_words(_SELF)})[^.,;!?।\d]){{0,20}}?(?P<n>\d{{1,2}})"
    rf"(?:\s*(?:and|aur|और|&)\s*(?P<n2>\d{{1,2}}))?\s*{_UNIT}",                  # "daughters are 6 and 8 years"
    # "6 saal ki beti", "6-year-old daughter"
    rf"(?P<n>\d{{1,2}})[\s-]*{_UNIT}(?:[\s-]+old)?(?:\s+(?:ki|ka|की|का))?\s+(?P<child>{_words(_CHILD)})",
)]


def _child_ages(t):
    """Take children's ages out of the sentence, so they are never read as the speaker's own age."""
    daughters = []
    for pattern in _CHILD_AGE:
        for m in list(re.finditer(pattern, t)):
            if re.fullmatch(_words(_DAUGHTER), m.group("child")):
                daughters += [int(n) for n in (m.group("n"), m.groupdict().get("n2")) if n]
            t = t[:m.start()] + " " * (m.end() - m.start()) + t[m.end():]
    return t, daughters


NUM_WORDS = {_nfc(k): v for k, v in {
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6, "saat": 7,
    "aath": 8, "nau": 9, "das": 10, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "dedh": 1.5, "dhai": 2.5, "dhaai": 2.5,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10,
    "डेढ़": 1.5, "ढाई": 2.5,
}.items()}
SCALE = {_nfc(k): v for k, v in {
    "lakh": 100000, "lac": 100000, "लाख": 100000, "hazaar": 1000, "hazar": 1000, "thousand": 1000,
    "हज़ार": 1000, "हजार": 1000, "k": 1000, "crore": 10000000, "करोड़": 10000000,
}.items()}
_UNITS = "|".join(u for u in SCALE if u != "k") + r"|k(?![a-z])"      # "35 ke" is not 35,000
_NUMS = "|".join(map(re.escape, NUM_WORDS))

OCCUPATION_WORDS = [(occupation, _words(pattern)) for occupation, pattern in (
    ("farmer", r"kisan|kisaan|kisani|kisano|kisanon|किसानी|किसानों|farmer|farming|kheti|khet|किसान|खेती"),
    ("student", r"student|studying|padhai|padh(?:ta|ti|te)|college|school|class \d+|छात्र|छात्रा|विद्यार्थी|पढ़ाई|पढ़|पढ़ता|पढ़ती|पढ़ते"),
    ("street_vendor", r"thela|thele|rehdi|rehri|redi|street vendor|hawker|sabzi bech|ठेला|रेहड़ी|फेरीवाला"),
    ("artisan", r"carpenter|barhai|darzi|tailor|kumhar|potter|lohar|blacksmith|mochi|cobbler|weaver|bunkar|mistri|kaarigar|karigar|karigari|bunkari|artisan|कारीगर|कारीगरी|बुनकरी|दर्जी|बढ़ई|कुम्हार|लोहार|मोची|बुनकर"),
    ("domestic_worker", r"domestic|maid|ghar ka kaam karti|kaamwali|घरेलू कामगार"),
    ("construction_worker", r"construction|mazdoori|majdoori|labour|labourer|mazdoor|majdoor|मज़दूर|मजदूर|मज़दूरी|मजदूरी|दिहाड़ी"),
    ("driver", r"driver|driveri|ड्राइवरी|auto chalata|rickshaw|e-rickshaw|ड्राइवर"),
    ("self_employed", r"dukaan|dukan|dukandar|दुकानें|दुकानदार|दुकानदारी|shop|shops|business|vyapar|व्यापार|दुकान"),
    ("salaried", r"naukri karta|job karta|salaried|private job|company me"),
    ("unemployed", r"berozgar|unemployed|no job|naukri nahi|looking for (?:a )?job|बेरोज़गार|बेरोजगार"),
    ("homemaker", r"housewife|homemaker|grihini|गृहिणी"),
    ("retired", r"retired|retire|सेवानिवृत्त"),
)]

STATES = ["andhra pradesh", "arunachal pradesh", "assam", "bihar", "chhattisgarh", "goa", "gujarat", "haryana",
          "himachal pradesh", "jharkhand", "karnataka", "kerala", "madhya pradesh", "maharashtra", "manipur",
          "meghalaya", "mizoram", "nagaland", "odisha", "punjab", "rajasthan", "sikkim", "tamil nadu", "telangana",
          "tripura", "uttar pradesh", "uttarakhand", "west bengal", "delhi", "jammu and kashmir", "ladakh"]
STATE_ALIASES = {"up": "uttar pradesh", "mp": "madhya pradesh", "bengal": "west bengal", "tn": "tamil nadu",
                 "यूपी": "uttar pradesh", "बिहार": "bihar", "राजस्थान": "rajasthan"}


def _money(text):
    """'1.5 lakh' -> 150000, 'dedh lakh' -> 150000, '20,000' -> 20000, 'teen hazaar' -> 3000."""
    t = _nfc(text.lower().replace(",", ""))
    m = re.search(rf"(\d+(?:\.\d+)?)\s*({_UNITS})?", t)
    if m:
        return float(m.group(1)) * SCALE.get(m.group(2) or "", 1)
    m = re.search(rf"({_NUMS})\s+({_UNITS})", t)
    if m:
        return NUM_WORDS[m.group(1)] * SCALE[m.group(2)]
    return NUM_WORDS.get(t.strip(" .!?।"))


def rules(text):
    t = _nfc(" " + text.lower() + " ")
    p = {}

    def search(pattern, where):
        return re.search(_nfc(pattern), where)

    for occupation, pattern in OCCUPATION_WORDS:
        if _said(t, pattern):
            p["occupation"] = occupation
            break

    own, daughters = _child_ages(t)       # "own" is the sentence without the children's ages
    if daughters:
        p["has_daughter_under_10"] = min(daughters) < 10
    m = search(r"(\d{1,3})\s*(saal|sal|years?|yrs?|y/o|वर्ष|साल|ki umar|की उम्र)", own) or \
        search(r"(?:age|umar|umra|उम्र|आयु)\s*(?:is|hai|है)?\s*(\d{1,3})", own)
    if m:
        p["age"] = int(m.group(1))

    if search(_words(r"mahila|aurat|woman|female|lady|girl|beti hoon|main ek ladki|housewife|grihini|महिला|औरत|लड़की|गृहिणी"), own) or \
            search(_words(r"karti hoon|karti hu|rehti hoon|rahti hoon|padhti|करती हूँ|करती हूं|रहती हूँ|रहती हूं"), own):
        p["gender"] = "female"
    elif search(_words(r"purush|aadmi|man|male|ladka|karta hoon|karta hu|rehta hoon|rahta hoon|padhta|करता हूँ|करता हूं|रहता हूँ|रहता हूं|पुरुष|आदमी"), own):
        p["gender"] = "male"
    elif search(r"\b\w+ti (hoon|hu|hun)\b|\bki (hoon|hu)\b|ती (?:हूँ|हूं)", own):
        p["gender"] = "female"
    elif search(r"\b\w+ta (hoon|hu|hun)\b|\bka (hoon|hu)\b|ता (?:हूँ|हूं)", own):
        p["gender"] = "male"

    if _said(t, _words(r"gaon|gaanv|village|gram|rural|गाँव|गांव|गाँवों|गांवों|ग्रामीण")):
        p["area"] = "rural"
    elif _said(t, _words(r"shehar|shahar|shahri|city|town|urban|metro|शहर|शहरी|शहरों")):
        p["area"] = "urban"

    m = search(r"(?:income|aamdani|kamai|kamata|kamati|earn\w*|salary|आमदनी|कमाई|आय(?![ऀ-ॣ]))[^.।]{0,30}?"
               rf"((?:\d[\d,.]*|{_NUMS})\s*(?:{_UNITS})?)"
               r"\s*(per month|a month|every month|mahina|mahine|monthly|month|महीना|महीने)?", own)
    if m:
        amount = _money(m.group(1))
        if amount:
            if m.group(2):
                p["monthly_income"] = amount
                p["annual_income"] = amount * 12
            else:
                p["annual_income"] = amount
    if "annual_income" not in p:
        number = r"\d[\d,.]*\s*(?:k(?![a-z])|hazaar|hazar|thousand|हज़ार|हजार)?"
        before = search(rf"(?:mahine|mahina|month|monthly|महीने|महीना)[^.]{{0,12}}?({number})"
                        r"[^.]{0,6}?(?:kamata|kamati|kamate|kamaata|kamaati|earn|कमाता|कमाती)", own)
        after = search(rf"({number})\s*(?:rupees|rs|rupaye|रुपये)?\s*"
                       r"(?:mahina|mahine|per month|a month|monthly|महीना|महीने)", own)
        m = before or after
        if m:
            amount = _money(m.group(1))
            if amount:
                p["monthly_income"] = amount
                p["annual_income"] = amount * 12

    for state in STATES:
        if search(_words(re.escape(state)), t):
            p["state"] = state
    for alias, state in STATE_ALIASES.items():
        if search(_words(re.escape(alias)), t):
            p["state"] = state
    for code, pattern in (("SC", r"sc|dalit|anusuchit jati|अनुसूचित जाति"),
                          ("ST", r"st|adivasi|tribal|anusuchit janjati|आदिवासी|अनुसूचित जनजाति"),
                          ("OBC", r"obc|pichda|ओबीसी"),
                          ("GEN", r"general|samanya|सामान्य")):
        if _said(t, _words(pattern)):
            p["social_category"] = code
            break

    m = search(rf"(\d+(?:\.\d+)?|{_NUMS})\s*(acre|ekad|ekar|bigha|hectare|एकड़|बीघा)", t)
    if m:
        n = float(m.group(1)) if m.group(1)[0].isdigit() else NUM_WORDS[m.group(1)]
        unit = m.group(2)
        per_unit = 0.4047 if unit in ("acre", "ekad", "ekar", _nfc("एकड़")) else \
            0.25 if unit in ("bigha", _nfc("बीघा")) else 1.0
        p["land_hectares"] = round(n * per_unit, 2)
        p["owns_farmland"] = True

    ration = _said(t, _words(r"ration card|rashan card|राशन कार्ड"))
    if ration is not None:
        p["has_ration_card"] = ration
    bpl = _said(t, _words(r"bpl|बीपीएल"))
    if bpl is not None:
        p["is_bpl"] = bpl
    if _said(t, _words(r"kachcha|kaccha|kutcha|kacha ghar|jhuggi|jhopdi|कच्चा|झुग्गी")):
        p["has_pucca_house"] = False
    else:
        pucca = _said(t, _words(r"(?:pakka|pucca) (?:ghar|makaan|makan|house|home)|(?:ghar|makaan|makan) (?:pakka|pucca)|पक्का (?:घर|मकान)|(?:घर|मकान) पक्का"))
        if pucca is not None:
            p["has_pucca_house"] = pucca
    for field, pattern, women_only in (
            ("is_pregnant", r"garbhvati|pregnant|गर्भवती", True),
            ("is_widow", r"vidhwa|widow|विधवा", True),
            ("has_disability", r"viklang|divyang|disabled|disability|handicap|handicapped|दिव्यांग|विकलांग", False)):
        stated = _said(t, _words(pattern))
        if stated is not None:
            p[field] = stated
            if stated and women_only:
                p["gender"] = "female"

    if search(r"gas (connection )?(nahi|nahin)|lpg (connection )?(nahi|nahin)|no (lpg|gas)|(do not|don't|dont) have (a )?(gas|lpg)|"
              r"chulh|चूल्ह|लकड़ी (पर|से)|(गैस|एलपीजी)( कनेक्शन)? (नहीं|नही)", t):
        p["has_lpg"] = False
    if search(r"bank (khata|account) (nahi|nahin)|no bank account|खाता नहीं", t):
        p["has_bank_account"] = False
    elif search(r"bank (khata|account) (hai|he)|have a bank account|बैंक खाता है", t):
        p["has_bank_account"] = True
    if re.search(r"(top \d+ ?%|percentile|topper)", t):
        p["class12_top20"] = True
    if re.search(r"\b(btech|b\.tech|engineering|polytechnic|diploma|pharmacy|iti)\b", t):
        p["technical_course"] = True
        p["study_level"] = "diploma" if re.search(r"\b(polytechnic|diploma|iti)\b", t) else "ug"
    elif re.search(r"\b(ba|bsc|bcom|b\.a|b\.sc|b\.com|graduation|college)\b", t):
        p.setdefault("study_level", "ug")
    m = search(r"class\s*(\d{1,2})|(\d{1,2})(?:th|vi|vin|वीं)\s*(?:class|kaksha|me|mein|में)", own)
    if m:
        c = int(m.group(1) or m.group(2))
        p["study_level"] = "8" if c <= 8 else "9-10" if c <= 10 else "11-12"
    if p.get("study_level") and "occupation" not in p:
        p["occupation"] = "student"
    return p


EXTRACT_PROMPT = """You read what an Indian citizen said (Hindi, English or Hinglish) and extract facts for a
welfare-scheme eligibility check. Return ONLY a JSON object with any of these keys you are confident about:
age (int), gender ("male"|"female"|"other"), occupation ("farmer"|"student"|"street_vendor"|"artisan"|
"unorganised_worker"|"domestic_worker"|"construction_worker"|"driver"|"self_employed"|"salaried"|"unemployed"|
"homemaker"|"retired"), annual_income (rupees, whole family, int), monthly_income (int), area ("rural"|"urban"),
state (lowercase English name), social_category ("SC"|"ST"|"OBC"|"GEN"), owns_farmland (bool), land_hectares (float),
has_pucca_house (bool), owns_house (bool), has_ration_card (bool), is_bpl (bool), has_lpg (bool),
has_bank_account (bool), has_daughter_under_10 (bool), is_pregnant (bool), is_widow (bool), has_disability (bool),
study_level ("8"|"9-10"|"11-12"|"diploma"|"ug"|"pg"), class12_top20 (bool, top 20% of class 12 board), technical_course (bool),
income_tax_payer (bool), govt_employee (bool), has_epf_esic_nps (bool), wants_business_loan (bool).
Omit anything not clearly stated. 1 lakh = 100000. 1 acre = 0.4047 hectare. Never report a child's or other
relative's age as the speaker's age.
If the message is an answer to this question, read it in that light: {question}
Message: {text}"""


def llm(text, question=""):
    """Amazon Bedrock (Converse API). Returns {} when Bedrock is not configured."""
    model = os.environ.get("BEDROCK_MODEL_ID")
    if not model:
        return {}
    import boto3
    client = boto3.client("bedrock-runtime")
    resp = client.converse(
        modelId=model,
        messages=[{"role": "user", "content": [{"text": EXTRACT_PROMPT.format(text=text, question=question)}]}],
        inferenceConfig={"maxTokens": 400, "temperature": 0},
    )
    out = resp["output"]["message"]["content"][0]["text"]
    m = re.search(r"\{.*\}", out, re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        return {}
    return {k: v for k, v in data.items() if v is not None}


def extract(text, question=""):
    p = {}
    try:
        p.update(llm(text, question))
    except Exception as e:  # never fail a user because the model call failed
        print("bedrock extract failed:", e)
    p.update(rules(text))   # explicit phrasing beats the model
    return p
