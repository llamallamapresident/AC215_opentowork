# Extraction prompt evaluation

- Generated: 2026-11-11 01:54
- Gateway: `http://localhost:8001/v1` (mode: saved answers (--from-raw)); runs per prompt and page: 3 (model answers from the run of 2026-11-11, scored with --from-raw)
- Path: `parsers/llm.prepare` → `parsers/llm.extract` → `validate.Checker`, as in a run
- Failed calls: 0

Labels scored as must-not-extract, because the extractor rejects them on purpose:

- career_services: 'Fashion Scholarship Fund: 2027 Fashion Scholarship Fund (FSF) and Virgil Abloh™ “Post-Modern” Scholarship Fund Competition [Submission Deadline]'. A submission deadline: nothing to attend (validate.NOT_AN_EVENT).

## Totals, model (the model's answer)

| Prompt | Recall | Start right | End right | Extra (complete pages) | Duplicates | Must-not-extract that came back |
|---|---|---|---|---|---|---|
| v1 | 177/177 | 177/177 | 171/177 | 9 | 9 | 12 |
| v2 | 176/177 | 176/176 | 173/176 | 1 | 9 | 0 |

## Totals, posted (after validation: what reaches the database)

| Prompt | Recall | Start right | End right | Extra (complete pages) | Duplicates | Must-not-extract that came back |
|---|---|---|---|---|---|---|
| v1 | 177/177 | 174/177 | 171/177 | 0 | 9 | 0 |
| v2 | 176/177 | 173/176 | 170/176 | 1 | 9 | 0 |

## Per page (posted, summed over runs)

| Prompt | Page | Recall | Start | End | Extra | Must-not | Mean seconds |
|---|---|---|---|---|---|---|---|
| v1 | career_services | 27/27 | 27/27 | 27/27 | 0 | 0 | 0.0 |
| v1 | hks | 30/30 | 27/30 | 27/30 | 0 | 0 | 0.0 |
| v1 | hbs | 15/15 | 15/15 | 12/15 | 0 | 0 | 0.0 |
| v1 | seas | 75/75 | 75/75 | 75/75 | 0 | 0 | 0.0 |
| v1 | harvard_art_museums | 12/12 | 12/12 | 12/12 | 0 | 0 | 0.0 |
| v1 | tricky | 18/18 | 18/18 | 18/18 | 0 | 0 | 0.0 |
| v2 | career_services | 27/27 | 27/27 | 27/27 | 0 | 0 | 0.0 |
| v2 | hks | 29/30 | 26/29 | 26/29 | 1 | 0 | 0.0 |
| v2 | hbs | 15/15 | 15/15 | 12/15 | 0 | 0 | 0.0 |
| v2 | seas | 75/75 | 75/75 | 75/75 | 0 | 0 | 0.0 |
| v2 | harvard_art_museums | 12/12 | 12/12 | 12/12 | 0 | 0 | 0.0 |
| v2 | tricky | 18/18 | 18/18 | 18/18 | 0 | 0 | 0.0 |

## Item by item (posted)

Each line says in how many runs it happened.

**v1 · hks**
- start of 'AI and the Future of Entrepreneurial Opportunity': label 2026-10-07T16:30, got 2026-11-04T18:00 (3/3)
- end of 'AI and the Future of Entrepreneurial Opportunity': label 2026-11-04T18:00, got None (3/3)

**v1 · hbs**
- end of 'Worldwide Week at Harvard: October 11–17, 2026': label 2026-10-12, got None (3/3)

**v1 · seas**
- duplicate: Venturing@Harvard (3/3)
- duplicate: Fill Your Cup at Happy Harvest (3/3)
- duplicate: Lab-2-Market Office Hours (3/3)
- title: '\u200b\u200b\u200b\u200b\u200b\u200b\u200b From Coordination to Collaboration in Multi-Robot Systems: Lessons from Ecology' came back as 'Computer Science Lecture Series: From Coordination to Collaboration in Multi-Robot Systems: Lessons from Ecology' (1/3)
- title: '\u200b\u200b\u200b\u200b\u200b\u200b\u200b From Coordination to Collaboration in Multi-Robot Systems: Lessons from Ecology' came back as 'Computer Science Lecture Series - From Coordination to Collaboration in Multi-Robot Systems: Lessons from Ecology' (1/3)

**v2 · hks**
- missed: "The Quiet Diplomat" Screening and Conversation with Ban Ki-moon and filmmakers (1/3)
- start of 'AI and the Future of Entrepreneurial Opportunity': label 2026-10-07T16:30, got 2026-11-04T18:00 (3/3)
- end of 'AI and the Future of Entrepreneurial Opportunity': label 2026-11-04T18:00, got None (3/3)
- extra: "The Quiet Diplomat (1/3)

**v2 · hbs**
- end of 'Worldwide Week at Harvard: October 11–17, 2026': label 2026-10-12, got None (3/3)

**v2 · seas**
- duplicate: Venturing@Harvard (3/3)
- duplicate: Fill Your Cup at Happy Harvest (3/3)
- duplicate: Lab-2-Market Office Hours (3/3)

Raw answers: `eval/raw/<prompt>/<page>.<run>.json`.
