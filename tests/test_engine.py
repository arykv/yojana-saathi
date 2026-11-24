"""Run: python3 tests/test_engine.py  (no dependencies)"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from engine import assess, next_question, SCHEMES, QUESTIONS   # noqa: E402
from extract import rules                                      # noqa: E402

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

if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            try:
                fn(); print("ok  ", name)
            except AssertionError as e:
                fails += 1; print("FAIL", name, e)
    sys.exit(1 if fails else 0)
