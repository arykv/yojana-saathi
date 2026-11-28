# योजना साथी · Yojana Saathi

**Speak in Hindi or English, and find the government schemes and scholarships you qualify for.**
Team Claudus, Masters' Union · Techfest IIT Bombay, Campus to Cloud Hackathon (AWS).

- **Live:** `<CloudFront URL after deploy>`
- [Idea brief](IDEA_BRIEF.md) · [Build summary](BUILD_SUMMARY.md) · [Rule sources](SOURCES.md)

## What it does
1. You speak or type about yourself: *"Main UP ke gaon se hoon, kheti karta hoon, 35 saal, do acre zameen…"*
2. Amazon Transcribe hears Hindi or English. A rule-based reader backed by Amazon Bedrock pulls out your profile.
3. It asks only the questions that settle the most schemes, with one tap per answer.
4. You get your schemes, each with the benefit in rupees, a document checklist and the official link to apply. Amazon Polly reads it aloud.

38 central schemes, with rules compared with official sources on 28 November 2026 (one age band, PMKVY, could not be confirmed; see [limits](SOURCES.md)). **The AI never decides eligibility.**
No name, phone number or Aadhaar is collected. Sessions expire in 24 hours and voice clips in 1 day.

## Run locally (no AWS needed)
```bash
python3 dev_server.py          # http://localhost:8787  (typing works; voice needs AWS)
python3 tests/test_engine.py   # engine and Hindi/English reader tests
python3 tests/test_app.py      # API limits and the two-step voice flow (no AWS needed)
```

## Deploy to AWS (ap-south-1, Mumbai)
```bash
brew install awscli aws-sam-cli   # Windows: winget install Amazon.AWSCLI Amazon.SAM-CLI (one per command)
aws login                         # or: aws configure; region ap-south-1
./deploy.sh                       # builds, deploys, uploads the site, prints the live URL (Windows: Git Bash)
```
The app calls Amazon Nova Lite through the `apac.amazon.nova-lite-v1:0` inference profile.

Daily ceilings for paid calls are in `backend/app.py` (`DAILY_LIMITS`). Set an AWS Budgets alert as well.

## Layout
| Path | What |
|---|---|
| `backend/schemes.json` | The rule book: 38 schemes as explicit conditions, with benefits in English and Hindi, documents and official links |
| `backend/engine.py` | Pass/fail/unknown evaluation, the eligible/likely/possible statuses, and next-question selection |
| `backend/extract.py` | Hindi, Hinglish and English profile reader (Bedrock plus rules; explicit statements win) |
| `backend/app.py` | Lambda handler: `/chat`, `/voice` (Transcribe), `/speak` (Polly), `/schemes` |
| `frontend/index.html` | Phone-first, Hindi-first UI (no framework, about 20 KB) |
| `template.yaml` | AWS SAM: Lambda, HTTP API, DynamoDB, S3, CloudFront |
