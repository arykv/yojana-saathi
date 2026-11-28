"""Yojana Saathi eligibility engine.

The LLM never decides eligibility. Each scheme is a set of explicit conditions over a citizen
profile. The engine evaluates each condition three ways (pass, fail, unknown), so it can tell:
  - eligible:  every condition passes
  - likely:    conditions pass, but final selection is from a government list we cannot see
  - possible:  nothing fails yet, but some facts are still unknown
  - no:        some condition fails
and it picks the single next question that settles the most undecided schemes.
"""
import json
from pathlib import Path

SCHEMES = json.loads((Path(__file__).with_name("schemes.json")).read_text(encoding="utf-8"))["schemes"]

# How to ask for each profile field, and how to read the answer when it comes back as a button.
QUESTIONS = {
    "age": {"en": "How old are you?", "hi": "आपकी उम्र कितनी है?", "type": "number"},
    "gender": {"en": "Are you a man or a woman?", "hi": "आप पुरुष हैं या महिला?", "type": "choice",
               "options": [["male", "Man", "पुरुष"], ["female", "Woman", "महिला"], ["other", "Other", "अन्य"]]},
    "occupation": {"en": "What do you do for a living?", "hi": "आप क्या काम करते हैं?", "type": "choice",
                   "options": [["farmer", "Farmer", "किसान"], ["student", "Student", "छात्र"],
                               ["street_vendor", "Street vendor", "रेहड़ी-पटरी"], ["artisan", "Artisan / craftsperson", "कारीगर"],
                               ["unorganised_worker", "Daily-wage worker", "दिहाड़ी मज़दूर"],
                               ["self_employed", "Own small business", "अपना छोटा व्यवसाय"],
                               ["salaried", "Salaried job", "नौकरी"], ["unemployed", "Looking for work", "बेरोज़गार"],
                               ["homemaker", "Homemaker", "गृहिणी"], ["retired", "Retired", "सेवानिवृत्त"]]},
    "annual_income": {"en": "Roughly how much does your whole family earn in a year?",
                      "hi": "पूरे परिवार की सालाना आमदनी लगभग कितनी है?", "type": "number"},
    "monthly_income": {"en": "About how much do you earn a month?", "hi": "आप महीने में लगभग कितना कमाते हैं?", "type": "number"},
    "area": {"en": "Do you live in a village or a town/city?", "hi": "आप गाँव में रहते हैं या शहर में?", "type": "choice",
             "options": [["rural", "Village", "गाँव"], ["urban", "Town / city", "शहर"]]},
    "has_pucca_house": {"en": "Does your family own a pucca (brick/concrete) house?", "hi": "क्या आपके परिवार का पक्का मकान है?", "type": "bool"},
    "owns_house": {"en": "Is the house you live in your own?", "hi": "क्या आप जिस घर में रहते हैं वह आपका अपना है?", "type": "bool"},
    "owns_farmland": {"en": "Is the farmland in your family's name?", "hi": "क्या खेत की ज़मीन आपके परिवार के नाम पर है?", "type": "bool"},
    "land_hectares": {"en": "How much land do you have, in acres?", "hi": "आपके पास कितनी ज़मीन है (एकड़ में)?", "type": "acres"},
    "income_tax_payer": {"en": "Does anyone in your family pay income tax?", "hi": "क्या परिवार में कोई इनकम टैक्स भरता है?", "type": "bool"},
    "govt_employee": {"en": "Is anyone in your family a government employee?", "hi": "क्या परिवार में कोई सरकारी कर्मचारी है?", "type": "bool"},
    "has_epf_esic_nps": {"en": "Do you have PF, ESIC or NPS from a job?", "hi": "क्या आपका PF, ESIC या NPS कटता है?", "type": "bool"},
    "has_ration_card": {"en": "Does your family have a ration card?", "hi": "क्या आपके परिवार का राशन कार्ड है?", "type": "bool"},
    "is_bpl": {"en": "Is your family on the BPL (below poverty line) list?", "hi": "क्या आपका परिवार BPL सूची में है?", "type": "bool"},
    "has_lpg": {"en": "Do you have an LPG gas connection at home?", "hi": "क्या घर में एलपीजी गैस कनेक्शन है?", "type": "bool"},
    "has_bank_account": {"en": "Do you have a bank account?", "hi": "क्या आपका बैंक खाता है?", "type": "bool"},
    "has_daughter_under_10": {"en": "Do you have a daughter younger than 10?", "hi": "क्या आपकी 10 साल से छोटी बेटी है?", "type": "bool"},
    "is_pregnant": {"en": "Are you pregnant or did you give birth recently?", "hi": "क्या आप गर्भवती हैं या हाल ही में बच्चा हुआ है?", "type": "bool"},
    "is_widow": {"en": "Are you a widow?", "hi": "क्या आप विधवा हैं?", "type": "bool"},
    "has_disability": {"en": "Do you have a disability certificate?", "hi": "क्या आपके पास दिव्यांगता प्रमाणपत्र है?", "type": "bool"},
    "social_category": {"en": "Which category are you in?", "hi": "आपकी श्रेणी क्या है?", "type": "choice",
                        "options": [["SC", "SC", "अनुसूचित जाति"], ["ST", "ST", "अनुसूचित जनजाति"], ["OBC", "OBC", "ओबीसी"],
                                    ["GEN", "General", "सामान्य"]]},
    "study_level": {"en": "What are you studying right now?", "hi": "आप अभी क्या पढ़ रहे हैं?", "type": "choice",
                    "options": [["8", "Class 8 or below", "कक्षा 8 या नीचे"], ["9-10", "Class 9–10", "कक्षा 9–10"],
                                ["11-12", "Class 11–12", "कक्षा 11–12"], ["diploma", "Diploma / ITI", "डिप्लोमा / ITI"],
                                ["ug", "College (graduation)", "कॉलेज (स्नातक)"], ["pg", "Postgraduate", "स्नातकोत्तर"]]},
    "class12_top20": {"en": "Were you in the top 20% of your class 12 board (above the 80th percentile)?", "hi": "क्या 12वीं बोर्ड में आप टॉप 20% (80वें पर्सेंटाइल से ऊपर) में थे?", "type": "bool"},
    "technical_course": {"en": "Is it an engineering, pharmacy or other technical course?", "hi": "क्या यह इंजीनियरिंग, फार्मेसी या कोई तकनीकी कोर्स है?", "type": "bool"},
    "wants_business_loan": {"en": "Do you want a loan to start a new business?", "hi": "क्या आप नया व्यवसाय शुरू करने के लिए ऋण चाहते हैं?", "type": "bool"},
}

