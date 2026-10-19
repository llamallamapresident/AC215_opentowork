# Classifier evaluation

Generated 2026-10-18T16:20:17+00:00 by `backend/eval/run_eval.py`
against `http://localhost:8001` (chat model: `gemini-3.5-flash-lite`).



| Metric | Value |
|---|---|
| Events | 25 (25 labelled, 25 answered) |
| Primary category, strict (best label) | 25/25 = 100% |
| Primary category, lenient (any acceptable label) | 25/25 = 100% |
| At least one expected subcategory | 25/25 = 100% |
| Keywords per event (mean) | 3.7 |
| Answers the code refused (invalid slugs, blocked keywords) | 2 |
| Model calls / failed batches / gateway retries | 3 / 0 / 0 |
| Tokens in / out | 6988 / 3095 |
| Cost at list price | $0.0098 |
| Wall time | 8.5s |

| Event | Expected | Got | Subcategories | Primary ok |
|---|---|---|---|---|
| Fall Career Fair: Tech & Engineering | career | career | career-fair (hit) | yes |
| Resume Clinic: Drop-In Hours | career | career | career-skills (hit) | yes |
| Consulting Case Interview Workshop | career | career | interview-prep, career-skills (hit) | yes |
| Employer Info Session: Stripe | career | career | info-session (hit) | yes |
| Networking Night with Alumni in Finance | career | career + social | networking, party-mixer (hit) | yes |
| Applying to Grad School: Student Panel | career | career | grad-school (hit) | yes |
| Mock Interview Day | career | career | interview-prep (hit) | yes |
| Startup Job Expo | career | career | career-fair, entrepreneurship (hit) | yes |
| Fall Fest on the Quad | social | social | festival-celebration, student-org (hit) | yes |
| Thursday Trivia Night | social | social | games-trivia (hit) | yes |
| International Food Festival | social | social + community | festival-celebration, cultural-affinity, diversity-inclusion (hit) | yes |
| Halloween Costume Ball | social | social | party-mixer (hit) | yes |
| Intramural Soccer Finals | wellness | wellness | sports-game (hit) | yes |
| Open Mic Night | arts | arts + social | comedy-open-mic, literary-reading, music-concert (hit) | yes |
| Volunteer Day: Community Garden Cleanup | community | community | volunteering-service (hit) | yes |
| Film Screening: Documentary Night | arts | arts + academic | film-screening (hit) | yes |
| Student Government Town Hall | community | community | governance-town-hall (hit) | yes |
| CS Colloquium: Scaling Laws for Retrieval-Augmented Models | academic | academic | seminar-colloquium (hit) | yes |
| Systems Seminar: Serverless Databases in Practice | academic | academic | seminar-colloquium (hit) | yes |
| Fall Hackathon | academic | academic + social | workshop-training (hit) | yes |
| Teaching Fellow Information Session | career | career + academic | info-session, career-skills (hit) | yes |
| Industry Talk: ML Infrastructure at Scale | career | career + academic | industry-talk, networking (hit) | yes |
| Senior Thesis Kickoff Meeting | academic | academic | academic-advising (hit) | yes |
| Grad Student Coffee Hour | social | social | food-drink, student-org (hit) | yes |
| Workshop: Intro to GPU Programming with CUDA | academic | academic | workshop-training (hit) | yes |
