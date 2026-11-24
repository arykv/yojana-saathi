"""Read a citizen profile out of free speech in Hindi, English or Hinglish.

Two layers:
  1. rules():   a fast deterministic reader for the common phrasings (always runs, costs nothing)
  2. llm():     Amazon Bedrock fills in anything the rules missed, returning strict JSON.
Rules win when both read the same field, so a model mistake can never override a clear statement.
"""
import json
import os
import re

NUM_WORDS = {
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6, "saat": 7,
    "aath": 8, "nau": 9, "das": 10, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "dedh": 1.5, "dhai": 2.5, "dhaai": 2.5,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10,
    "डेढ़": 1.5, "ढाई": 2.5,
}
SCALE = {"lakh": 100000, "lac": 100000, "लाख": 100000, "hazaar": 1000, "hazar": 1000, "thousand": 1000,
         "हज़ार": 1000, "हजार": 1000, "k": 1000, "crore": 10000000, "करोड़": 10000000}

OCCUPATION_WORDS = [
    ("farmer", r"\b(kisan|kisaan|farmer|farming|kheti|khet|किसान|खेती)\b"),
    ("student", r"\b(student|studying|padhai|padh(ta|ti|te)|college|school|class \d+|छात्र|छात्रा|पढ़ाई|पढ़)\b"),
    ("street_vendor", r"\b(thela|thele|rehdi|rehri|redi|street vendor|hawker|sabzi bech|ठेला|रेहड़ी|फेरीवाला)\b"),
    ("artisan", r"\b(carpenter|barhai|darzi|tailor|kumhar|potter|lohar|blacksmith|mochi|cobbler|weaver|bunkar|mistri|kaarigar|karigar|artisan|कारीगर|दर्जी|बढ़ई|कुम्हार|लोहार|मोची|बुनकर)\b"),
    ("domestic_worker", r"\b(domestic|maid|ghar ka kaam karti|kaamwali|घरेलू कामगार)\b"),
    ("construction_worker", r"\b(construction|mazdoori|majdoori|labour|labourer|mazdoor|majdoor|मज़दूर|मजदूर|दिहाड़ी)\b"),
    ("driver", r"\b(driver|auto chalata|rickshaw|e-rickshaw|ड्राइवर)\b"),
    ("self_employed", r"\b(dukaan|dukan|shop|business|vyapar|व्यापार|दुकान)\b"),
    ("salaried", r"\b(naukri karta|job karta|salaried|private job|company me)\b"),
    ("unemployed", r"\b(berozgar|unemployed|no job|naukri nahi|looking for (a )?job|बेरोज़गार|बेरोजगार)\b"),
    ("homemaker", r"\b(housewife|homemaker|grihini|गृहिणी)\b"),
    ("retired", r"\b(retired|retire|सेवानिवृत्त)\b"),
]

STATES = ["andhra pradesh", "arunachal pradesh", "assam", "bihar", "chhattisgarh", "goa", "gujarat", "haryana",
          "himachal pradesh", "jharkhand", "karnataka", "kerala", "madhya pradesh", "maharashtra", "manipur",
          "meghalaya", "mizoram", "nagaland", "odisha", "punjab", "rajasthan", "sikkim", "tamil nadu", "telangana",
          "tripura", "uttar pradesh", "uttarakhand", "west bengal", "delhi", "jammu and kashmir", "ladakh"]
STATE_ALIASES = {"up": "uttar pradesh", "mp": "madhya pradesh", "bengal": "west bengal", "tn": "tamil nadu",
                 "यूपी": "uttar pradesh", "बिहार": "bihar", "राजस्थान": "rajasthan"}


