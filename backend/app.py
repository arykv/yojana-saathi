"""Yojana Saathi API: one AWS Lambda behind an API Gateway HTTP API.

POST /chat    {"session": id?, "text": "...", "lang": "hi"|"en", "answer": {"field": .., "value": ..}?}
POST /voice   {"session": id?, "audio": base64 webm/ogg/mp4, "lang": ..}  -> Transcribe, then /chat
POST /speak   {"text": "...", "lang": ..}                                -> Polly MP3 (base64)
GET  /schemes                                                          -> the rule book, for transparency

Sessions live in DynamoDB (TTL 1 day). No name, phone or Aadhaar is ever asked for or stored.
"""
import base64
import json
import os
import time
import uuid

from engine import QUESTIONS, SCHEMES, assess, next_question
from extract import extract

TABLE = os.environ.get("SESSIONS_TABLE")
AUDIO_BUCKET = os.environ.get("AUDIO_BUCKET")
_mem = {}   # local development store


def _ddb():
    import boto3
    return boto3.resource("dynamodb").Table(TABLE)


def load(sid):
    if TABLE:
        item = _ddb().get_item(Key={"id": sid}).get("Item")
        return json.loads(item["data"]) if item else None
    return _mem.get(sid)


def save(sid, state):
    if TABLE:
        _ddb().put_item(Item={"id": sid, "data": json.dumps(state), "ttl": int(time.time()) + 86400})
    else:
        _mem[sid] = state


def _cast(field, value):
    q = QUESTIONS.get(field, {})
    t = q.get("type")
    if t == "bool":
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"yes", "y", "true", "haan", "ha", "han", "हाँ", "हां", "1"}
    if t in ("number", "acres"):
        v = float(str(value).replace(",", "").replace("₹", ""))
        return round(v * 0.4047, 2) if t == "acres" else v
    return value


def result_card(r, lang):
    s = r["scheme"]
    hi = lang == "hi"
    return {
        "id": s["id"], "status": r["status"],
        "name": s["name_hi"] if hi else s["name"],
        "benefit": s["benefit_hi"] if hi else s["benefit"],
        "docs": s["docs"], "apply": s["apply"], "tags": s["tags"],
        "verified": s.get("verified"),
    }


def summarise(results, lang):
    yes = [r for r in results if r["status"] == "eligible"]
    likely = [r for r in results if r["status"] == "likely"]
    if lang == "hi":
        if not yes and not likely:
            return "अभी तक कोई योजना पक्की नहीं हुई। कुछ और सवाल पूछती हूँ।"
        names = ", ".join(r["scheme"]["name_hi"] for r in (yes + likely)[:3])
        return f"आप {len(yes) + len(likely)} योजनाओं के लिए पात्र लगते हैं, जैसे {names}।"
    if not yes and not likely:
        return "No scheme is confirmed yet. Let me ask a few more questions."
    names = ", ".join(r["scheme"]["name"] for r in (yes + likely)[:3])
    return f"You look eligible for {len(yes) + len(likely)} schemes, including {names}."


