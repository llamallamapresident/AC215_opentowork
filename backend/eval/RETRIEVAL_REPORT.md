# Retrieval eval: vector vs full-text vs hybrid

Run 2026-11-02 01:58 UTC at commit `5e91af5-dirty` against 622 upcoming events (905 chunks). Questions: `eval/retrieval_questions.json` (labelled 2026-11-01). k = 6. Answer prompt version 2. Embedding model: `gemini-embedding-2`. Chat model: `gemini-3.5-flash-lite`.

Produced by `backend/eval/run_retrieval_eval.py`. Every mode retrieves from the same chunks and hands the model the same prompt, so the differences below are retrieval's alone.

## Summary

| Mode | recall@6 | hit@6 | MRR | median retrieval ms | empty results | cited precision | cited recall | declined (none) |
|---|---|---|---|---|---|---|---|---|
| **vector** | 95% | 100% | 0.98 | 290 | 0 | 94% | 97% | 100% of 4 |
| **fts** | 68% | 79% | 0.70 | 26 | 1 | 97% | 98% | 100% of 4 |
| **hybrid** | 90% | 100% | 0.94 | 319 | 0 | 93% | 99% | 100% of 4 |

## recall@6 by kind of question

| Kind | questions | vector | fts | hybrid |
|---|---|---|---|---|
| name | 10 | 100% | 97% | 100% |
| paraphrase | 8 | 97% | 30% | 95% |
| topic | 8 | 87% | 70% | 76% |
| date | 3 | 100% | 67% | 83% |

## Per question

Targets found in the top 6, per mode. The full-text query is what Postgres searched for.