# Asking order when the information value ties: easy, non-sensitive questions first.
ASK_ORDER = ["occupation", "age", "gender", "area", "annual_income", "has_bank_account", "has_ration_card",
             "has_pucca_house", "owns_farmland", "study_level", "social_category", "has_lpg", "is_pregnant",
             "has_daughter_under_10", "land_hectares", "monthly_income", "income_tax_payer", "govt_employee",
             "has_epf_esic_nps", "is_bpl", "owns_house", "is_widow", "has_disability", "class12_top20",
             "technical_course", "wants_business_loan"]


def check(cond, profile):
    """True, False, or None when the profile does not say yet."""
    field, op = cond[0], cond[1]
    val = profile.get(field)
    if val is None:
        return None
    arg = cond[2] if len(cond) > 2 else None
    if op == "true":
        return bool(val) is True
    if op == "false":
        return bool(val) is False
    if op == "eq":
        return val == arg
    if op == "ne":
        return val != arg
    if op == "in":
        return val in arg
    if op == "nin":
        return val not in arg
    if op == "gte":
        return float(val) >= arg
    if op == "lte":
        return float(val) <= arg
    raise ValueError(f"unknown op {op}")


def _group(conds, profile):
    results = [check(c, profile) for c in conds]
    if any(r is False for r in results):
        return False, []
    missing = [c[0] for c, r in zip(conds, results) if r is None]
    return (True if not missing else None), missing