def _money(text):
    """'1.5 lakh' -> 150000, 'dedh lakh' -> 150000, '20,000' -> 20000, 'teen hazaar' -> 3000."""
    t = text.lower().replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(lakh|lac|लाख|hazaar|hazar|thousand|हज़ार|हजार|k|crore|करोड़)?", t)
    if m:
        return float(m.group(1)) * SCALE.get(m.group(2) or "", 1)
    m = re.search(r"(" + "|".join(map(re.escape, NUM_WORDS)) + r")\s+(lakh|lac|लाख|hazaar|hazar|thousand|हज़ार|हजार)", t)
    if m:
        return NUM_WORDS[m.group(1)] * SCALE[m.group(2)]
    return None


def rules(text):
    t = " " + text.lower() + " "
    p = {}
    for occ, pat in OCCUPATION_WORDS:
        if re.search(pat, t):
            p["occupation"] = occ
            break
    m = re.search(r"(\d{1,3})\s*(saal|sal|years?|yrs?|y/o|वर्ष|साल|ki umar|की उम्र)", t) or \
        re.search(r"(?:age|umar|umra|उम्र)\s*(?:is|hai|है)?\s*(\d{1,3})", t)
    if m:
        p["age"] = int(m.group(1))
    if re.search(r"\b(mahila|aurat|woman|female|lady|girl|beti hoon|main ek ladki|महिला|औरत|लड़की)\b", t) or \
            re.search(r"\b(karti hoon|karti hu|rehti hoon|rahti hoon|padhti|करती हूँ|रहती हूँ)\b", t):
        p["gender"] = "female"
    elif re.search(r"\b(purush|aadmi|man|male|ladka|karta hoon|karta hu|rehta hoon|rahta hoon|padhta|करता हूँ|रहता हूँ)\b", t):
        p["gender"] = "male"
    elif re.search(r"\b\w+ti (hoon|hu|hun)\b|\bki (hoon|hu)\b|\w+ती हूँ", t):
        p["gender"] = "female"
    elif re.search(r"\b\w+ta (hoon|hu|hun)\b|\bka (hoon|hu)\b|\w+ता हूँ", t):
        p["gender"] = "male"
    if re.search(r"\b(gaon|gaanv|village|gram|rural|गाँव|गांव)\b", t):
        p["area"] = "rural"
    elif re.search(r"\b(shehar|shahar|city|town|urban|metro|शहर)\b", t):
        p["area"] = "urban"
    m = re.search(r"(?:income|aamdani|kamai|kamata|kamati|earn\w*|salary|आमदनी|कमाई|आय)[^.]{0,30}?"
                  r"((?:\d[\d,.]*|" + "|".join(map(re.escape, NUM_WORDS)) + r")\s*(?:lakh|lac|लाख|hazaar|hazar|thousand|हज़ार|हजार|k)?)"
                  r"\s*(per month|a month|every month|mahina|mahine|monthly|month|महीना|महीने)?", t)
    if m:
        amt = _money(m.group(1))
        if amt:
            if m.group(2):
                p["monthly_income"] = amt
                p["annual_income"] = amt * 12
            else:
                p["annual_income"] = amt
    if "annual_income" not in p:
        m = re.search(r"(mahine|mahina|month|monthly|महीने|महीना)[^.]{0,12}?(\d[\d,.]*\s*(?:k|hazaar|hazar|thousand|हज़ार|हजार)?)"
                      r"[^.]{0,6}?(kamata|kamati|kamate|kamaata|kamaati|earn|कमाता|कमाती)", t) or \
            re.search(r"(\d[\d,.]*\s*(?:k|hazaar|hazar|thousand|हज़ार|हजार)?)\s*(?:rupees|rs|rupaye|रुपये)?\s*"
                      r"(mahina|mahine|per month|a month|monthly|महीना|महीने)", t)
        if m:
            amt = _money(m.group(2) if m.lastindex and m.lastindex >= 3 else m.group(1))
            if amt:
                p["monthly_income"] = amt
                p["annual_income"] = amt * 12
    for s in STATES:
        if s in t:
            p["state"] = s
    for k, v in STATE_ALIASES.items():
        if re.search(rf"\b{re.escape(k)}\b", t):
            p["state"] = v
    if re.search(r"\b(sc|dalit|anusuchit jati|अनुसूचित जाति)\b", t):
        p["social_category"] = "SC"
    elif re.search(r"\b(st|adivasi|tribal|anusuchit janjati|आदिवासी)\b", t):
        p["social_category"] = "ST"
    elif re.search(r"\b(obc|pichda|ओबीसी)\b", t):
        p["social_category"] = "OBC"
    elif re.search(r"\b(general|samanya|सामान्य)\b", t):
        p["social_category"] = "GEN"
    m = re.search(r"(\d+(?:\.\d+)?|" + "|".join(map(re.escape, NUM_WORDS)) + r")\s*(acre|ekad|ekar|bigha|hectare|एकड़|बीघा)", t)
    if m:
        n = float(m.group(1)) if m.group(1)[0].isdigit() else NUM_WORDS[m.group(1)]
        unit = m.group(2)
        p["land_hectares"] = round(n * (0.4047 if unit in ("acre", "ekad", "ekar", "एकड़") else
                                        0.25 if unit in ("bigha", "बीघा") else 1.0), 2)
        p["owns_farmland"] = True
    if re.search(r"\b(ration card|rashan card|राशन कार्ड)\b", t):
        p["has_ration_card"] = not re.search(r"(ration|rashan|राशन) card (nahi|nahin|नहीं)|no ration card", t)
    if re.search(r"\b(bpl)\b", t):
        p["is_bpl"] = True
    if re.search(r"\b(kachcha|kaccha|kutcha|jhuggi|jhopdi|kacha ghar|कच्चा|झुग्गी)\b", t):
        p["has_pucca_house"] = False
    elif re.search(r"\b(pakka ghar|pucca house|pakka makaan|पक्का)\b", t):
        p["has_pucca_house"] = True
    if re.search(r"\b(garbhvati|pregnant|गर्भवती)\b", t):
        p["is_pregnant"] = True
        p["gender"] = "female"
    if re.search(r"\b(vidhwa|widow|विधवा)\b", t):
        p["is_widow"] = True
        p["gender"] = "female"
    if re.search(r"\b(viklang|divyang|disabled|disability|handicap|दिव्यांग|विकलांग)\b", t):
        p["has_disability"] = True
    if re.search(r"(beti|bitiya|daughter|बेटी)", t):
        m2 = re.search(r"(beti|bitiya|daughter|बेटी)[^.]{0,20}?(\d{1,2})\s*(saal|sal|years?|साल)", t)
        if m2:
            p["has_daughter_under_10"] = int(m2.group(2)) < 10
    if re.search(r"(gas (connection )?(nahi|nahin)|no (lpg|gas)|chulha|लकड़ी|चूल्हा)", t):
        p["has_lpg"] = False
    if re.search(r"(bank (khata|account) (nahi|nahin)|no bank account|खाता नहीं)", t):
        p["has_bank_account"] = False
    elif re.search(r"(bank (khata|account) (hai|he)|have a bank account)", t):
        p["has_bank_account"] = True
    if re.search(r"(top \d+ ?%|percentile|topper)", t):
        p["class12_top20"] = True
    if re.search(r"\b(btech|b\.tech|engineering|polytechnic|diploma|pharmacy|iti)\b", t):
        p["technical_course"] = True
        p["study_level"] = "diploma" if re.search(r"(polytechnic|diploma|iti)", t) else "ug"
    elif re.search(r"\b(ba|bsc|bcom|b\.a|b\.sc|b\.com|graduation|college)\b", t):
        p.setdefault("study_level", "ug")
    m = re.search(r"class\s*(\d{1,2})|(\d{1,2})(?:th|vi|vin|वीं)\s*(?:class|kaksha|me|mein|में)", t)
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
Omit anything not clearly stated. 1 lakh = 100000. 1 acre = 0.4047 hectare.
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