| Question | kind | targets | vector | fts | hybrid | full-text query |
|---|---|---|---|---|---|---|
| When are the Morris Loeb physics lectures? | name | 1 | 1/1, cited 1 | 1/1, cited 1 | 1/1, cited 1 | `'lectur' \| 'loeb' \| 'morri' \| 'physic'` |
| Is Yo-Yo Ma doing anything on campus? | name | 1 | 1/1, cited 1 | 1/1, cited 1 | 1/1, cited 1 | `'ma' \| 'yo' \| 'yo-yo'` |
| Will Sofia Coppola be at a screening? | name | 1 | 1/1, cited 1 | 1/1, cited 1 | 1/1, cited 1 | `'coppola' \| 'screen' \| 'sofia'` |
| N.T. Wright talks | name | 2 | 2/2, cited 2 | 2/2, cited 2 | 2/2, cited 2 | `'n.t' \| 'talk' \| 'wright'` |
| Is there a conversation with Bill Burns? | name | 1 | 1/1, cited 1 | 1/1, cited 1 | 1/1, cited 1 | `'bill' \| 'burn' \| 'convers'` |
| Lazard info session | name | 1 | 1/1, cited 1 | 1/1, cited 1 | 1/1, cited 1 | `'info' \| 'lazard' \| 'session'` |
| Jane Street program deadlines | name | 2 | 2/2, cited 2 | 2/2, cited 2 | 2/2, cited 2 | `'deadlin' \| 'jane' \| 'program' \| 'street'` |
| Python workshops | name | 3 | 3/3, cited 3 | 2/3, cited 2 | 3/3, cited 3 | `'python' \| 'workshop'` |
| Where can I take an Indonesian language class? | name | 1 | 1/1, cited 4 | 1/1, cited 4 | 1/1, cited 4 | `'class' \| 'indonesian' \| 'languag' \| 'take'` |
| Any Hitchcock films showing? | name | 1 | 1/1, cited 1 | 1/1, cited 1 | 1/1, cited 1 | `'film' \| 'hitchcock' \| 'show'` |
| Talks about the danger of atomic weapons | paraphrase | 4 | 4/4, cited 4 | 0/4, cited 0 | 4/4, cited 4 | `'atom' \| 'danger' \| 'talk' \| 'weapon'` |
| I want to see precious gemstones | paraphrase | 1 | 1/1, cited 1 | 1/1, cited 1 | 1/1, cited 1 | `'gemston' \| 'precious' \| 'see'` |
| Where can I go to worship? | paraphrase | 5 | 5/5, cited 5 | 0/5, cited 0 | 5/5, cited 5 | `'worship'` |
| I get nervous presenting in front of people, anything to help me practice? | paraphrase | 2 | 2/2, cited 2 | 0/2, cited 0 | 2/2, cited 2 | `'front' \| 'help' \| 'nervous' \| 'peopl' \| 'practic' \| 'present'` |
| I have a startup idea and need help getting my first customers | paraphrase | 5 | 5/5, cited 3 | 2/5, cited 2 | 3/5, cited 4 | `'custom' \| 'first' \| 'help' \| 'idea' \| 'need' \| 'startup'` |
| I'm hoping to become a doctor, what should I go to? | paraphrase | 2 | 2/2, cited 4 | 0/2, cited 0 | 2/2, cited 4 | `'becom' \| 'doctor' \| 'hope' \| 'm'` |
| Live classical music performances | paraphrase | 4 | 3/4, cited 3 | 4/4, cited 3 | 4/4, cited 3 | `'classic' \| 'live' \| 'music' \| 'perform'` |
| What's being said about the war in Eastern Europe? | paraphrase | 1 | 1/1, cited 2 | 0/1, cited 0 | 1/1, cited 2 | `'eastern' \| 'europ' \| 'said' \| 'war'` |
| Investment banking recruiting events | topic | 6 | 6/6, cited 6 | 4/6, cited 5 | 4/6, cited 4 | `'bank' \| 'invest' \| 'recruit'` |
| Consulting career events | topic | 4 | 3/4, cited 3 | 1/4, cited 2 | 1/4, cited 1 | `'career' \| 'consult'` |
| Advice on applying to PhD programs | topic | 5 | 5/5, cited 6 | 3/5, cited 3 | 4/5, cited 5 | `'advic' \| 'appli' \| 'phd' \| 'program'` |
| Events about AI policy and governing AI | topic | 5 | 3/5, cited 3 | 4/5, cited 3 | 4/5, cited 4 | `'ai' \| 'govern' \| 'polici'` |
| Discussions of the midterm election results | topic | 6 | 6/6, cited 6 | 5/6, cited 5 | 6/6, cited 6 | `'discuss' \| 'elect' \| 'midterm' \| 'result'` |
| Hackathons I could join | topic | 3 | 3/3, cited 3 | 3/3, cited 4 | 3/3, cited 4 | `'could' \| 'hackathon' \| 'join'` |
| Middle East and Israel security talks | topic | 4 | 3/4, cited 3 | 3/4, cited 3 | 3/4, cited 3 | `'east' \| 'israel' \| 'middl' \| 'secur' \| 'talk'` |
| Career fairs | topic | 6 | 5/6, cited 6 | 4/6, cited 4 | 5/6, cited 6 | `'career' \| 'fair'` |
| What films are showing on Saturday, November 7? | date | 4 | 4/4, cited 4 | 4/4, cited 4 | 4/4, cited 4 | `'7' \| 'film' \| 'saturday' \| 'show'` |
| Startup workshops on November 12 | date | 2 | 2/2, cited 3 | 0/2, cited 0 | 1/2, cited 2 | `'startup' \| 'workshop'` |
| Anything about climate on November 20? | date | 1 | 1/1, cited 2 | 1/1, cited 2 | 1/1, cited 2 | `'20' \| 'climat'` |
| Is there a basketball game this week? | none | 0 | –, cited 0 | –, cited 0 | –, cited 0 | `'basketbal' \| 'game'` |
| Any yoga classes? | none | 0 | –, cited 0 | –, cited 0 | –, cited 0 | `'class' \| 'yoga'` |
| Chess club or chess tournament | none | 0 | –, cited 0 | –, cited 0 | –, cited 0 | `'chess' \| 'club' \| 'tournament'` |
| Where's the farmers market? | none | 0 | –, cited 0 | –, cited 0 | –, cited 0 | `'farmer' \| 'market'` |

## Misses

Targets a mode did not retrieve in its top k.

