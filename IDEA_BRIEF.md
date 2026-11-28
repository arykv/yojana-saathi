# Yojana Saathi: idea brief

**Team Claudus, Masters' Union · Techfest Campus to Cloud Hackathon (AWS)**

## The problem
India runs hundreds of central welfare schemes and scholarships, and the government's own myScheme portal lists thousands once state schemes are counted.
The money exists, but much of it is never claimed. People who need it most are least able to find it:
- **They don't know the scheme's name.** Portals assume you already know what to search for.
- **Forms are long and mostly in English.** Eligibility rules are buried in PDFs: age bands, income ceilings, land limits, category, exclusions.
- **A middleman fills the gap,** often for a fee, and sometimes the citizen applies for the wrong scheme or with the wrong documents and gets rejected.

A farmer in a UP village, a street vendor in Delhi, a widow on a BPL card or a first-generation engineering student in Bihar may each qualify for several schemes they have never heard of.

## Who it's for
Anyone with a basic smartphone and a voice: farmers, daily-wage and unorganised workers, street vendors, artisans, women heads of household, the elderly, and students from low-income families.
It's built for **Hindi first** (English and Hinglish work too), for **weak connections**, and for people who would rather speak than type.

## How it works
1. **Open a link.** There's no app to install and no login, and we never ask for a name, phone number or Aadhaar.
2. **Speak naturally:** *"Main UP ke gaon se hoon, kheti karta hoon, 35 saal, do acre zameen, saalana aamdani dedh lakh."*
   Amazon Transcribe turns speech into text (Hindi or English is detected automatically). The profile reader, deterministic rules backed by Amazon Bedrock, pulls out age, work, land, income, village or city, and more.
3. **Answer only what matters.** The engine finds the one unknown fact that settles the most schemes, and asks that next ("Do you have a bank account?", "Is there a girl in your family under 10?").
   It never asks something irrelevant: a man is never asked if he is pregnant, and a farmer is never asked about class 12 marks. Every question has big tap-to-answer buttons.
4. **Get a personal list.** Each scheme shows **eligible** or **likely** (where the final choice rests on a government list or a selection the app cannot see), the **benefit in rupees**, a **document checklist** and the **official link to apply**.
   Amazon Polly reads everything aloud in a natural Hindi voice.

## Why it's trustworthy
- **The AI never decides eligibility.** Every scheme is a set of explicit rules (age ≥ 18, family income ≤ ₹2.5 lakh, category = SC…) checked against what the citizen said.
  Bedrock is used only to understand free-form speech, and a clear statement always overrides the model. The model cannot invent a scheme or change a rule.
- **Nothing is hidden:** every scheme links to the official portal to apply, and the whole rule book is public in the code and through the API.
- **Privacy by design:** no personal identifiers, sessions expire after 24 hours (DynamoDB TTL), and voice clips are deleted after a day (S3 lifecycle).

## Impact
- **Time:** instead of asking around office by office, a citizen gets a starting list in one short conversation.
- **Money:** depending on its answers, a farmer family can surface PM-KISAN (₹6,000 a year), crop insurance, a Kisan Credit Card, a farmer pension, life and accident insurance for ₹456 a year, and, if it is on the government list or has a member aged 70+, Ayushman Bharat health cover of up to ₹5 lakh.
- **Reach:** voice-first, Hindi-first and low-bandwidth means it works for people that text-heavy portals leave out.
- **Scale:** serverless on AWS, so it costs almost nothing when idle and scales automatically on a busy day, such as a scheme deadline.

## What's next
State-level schemes (a rules file per state), more Indian languages (Polly and Transcribe already cover several), a WhatsApp front end, and a "help me apply" mode that pre-fills portal forms.
