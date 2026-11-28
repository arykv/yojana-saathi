# Yojana Saathi: build summary

## Architecture

```
Phone browser (HTML/JS, Hindi-first, about 20 KB)
   │  HTTPS
   ▼
Amazon CloudFront ──► S3 (static site, private bucket, origin access control)
   │  /api/*  (CloudFront Function strips /api)
   ▼
Amazon API Gateway (HTTP API)
   ▼
AWS Lambda (Python 3.12, arm64) ── one function, four routes: /chat /voice /speak /schemes
   ├─► Amazon Transcribe  : voice clip → text, automatic hi-IN / en-IN language identification
   ├─► Amazon Bedrock     : Nova Lite reads free-form Hindi/English into a structured profile (strict JSON)
   ├─► Rules engine       : 38 central schemes as explicit conditions, evaluated in pass / fail / unknown
   ├─► Amazon Polly       : neural voice "Kajal" reads results aloud in Hindi or Indian English
   ├─► Amazon DynamoDB    : anonymous sessions, 24-hour TTL
   └─► Amazon S3          : voice clips and transcripts, deleted after 1 day by a lifecycle rule
```

All of it is defined in one AWS SAM template (`template.yaml`) and deployed with `./deploy.sh`.

## AWS services used, and why

| Service | Why we chose it |
|---|---|
| **AWS Lambda** | No servers to run. Pay per request, scales from zero to thousands, and arm64 is cheaper and faster for Python. |
| **Amazon API Gateway (HTTP API)** | The cheapest, lowest-latency API front door, with CORS built in. |
| **Amazon Transcribe** | Speech-to-text for **Hindi and Indian English**, with language identification, so users never pick a language before speaking. |
| **Amazon Bedrock (Nova Lite)** | Understands messy, code-mixed speech ("do acre zameen, dedh lakh aamdani") and returns strict JSON. A small, fast, cheap model is enough because the model only extracts facts and never decides eligibility. |
| **Amazon Polly (Kajal, neural)** | A natural voice that speaks both Hindi and Indian English. Reading aloud is essential for users with low literacy. |
| **Amazon DynamoDB** | On-demand, single-digit-millisecond sessions. TTL deletes every session after 24 hours. |
| **Amazon S3** | Hosts the static site (private, behind CloudFront) and holds voice clips briefly (lifecycle: 1 day). |
| **Amazon CloudFront** | HTTPS, compression and Indian edge locations for fast loads on weak 4G. One domain serves both the site and the API, so there are no CORS issues. |
| **AWS SAM / CloudFormation** | The whole stack is reproducible from one file, and redeploying takes one command. |

## Key engineering decisions
- **Deterministic eligibility.** The rules live in `backend/schemes.json`, readable by anyone. The engine evaluates each condition as pass, fail or unknown, so it can say *eligible*, *likely*, *possible* or *no*. Hallucinated eligibility is impossible by construction.
- **Smart questioning.** The next question is the unknown fact that appears in the most undecided schemes, weighted toward schemes that are close to a decision.
  Prerequisites stop irrelevant questions (pregnancy only for women; class 12 marks only for students).
- **Two-layer understanding.** A rule-based Hindi/Hinglish reader and Bedrock both read each typed or spoken message. Where the person said something explicitly, the rule-based reading overrides the model.
- **Graceful degradation.** If Bedrock is unavailable, the rule-based reader still works. If Polly fails, the browser's own voice reads aloud. If there's no microphone, users can type or tap.
- **Voice that cannot time out.** The page uploads the clip, gets a Transcribe job id and asks again until the words are ready, so a slow job never hits the 30-second API limit.
- **Spend guard.** The API is public, so API Gateway throttles requests, every paid call has a size limit, and Transcribe, Polly and Bedrock calls have daily ceilings counted in DynamoDB.
- **Free Tier friendly.** Lambda, API Gateway, DynamoDB, S3 and CloudFront sit within free-tier limits at demo scale. Transcribe and Polly are the main costs (see below).

## Development process
1. Collected central schemes and wrote each one as explicit rules with official links. On 28 November 2026 the rules were compared with official sources and corrected; sources and known limits are in `SOURCES.md`.
2. Built and unit-tested the engine and profile reader locally (`dev_server.py` runs the same Lambda handler without AWS).
3. Designed a phone-first UI for low-literacy users: big buttons, Hindi first, every result readable aloud.
4. Wrote the SAM template for `ap-south-1` (Mumbai).

## Cost per conversation (estimate)
Between 30 seconds and 2 minutes of Transcribe (about ₹1 to ₹4), a few short Nova Lite calls (a few paise) and about 1,500 characters of neural Polly (about ₹2) come to **roughly ₹3 to ₹8 per conversation** at list prices, depending mostly on how long the person talks. Lambda, API Gateway and DynamoDB are effectively free at this scale.