- **vector** (6): classical: Harvard University Choir Fall Concert; consulting: CaseQuestions 2026; aigov: Tech & AI Seminar; aigov: Governing Technology in an Age of Geopolitical Risk; mideast: Arrested Development: The US-Iran War; careerfairs: Harvard Divinity School: Greater Boston Religion & Theology Graduate Fair
- **fts** (32): python: Python Bytes: Data Visualization; nuclear: Russian Strategic Nuclear Modernization; nuclear: The Risks of Nuclear War in the Early 1980s; nuclear: Fixing a Broken NPT Review Process; nuclear: The Arms Control Paradox; worship: Morning Prayers; worship: Sunday Service; worship: Evensong Service; worship: Compline Service; worship: Commemoration of the War Dead Sunday; speaking: Speaking Under Pressure; speaking: Crimson Toastmasters Information Session; founders: Founder Clinic: Getting to Product-Market Fit; founders: B2B Sales: Getting to Product-Market Fit; founders: Founder Clinic: Build Your MVP; medschool: The Medical School Application Process; medschool: Pre-Health Community Check-In; ukraine: Wartime Diplomacy: Ukraine, Russia and the United States; ibanking: PJT Partners Corporate Presentation; ibanking: Morgan Stanley: 2026 Early Insights Program; consulting: Bain: 2026 North America Undergrad; consulting: Bain & Company 2026 Harvard 'Day in the Life'; consulting: CaseQuestions 2026; phdapps: PhD Applications: Tips & Strategies (Humanities; phdapps: Graduate Application Workshop: Engineering Graduate Essays; aigov: Governing Technology in an Age of Geopolitical Risk; midterms: Beyond the Ballot; mideast: Arrested Development: The US-Iran War; careerfairs: Harvard Climate and Sustainability Career Expo; careerfairs: Harvard Divinity School: Greater Boston Religion & Theology Graduate Fair; ilab-nov12: Founder Clinic: Getting to Product-Market Fit; ilab-nov12: Fundraising 101
- **hybrid** (12): founders: Founder Clinic: Getting to Product-Market Fit; founders: Founder Clinic: Build Your MVP; ibanking: PJT Partners Corporate Presentation; ibanking: Morgan Stanley: 2026 Early Insights Program; consulting: Bain: 2026 North America Undergrad; consulting: Bain & Company 2026 Harvard 'Day in the Life'; consulting: CaseQuestions 2026; phdapps: Graduate Application Workshop: Engineering Graduate Essays; aigov: Governing Technology in an Age of Geopolitical Risk; mideast: Arrested Development: The US-Iran War; careerfairs: Harvard Divinity School: Greater Boston Religion & Theology Graduate Fair; ilab-nov12: Founder Clinic: Getting to Product-Market Fit

## Cited beyond the labels

Events the model recommended that are not targets: a wrong recommendation, or one the labels missed. Read these before trusting cited precision.

- **vector** (6): medschool: UC Berkeley and UC San Francisco: Master of Translational Medicine Virtual Information Session; medschool: Georgetown University Medical Center : MS in Pharmacology Virtual Information Session; classical: Office for the Arts at Harvard presents Arts for Life's Sake: A Conversation with Yo-Yo Ma '76 and Stephen Colbert; ukraine: The Transformation of Warfare: Ten Propositions; careerfairs: Summer Opportunities & Funding Fair; ilab-nov12: Formlabs: Startup Trek
- **fts** (2): ibanking: Bank of America: APAC Careers Roadshow [Registration Deadline]; consulting: Career Pathways in Education
- **hybrid** (6): founders: Virtual Founder Circle; medschool: Harvard Coleman Family Ventures Summer Fellowship in Pediatrics & Family Medicine Info Session; medschool: UC Berkeley and UC San Francisco: Master of Translational Medicine Virtual Information Session; ukraine: The Transformation of Warfare: Ten Propositions; careerfairs: Summer Opportunities & Funding Fair; ilab-nov12: Formlabs: Startup Trek

## Answers to the none questions

- **vector**, Is there a basketball game this week? (cited 0): There are no basketball games listed on Yardbird for this week. Feel free to browse Yardbird directly to see if any new athletic events have been added.
- **vector**, Any yoga classes? (cited 0): There are no yoga classes listed on Yardbird right now. Please browse Yardbird to see if any are added later.
- **vector**, Chess club or chess tournament (cited 0): I'm sorry, but there are no chess club or chess tournament events listed on Yardbird right now. Please feel free to browse Yardbird to see if any other events catch your eye!
- **vector**, Where's the farmers market? (cited 0): There is nothing on Yardbird that matches right now, as there are no farmers markets listed. Feel free to browse Yardbird for other upcoming events!
- **fts**, Is there a basketball game this week? (cited 0): There are no basketball games listed on Yardbird for this week. Feel free to browse Yardbird for other upcoming campus activities!
- **fts**, Any yoga classes? (cited 0): There are no yoga classes listed right now. Please browse Yardbird for other fitness or wellness options.
- **fts**, Chess club or chess tournament (cited 0): There are no chess club or chess tournament events listed on Yardbird right now. Feel free to browse Yardbird directly for other activities!
- **fts**, Where's the farmers market? (cited 0): I'm sorry, but there is nothing on Yardbird about a farmers market right now. Please feel free to browse Yardbird for other activities!
- **hybrid**, Is there a basketball game this week? (cited 0): There are no basketball games listed on Yardbird this week. Feel free to browse Yardbird for other upcoming campus activities!
- **hybrid**, Any yoga classes? (cited 0): There are no yoga classes listed on Yardbird right now. Please browse Yardbird to see what else is coming up!
- **hybrid**, Chess club or chess tournament (cited 0): There are no chess clubs or chess tournaments listed right now. Please browse Yardbird for other campus events.
- **hybrid**, Where's the farmers market? (cited 0): There are no farmers market events listed on Yardbird right now. Please browse Yardbird to find more campus happenings.