def evaluate(scheme, profile):
    """(status, missing_fields, reasons) for one scheme."""
    groups = scheme["any"] if "any" in scheme else [scheme["all"]]
    best_missing, any_unknown = None, False
    for g in groups:
        ok, missing = _group(g, profile)
        if ok is True:
            reasons = [c for c in g]
            likely = scheme.get("likely_if")
            status = "eligible"
            unless = scheme.get("likely_unless")
            exempt = unless and all(check(c, profile) is True for c in unless)
            if likely and not exempt and all(check(c, profile) is True for c in likely) and scheme["id"] in LIST_BASED:
                status = "likely"
            return status, [], reasons
        if ok is None:
            any_unknown = True
            if best_missing is None or len(missing) < len(best_missing):
                best_missing = missing
    if any_unknown:
        return "possible", best_missing, []
    return "no", [], []


# Final selection happens on a government list (SECC, BPL survey, state approval).
LIST_BASED = {"pmjay", "pmay-g", "pmuy", "ignoaps", "ignwps", "igndps", "nfsa", "jsy", "pmmvy", "vb-g-ram-g", "pm-vidyalaxmi",
              "pm-internship", "nmmss"}


def assess(profile):
    out = []
    for s in SCHEMES:
        status, missing, reasons = evaluate(s, profile)
        out.append({"scheme": s, "status": status, "missing": missing, "reasons": reasons})
    return out


# Some questions only make sense once another answer is known (never ask a man if he is pregnant).
PREREQ = {
    "is_pregnant": ("gender", "female"), "is_widow": ("gender", "female"),
    "class12_top20": ("occupation", "student"), "technical_course": ("occupation", "student"),
    "study_level": ("occupation", "student"), "land_hectares": ("occupation", "farmer"),
    "owns_farmland": ("occupation", "farmer"), "monthly_income": ("occupation", None),
}


def _askable(f, profile, asked):
    if f in asked or f not in QUESTIONS or f in profile:
        return False
    pre = PREREQ.get(f)
    if pre:
        field, want = pre
        if profile.get(field) is None:
            return False                      # ask the prerequisite first
        if want is not None and profile[field] != want:
            return False
    return True


def next_question(profile, asked=()):
    """The unknown field that appears in the most still-undecided schemes."""
    weight = {}
    for r in assess(profile):
        if r["status"] != "possible":
            continue
        for f in r["missing"]:
            if not _askable(f, profile, asked):
                pre = PREREQ.get(f)
                if pre and profile.get(pre[0]) is None and pre[0] not in asked:
                    weight[pre[0]] = weight.get(pre[0], 0) + 0.5 / len(r["missing"])
                continue
            weight[f] = weight.get(f, 0) + 1.0 / len(r["missing"])  # closer-to-decided counts more
    if not weight:
        return None
    return max(weight, key=lambda f: (weight[f], -ASK_ORDER.index(f) if f in ASK_ORDER else -99))


OP_TEXT = {"gte": "at least", "lte": "at most", "eq": "is", "in": "is one of", "true": "yes", "false": "no"}


def explain(reasons, lang="en"):
    """Turn passing conditions into short human reasons."""
    labels = {
        "age": ("age", "उम्र"), "annual_income": ("family income", "परिवार की आय"),
        "monthly_income": ("monthly income", "मासिक आय"), "occupation": ("work", "काम"),
        "gender": ("gender", "लिंग"), "area": ("lives in", "निवास"),
    }
    parts = []
    for c in reasons:
        f, op = c[0], c[1]
        if f in labels:
            name = labels[f][0 if lang == "en" else 1]
            if op in ("gte", "lte"):
                arg = c[2]
                if "income" in f:
                    arg = f"₹{int(arg):,}"
                parts.append(f"{name} {'≥' if op == 'gte' else '≤'} {arg}")
            elif op == "eq":
                parts.append(f"{name}: {c[2]}")
    return ", ".join(parts)
