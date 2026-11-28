"""Yojana Saathi API: one AWS Lambda behind an API Gateway HTTP API.

POST /chat    {"session": id?, "text": "...", "lang": "hi"|"en", "answer": {"field": .., "value": ..}?}
POST /voice   {"session": id?, "audio": base64 WAV (16 kHz mono, up to 21 s), "lang": ..} -> {"job": id}
POST /voice   {"session": id?, "job": id, "lang": ..}    -> {"pending": true}, or the /chat reply plus "heard"
POST /speak   {"text": "...", "lang": ..}                                -> Polly MP3 (base64)
GET  /schemes                                                          -> the rule book, for transparency

The API is public, so every paid call has a size limit and a daily ceiling.
Sessions live in DynamoDB (TTL 1 day). No name, phone or Aadhaar is ever asked for or stored.
"""
import base64
import json
import os
import re
import struct
import time
import uuid

from engine import QUESTIONS, SCHEMES, assess, next_question
from extract import _money, extract

TABLE = os.environ.get("SESSIONS_TABLE")
AUDIO_BUCKET = os.environ.get("AUDIO_BUCKET")
_mem = {}   # local development store

DAILY_LIMITS = {"voice": 300, "speak": 600, "chat": 2000}   # paid calls per UTC day, all users together
MAX_TEXT = 600              # characters read from one message
MAX_SPEAK = 600             # characters Polly reads in one call
SAMPLE_RATE = 16_000        # the page sends 16 kHz mono 16-bit WAV, so bytes are a fixed measure of time
MAX_SECONDS = 21            # Transcribe bills by the second
MAX_AUDIO_BYTES = 44 + SAMPLE_RATE * 2 * MAX_SECONDS
MAX_AUDIO_B64 = (MAX_AUDIO_BYTES + 2) // 3 * 4
MAX_BODY = MAX_AUDIO_B64 + 2_000
SESSION_ID = re.compile(r"[0-9a-f]{32}")
JOB_ID = re.compile(r"ys-[0-9a-f]{32}")
YES_WORDS = {"haan", "ha", "han", "yes", "ji", "ji haan", "हाँ", "हां", "हाँ जी", "जी हाँ", "जी हां", "जी"}
NO_WORDS = {"nahi", "nahin", "no", "na", "ji nahi", "नहीं", "ना", "जी नहीं", "नहीं जी"}


class Refused(Exception):
    """A request we turn away, with the HTTP status to send back."""

    def __init__(self, code, error, **extra):
        super().__init__(error)
        self.code, self.body = code, {"error": error, **extra}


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


def spend(kind):
    """Count one paid call against today's ceiling (atomic in DynamoDB)."""
    if not TABLE:
        return
    table = _ddb()
    now = int(time.time())
    try:
        table.update_item(
            Key={"id": f"quota#{kind}#{time.strftime('%Y-%m-%d', time.gmtime(now))}"},
            UpdateExpression="ADD #n :one SET #t = :ttl",
            ConditionExpression="attribute_not_exists(#n) OR #n < :max",
            ExpressionAttributeNames={"#n": "n", "#t": "ttl"},
            ExpressionAttributeValues={":one": 1, ":max": DAILY_LIMITS[kind], ":ttl": now + 172800})
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        raise Refused(429, "Today's limit for this demo has been reached. Please try again tomorrow.", daily=True)


def _cast(field, value):
    q = QUESTIONS.get(field, {})
    t = q.get("type")
    if t == "bool":
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"yes", "y", "true", "haan", "ha", "han", "हाँ", "हां", "1"}
    if t in ("number", "acres"):
        v = _money(str(value).replace("₹", ""))    # "35", "20,000", "2 lakh", "डेढ़ लाख"
        if v is None:
            return None                            # unreadable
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
    n = len(yes) + len(likely)
    if lang == "hi":
        if not n:
            return "अभी तक कोई योजना पक्की नहीं हुई। कुछ और सवाल पूछती हूँ।"
        names = ", ".join(r["scheme"]["name_hi"] for r in (yes + likely)[:3])
        return f"आप {n} {'योजना' if n == 1 else 'योजनाओं'} के लिए पात्र लगते हैं, जैसे {names}।"
    if not n:
        return "No scheme is confirmed yet. Let me ask a few more questions."
    names = ", ".join(r["scheme"]["name"] for r in (yes + likely)[:3])
    return f"You look eligible for {n} {'scheme' if n == 1 else 'schemes'}, including {names}."


def chat(body):
    lang = body.get("lang") or "hi"
    sid = body.get("session") or uuid.uuid4().hex
    state = load(sid) or {"profile": {}, "asked": [], "turns": 0}
    prof = state["profile"]
    pending = state.get("pending")

    ans = body.get("answer")
    if isinstance(ans, dict) and ans.get("field") in QUESTIONS and len(str(ans.get("value"))) <= 100:
        if ans.get("value") is None:            # "skip" / "don't know"
            state["asked"].append(ans["field"])
        else:
            value = _cast(ans["field"], ans["value"])
            if value is not None:               # unreadable number: ask again
                prof[ans["field"]] = value
    text = (body.get("text") or "").strip()
    if text:
        qtext = QUESTIONS[pending]["en"] if pending in QUESTIONS else ""
        found = extract(text, qtext)
        # a bare reply to a yes/no or number question
        if pending and pending not in found and pending in QUESTIONS:
            low = text.lower().strip(" .!?,।")
            qt = QUESTIONS[pending]["type"]
            if qt == "bool" and low in YES_WORDS:
                found[pending] = True
            elif qt == "bool" and low in NO_WORDS:
                found[pending] = False
            elif qt in ("number", "acres") and not found:
                value = _cast(pending, low)
                if value is not None:
                    found[pending] = value
        prof.update({k: v for k, v in found.items() if k in QUESTIONS or k == "state"})
    # Only something the person actually said can pass over a question; silence or a failed recording cannot.
    if text and pending and pending not in prof and pending not in state["asked"]:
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


