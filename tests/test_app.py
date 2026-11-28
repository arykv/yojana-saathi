"""Run: python3 tests/test_app.py  (no dependencies, no AWS: the cloud calls are replaced)"""
import base64
import json
import struct
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
import app   # noqa: E402


class Full(Exception):
    pass


class FakeTable:
    """Just enough of a DynamoDB table: sessions, plus the conditional counter used for daily ceilings."""
    meta = SimpleNamespace(client=SimpleNamespace(exceptions=SimpleNamespace(ConditionalCheckFailedException=Full)))

    def __init__(self):
        self.items = {}

    def get_item(self, Key):
        return {"Item": self.items[Key["id"]]} if Key["id"] in self.items else {}

    def put_item(self, Item):
        self.items[Item["id"]] = Item

    def update_item(self, Key, ExpressionAttributeValues, **_):
        item = self.items.setdefault(Key["id"], {"n": 0})
        if item["n"] >= ExpressionAttributeValues[":max"]:
            raise Full()
        item["n"] += 1


def cloud(heard="main kisan hoon, 35 saal"):
    """Point the app at fake AWS services and return the fake table and a call log."""
    table, calls = FakeTable(), []
    app.TABLE = "fake"
    app._ddb = lambda: table
    app.speak = lambda text, lang: calls.append(("speak", text)) or "mp3"
    app.start_transcription = lambda clip: calls.append(("start", len(clip))) or "ys-" + "a" * 32
    app.transcription_result = lambda job: heard
    return table, calls


def wav(seconds=1, rate=16000):
    """A silent mono 16-bit WAV, base64 as the page sends it."""
    data = b"\x00\x00" * int(rate * seconds)
    head = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(data), b"WAVE", b"fmt ", 16, 1, 1, rate, rate * 2, 2, 16,
                       b"data", len(data))
    return base64.b64encode(head + data).decode()


def post(path, body):
    res = app.handler({"rawPath": path, "body": body if isinstance(body, str) else json.dumps(body)})
    return res["statusCode"], json.loads(res["body"])


def test_daily_limit_stops_paid_calls():
    _, calls = cloud()
    app.DAILY_LIMITS["speak"] = 2
    codes = [post("/speak", {"text": "hello"})[0] for _ in range(4)]
    assert codes == [200, 200, 429, 429], codes
    assert len(calls) == 2
    assert post("/speak", {"text": "hello"})[1]["daily"] is True      # the page stops retrying on this


def test_long_speech_is_cut():
    _, calls = cloud()
    app.DAILY_LIMITS["speak"] = 100
    assert post("/speak", {"text": "x" * 5000})[0] == 200
    assert len(calls[0][1]) == app.MAX_SPEAK


def test_oversized_and_bad_requests_are_refused():
    _, calls = cloud()
    assert post("/voice", {"audio": "A" * (app.MAX_AUDIO_B64 + 1)})[0] == 413
    assert post("/voice", {"audio": "AAAA"})[0] == 400                    # not a WAV (e.g. a long compressed clip)
    assert post("/voice", {"audio": wav(rate=8000)})[0] == 400            # a slower rate would hide extra seconds
    assert post("/voice", {"audio": "not base64!"})[0] == 400
    assert post("/voice", {"job": "../../secret"})[0] == 400
    assert post("/chat", {"session": "quota#speak#2026-11-28", "text": "hi"})[0] == 400
    assert post("/chat", "x" * (app.MAX_BODY + 1))[0] == 413
    assert not calls


def test_voice_is_two_steps():
    _, calls = cloud()
    code, first = post("/voice", {"audio": wav(20)})
    assert code == 200 and first["job"].startswith("ys-") and calls == [("start", 44 + 20 * 32000)], (code, first, calls)
    app.transcription_result = lambda job: None
    assert post("/voice", {"job": first["job"]}) == (200, {"pending": True})
    app.transcription_result = lambda job: "main kisan hoon, 35 saal"
    code, done = post("/voice", {"job": first["job"]})
    assert code == 200 and done["heard"] and done["profile"]["age"] == 35


def test_failed_recording_keeps_the_question():
    cloud(heard="")
    _, first = post("/chat", {})
    _, after = post("/voice", {"session": first["session"], "job": "ys-" + "b" * 32})
    assert after["question"]["field"] == first["question"]["field"]


def test_typed_amounts_are_understood():
    cloud()
    assert app._cast("annual_income", "2 lakh") == 200000
    assert app._cast("annual_income", "₹1,50,000") == 150000
    assert app._cast("age", "35 साल") == 35
    assert app._cast("land_hectares", "2") == 0.81
    assert app._cast("age", "pata nahi") is None


def test_unreadable_answer_asks_again():
    cloud()
    _, first = post("/chat", {})
    _, again = post("/chat", {"session": first["session"], "answer": {"field": "annual_income", "value": "bahut kam"}})
    assert "annual_income" not in again["profile"]
    assert again["question"]["field"] == first["question"]["field"]


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            try:
                fn(); print("ok  ", name)
            except AssertionError as e:
                fails += 1; print("FAIL", name, e)
    sys.exit(1 if fails else 0)