def chat(body):
    lang = body.get("lang") or "hi"
    sid = body.get("session") or uuid.uuid4().hex
    state = load(sid) or {"profile": {}, "asked": [], "turns": 0}
    prof = state["profile"]
    pending = state.get("pending")

    ans = body.get("answer")
    if ans and ans.get("field") in QUESTIONS:
        if ans.get("value") is None:            # "skip" / "don't know"
            state["asked"].append(ans["field"])
        else:
            prof[ans["field"]] = _cast(ans["field"], ans["value"])
    text = (body.get("text") or "").strip()
    if text:
        qtext = QUESTIONS[pending]["en"] if pending in QUESTIONS else ""
        found = extract(text, qtext)
        # a bare reply to a yes/no or number question
        if pending and pending not in found and pending in QUESTIONS:
            low = text.lower().strip(" .!?")
            qt = QUESTIONS[pending]["type"]
            if qt == "bool" and low in {"haan", "ha", "han", "yes", "ji", "ji haan", "हाँ", "हां", "हाँ जी"}:
                found[pending] = True
            elif qt == "bool" and low in {"nahi", "nahin", "no", "na", "नहीं", "ना"}:
                found[pending] = False
            elif qt in ("number", "acres"):
                from extract import _money
                amt = _money(low)
                if amt is not None:
                    found[pending] = _cast(pending, amt)
        prof.update({k: v for k, v in found.items() if k in QUESTIONS or k == "state"})
    if pending and pending not in prof and pending not in state["asked"]:
        state["asked"].append(pending)
    state["turns"] += 1

    results = assess(prof)
    nq = next_question(prof, state["asked"]) if state["turns"] < 12 else None
    state["pending"] = nq
    save(sid, state)

    order = {"eligible": 0, "likely": 1, "possible": 2}
    shown = sorted([r for r in results if r["status"] in order], key=lambda r: order[r["status"]])
    q = None
    if nq:
        qd = QUESTIONS[nq]
        q = {"field": nq, "text": qd["hi" if lang == "hi" else "en"], "type": qd["type"],
             "options": [{"value": o[0], "label": o[2] if lang == "hi" else o[1]} for o in qd.get("options", [])]}
    return {
        "session": sid, "profile": prof,
        "summary": summarise(results, lang),
        "results": [result_card(r, lang) for r in shown if r["status"] != "possible"],
        "possible": len([r for r in shown if r["status"] == "possible"]),
        "question": q,
    }


def transcribe(audio_b64, lang, fmt="webm"):
    """Amazon Transcribe batch job on a short clip, with Hindi/English language identification."""
    import boto3
    s3, tr = boto3.client("s3"), boto3.client("transcribe")
    key = f"clips/{uuid.uuid4().hex}.{fmt}"
    s3.put_object(Bucket=AUDIO_BUCKET, Key=key, Body=base64.b64decode(audio_b64))
    job = "ys-" + uuid.uuid4().hex
    tr.start_transcription_job(
        TranscriptionJobName=job, Media={"MediaFileUri": f"s3://{AUDIO_BUCKET}/{key}"}, MediaFormat=fmt,
        IdentifyLanguage=True, LanguageOptions=["hi-IN", "en-IN"],
        OutputBucketName=AUDIO_BUCKET, OutputKey=f"out/{job}.json")
    for _ in range(50):
        st = tr.get_transcription_job(TranscriptionJobName=job)["TranscriptionJob"]
        if st["TranscriptionJobStatus"] in ("COMPLETED", "FAILED"):
            break
        time.sleep(0.5)
    if st["TranscriptionJobStatus"] != "COMPLETED":
        return ""
    out = json.loads(s3.get_object(Bucket=AUDIO_BUCKET, Key=f"out/{job}.json")["Body"].read())
    return out["results"]["transcripts"][0]["transcript"]


def speak(text, lang):
    """Amazon Polly neural voice Kajal, which speaks both Hindi and Indian English."""
    import boto3
    polly = boto3.client("polly")
    resp = polly.synthesize_speech(Text=text[:2900], OutputFormat="mp3", VoiceId="Kajal", Engine="neural",
                                   LanguageCode="hi-IN" if lang == "hi" else "en-IN")
    return base64.b64encode(resp["AudioStream"].read()).decode()


def _resp(code, body):
    return {"statusCode": code, "headers": {"content-type": "application/json",
                                            "access-control-allow-origin": "*"},
            "body": json.dumps(body, ensure_ascii=False)}


def handler(event, context=None):
    method = event.get("requestContext", {}).get("http", {}).get("method", "POST")
    path = event.get("rawPath") or event.get("path") or "/chat"
    if method == "OPTIONS":
        return _resp(204, {})
    try:
        body = json.loads(event.get("body") or "{}")
        if path.endswith("/schemes"):
            return _resp(200, {"schemes": SCHEMES})
        if path.endswith("/voice"):
            heard = transcribe(body["audio"], body.get("lang", "hi"), body.get("format", "webm"))
            out = chat({**body, "text": heard})
            out["heard"] = heard
            return _resp(200, out)
        if path.endswith("/speak"):
            return _resp(200, {"audio": speak(body["text"], body.get("lang", "hi"))})
        return _resp(200, chat(body))
    except Exception as e:
        print("error", repr(e))
        return _resp(500, {"error": "Something went wrong. Please try again."})