def read_wav(audio_b64):
    """The clip's bytes if it is a short 16 kHz mono 16-bit PCM WAV, else None."""
    try:
        data = base64.b64decode(audio_b64, validate=True)
        if not 44 < len(data) <= MAX_AUDIO_BYTES:
            return None
        riff, _, wave, fmt, size, code, channels, rate, _, _, bits, tag = struct.unpack("<4sI4s4sIHHIIHH4s", data[:40])
    except (ValueError, struct.error):
        return None
    expected = (b"RIFF", b"WAVE", b"fmt ", 16, 1, 1, SAMPLE_RATE, 16, b"data")
    return data if (riff, wave, fmt, size, code, channels, rate, bits, tag) == expected else None


def start_transcription(clip):
    """Start an Amazon Transcribe batch job on a short clip, with Hindi/English language identification."""
    import boto3
    s3, tr = boto3.client("s3"), boto3.client("transcribe")
    key = f"clips/{uuid.uuid4().hex}.wav"
    s3.put_object(Bucket=AUDIO_BUCKET, Key=key, Body=clip)
    job = "ys-" + uuid.uuid4().hex
    tr.start_transcription_job(
        TranscriptionJobName=job, Media={"MediaFileUri": f"s3://{AUDIO_BUCKET}/{key}"}, MediaFormat="wav",
        IdentifyLanguage=True, LanguageOptions=["hi-IN", "en-IN"],
        OutputBucketName=AUDIO_BUCKET, OutputKey=f"out/{job}.json")
    return job


def transcription_result(job):
    """None while the job is running, otherwise the transcript ("" if it failed).

    The browser polls for this, so a slow job cannot run into the 30 second API limit."""
    import boto3
    tr = boto3.client("transcribe")
    status = tr.get_transcription_job(TranscriptionJobName=job)["TranscriptionJob"]["TranscriptionJobStatus"]
    if status in ("QUEUED", "IN_PROGRESS"):
        return None
    if status != "COMPLETED":
        return ""
    s3 = boto3.client("s3")
    out = json.loads(s3.get_object(Bucket=AUDIO_BUCKET, Key=f"out/{job}.json")["Body"].read())
    return out["results"]["transcripts"][0]["transcript"]


def voice(body):
    """Step 1 takes the recording and returns a job id. Step 2 is polled until the words are ready."""
    job = body.get("job")
    if job:
        if not (isinstance(job, str) and JOB_ID.fullmatch(job)):
            raise Refused(400, "Bad job.")
        heard = transcription_result(job)
        if heard is None:
            return {"pending": True}
        heard = heard[:MAX_TEXT]
        if heard:
            spend("chat")
        out = chat({**body, "text": heard, "answer": None})
        out["heard"] = heard
        return out
    audio = body.get("audio")
    if not isinstance(audio, str) or not audio:
        raise Refused(400, "No recording received.")
    if len(audio) > MAX_AUDIO_B64:
        raise Refused(413, "That recording is too long.")
    clip = read_wav(audio)
    if clip is None:
        raise Refused(400, "That recording could not be read.")
    spend("voice")
    return {"job": start_transcription(clip)}


def speak(text, lang):
    """Amazon Polly neural voice Kajal, which speaks both Hindi and Indian English."""
    import boto3
    polly = boto3.client("polly")
    resp = polly.synthesize_speech(Text=text, OutputFormat="mp3", VoiceId="Kajal", Engine="neural",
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
        if path.endswith("/schemes"):
            return _resp(200, {"schemes": SCHEMES})
        raw = event.get("body") or "{}"
        if len(raw) > MAX_BODY:
            raise Refused(413, "That request is too large.")
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise Refused(400, "Bad request.")
        sid = body.get("session")
        if sid and not (isinstance(sid, str) and SESSION_ID.fullmatch(sid)):
            raise Refused(400, "Bad session.")
        if path.endswith("/voice"):
            return _resp(200, voice(body))
        if path.endswith("/speak"):
            text = str(body.get("text") or "").strip()[:MAX_SPEAK]
            if not text:
                raise Refused(400, "Nothing to read.")
            spend("speak")
            return _resp(200, {"audio": speak(text, body.get("lang", "hi"))})
        text = str(body.get("text") or "").strip()[:MAX_TEXT]
        if text:
            spend("chat")                       # typed text goes to Bedrock; button taps do not
        return _resp(200, chat({**body, "text": text}))
    except Refused as r:
        return _resp(r.code, r.body)
    except Exception as e:
        print("error", repr(e))
        return _resp(500, {"error": "Something went wrong. Please try again."})
