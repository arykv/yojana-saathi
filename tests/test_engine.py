"""Run: python3 tests/test_engine.py  (no dependencies)"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from engine import assess, next_question, SCHEMES, QUESTIONS   # noqa: E402
from extract import _money, rules                              # noqa: E402

def status(p):
    return {r["scheme"]["id"]: r["status"] for r in assess(p)}

def test_schema():
    fields = set(QUESTIONS) | {"state"}
    for s in SCHEMES:
        groups = s["any"] if "any" in s else [s["all"]]
        for g in groups:
            for c in g:
                assert c[0] in fields, (s["id"], c)
        assert s["apply"].startswith("https://"), s["id"]

def test_farmer():
    p = {"occupation": "farmer", "owns_farmland": True, "income_tax_payer": False, "govt_employee": False, "age": 35}
    st = status(p)
    assert st["pm-kisan"] == "eligible" and st["pmfby"] == "eligible"
    assert st["nsp-postmatric-sc"] == "no"

def test_taxpayer_excluded():
    p = {"occupation": "farmer", "owns_farmland": True, "income_tax_payer": True, "govt_employee": False}
    assert status(p)["pm-kisan"] == "no"

def test_elderly_pmjay():
    assert status({"age": 72})["pmjay"] == "eligible"

def test_no_pregnancy_question_for_men():
    p = {"gender": "male", "age": 30, "occupation": "salaried"}
    asked = []
    for _ in range(25):
        q = next_question(p, asked)
        if not q:
            break
        assert q not in ("is_pregnant", "is_widow"), q
        asked.append(q)

def test_student_reader():
    p = rules("I am a 19 year old girl from Bihar, SC category, doing BTech, family income 2 lakh")
    assert p["occupation"] == "student" and p["gender"] == "female" and p["annual_income"] == 200000
    assert p["social_category"] == "SC" and p["study_level"] == "ug"
    st = status({**p, "technical_course": True})
    assert st["nsp-postmatric-sc"] == "eligible" and st["aicte-pragati"] == "eligible"

def test_hinglish_vendor():
    p = rules("main thela lagata hoon delhi mein, 28 saal, mahine ka 12000 kamata hoon")
    assert p["occupation"] == "street_vendor" and p["age"] == 28 and p["monthly_income"] == 12000
    assert status(p)["pm-svanidhi"] == "eligible"

def test_devanagari_farmer():
    p = rules("मैं यूपी के गाँव से किसान हूँ, 35 साल, दो एकड़ ज़मीन, सालाना आमदनी डेढ़ लाख")
    assert p["occupation"] == "farmer" and p["age"] == 35 and p["area"] == "rural"
    assert p["annual_income"] == 150000 and p["owns_farmland"]

def test_childs_age_is_not_the_speakers():
    p = rules("मेरी बेटी 6 साल की है, मैं गृहिणी हूँ, गैस कनेक्शन नहीं है")
    assert "age" not in p, p
    assert p["has_daughter_under_10"] is True and p["occupation"] == "homemaker"
    assert p["gender"] == "female" and p["has_lpg"] is False
    for said, age, young in (("मेरी बेटी 6 साल की है और मैं 30 साल की हूँ", 30, True),
                             ("meri 6 saal ki beti hai, meri umar 32 hai", 32, True),
                             ("I have a daughter, I am 35 years old", 35, None),
                             ("I am 40 years old with a 12-year-old daughter", 40, False),
                             ("beti ki umar 12 saal hai", None, False)):
        p = rules(said)
        assert p.get("age") == age and p.get("has_daughter_under_10") is young, (said, p)

def test_hindi_words_ending_in_vowel_signs():
    assert rules("मैं खेती करती हूँ")["occupation"] == "farmer"
    assert rules("मैं विधवा हूँ")["is_widow"] is True
    assert rules("मैं महिला हूँ")["gender"] == "female"
    assert rules("हमारा पक्का मकान है।")["has_pucca_house"] is True
    p = rules("मेरी आयु 40 साल है")
    assert p["age"] == 40 and "annual_income" not in p, p

def test_denials():
    for said in ("I don't have a pucca house", "pakka ghar nahi hai", "मेरा पक्का मकान नहीं है", "kachcha ghar hai"):
        assert rules(said).get("has_pucca_house") is False, said
    assert "occupation" not in rules("I am not a farmer")
    assert rules("I am not a widow")["is_widow"] is False
    assert rules("ration card nahi hai")["has_ration_card"] is False
    p = rules("main kisan hoon, gas connection nahi hai")
    assert p["occupation"] == "farmer" and p["has_lpg"] is False, p
    assert rules("main berozgar hoon")["occupation"] == "unemployed"

def test_numbers_and_places():
    assert _money("35 ke") == 35 and _money("35k") == 35000 and _money("डेढ़ लाख") == 150000
    assert "state" not in rules("I keep goats")

def test_word_forms_denials_and_two_daughters():
    for said, job in (("मैं मज़दूरी करता हूँ", "construction_worker"), ("मैं मजदूरी करता हूँ", "construction_worker"),
                      ("हम किसानी करते हैं", "farmer"), ("मैं ड्राइवरी करता हूँ", "driver"),
                      ("मैं बुनकरी करता हूँ", "artisan"), ("मेरी दुकानें हैं", "self_employed")):
        assert rules(said).get("occupation") == job, (said, rules(said))
    assert rules("हम गाँवों में रहते हैं")["area"] == "rural" and rules("शहरी इलाके में घर है")["area"] == "urban"
    for said in ("बीपीएल कार्ड नहीं है", "मैं बीपीएल परिवार से नहीं हूँ", "मैं बीपीएल सूची में नहीं हूँ"):
        assert rules(said)["is_bpl"] is False, said
    assert rules("पक्का मकान तक नहीं है")["has_pucca_house"] is False
    assert rules("मैं अनुसूचित जाति से नहीं हूँ, ओबीसी हूँ")["social_category"] == "OBC"
    for said in ("my daughters are 6 and 12 years old", "meri betiyaan 5 saal ki hain"):
        p = rules(said)
        assert p.get("has_daughter_under_10") is True and "age" not in p, (said, p)

if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            try:
                fn(); print("ok  ", name)
            except AssertionError as e:
                fails += 1; print("FAIL", name, e)
    sys.exit(1 if fails else 0)
