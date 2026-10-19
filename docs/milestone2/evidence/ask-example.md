# One end-to-end retrieval example

Captured 2026-10-19T19:46:03Z, commit a9e4b4c, through llm-service in proxy mode.
Embeddings: `gemini-embedding-2` at 768 dimensions, the real model. Chat: every Gemini chat model on
this key had used up its free-tier daily quota by the time of the capture (see `quota-429.log`), so
the final answer step is shown failing exactly as it failed, and the command to reproduce it with
quota is at the end.

## 1. Query to retrieved context, from the shell

`EMBED_ARGS='--ask "<question>"' docker compose run --rm --no-deps embedder`: the question is embedded,
the nearest chunks among upcoming visible events are found (cosine distance, HNSW index), the best chunk
per event is kept, and the top events are printed with the chunk that matched. Then the model is asked.

```
question: Any machine learning or AI talks in the next two weeks?

retrieved 6 event(s) (gemini-embedding-2, nearest first, cosine distance):
  id 15  distance 0.323  Computer Science Colloquium Series - David Alvarez-Melis (Harvard SEAS
      Event: Computer Science Colloquium Series - David Alvarez-Melis (Harvard SEAS)
      When: Thursday October 29, 2026 at 2:30 PM to 03:30 PM
      Where: Science and Engineering Complex (SEC), LL2.224, 150 Western Avenue, Allston, MA 02134
      Category: academic
      Tags: academic, lecture, seminar-colloquium, in-person, seminar, computer-science, open-to-public, free-food
      Source: harvard
  id 5  distance 0.324  Neural Network Scaling Limits: From Theory to Practice
      Event: Neural Network Scaling Limits: From Theory to Practice
      When: Thursday October 22, 2026 at 3:00 PM to 04:00 PM
      Where: Maxwell Dworkin, MD 119, 33 Oxford Street, Cambridge, MA 02138
      Category: academic
      Tags: academic, lecture, seminar-colloquium, in-person, seminar, ai, engineering, undergraduates, graduate-students, phd-students, alumni, open-to-public
      Source: ha
  id 176  distance 0.330  Author Talk - Adam Grant presents VIBE: The Secrets of Strong Connecti
      Event: Author Talk - Adam Grant presents VIBE: The Secrets of Strong Connections in a Lonely World
      When: Thursday October 29, 2026 at 6:00 PM to 06:00 PM
      Where: Sanders Theatre, 45 Quincy St., Cambridge
      Category: academic
      Tags: academic, lecture, in-person, ticketed, evening, literature
      Source: harvard gazette
      
      Join the Harvard COOP for an evening with #1
  id 216  distance 0.331  What We Learned Teaching Harvard Faculty to Build with Al
      Event: What We Learned Teaching Harvard Faculty to Build with Al
      When: Thursday November 12, 2026 at 12:00 PM to 01:00 PM
      Where: Zoom
      Category: other
      Tags: academic, workshop-training, virtual, free, harvard-id-required, workshop, education
      Source: harvard gazette
      
      This summer the Bok Center's Learning Lab ran four-day, hands-on AI intensives for Harvard f
  id 2  distance 0.332  PAI seminar: Riding the AI Wave to Catalyze Power Grid Transformation
      Event: PAI seminar: Riding the AI Wave to Catalyze Power Grid Transformation
      When: Thursday October 22, 2026 at 10:00 AM to 11:00 AM
      Where: Science and Engineering Complex (SEC), 3.314, 150 Western Avenue, Allston, MA 02134
      Category: academic
      Tags: academic, lecture, seminar-colloquium, in-person, seminar, ai
      Source: harvard seas
      
      mers, and modeling the co
  id 16  distance 0.336  Human-in-the-Loop robot learning
      Event: Human-in-the-Loop robot learning
      When: Friday October 30, 2026 at 3:00 PM to 04:00 PM
      Where: SEC, LL2.221, 150 Western Ave, Allston, MA 02134
      Category: academic
      Tags: academic, lecture, seminar-colloquium, in-person, seminar, computer-science
      Source: harvard seas
      
      ences working on computer vision for wearable robotics, following a PhD in Bioengineer

answer: none, the chat call failed and is not retried here: gateway gave up after its own retry (502): {"detail":"upstream returned 429: {'code': 429, 'message': 'You exceeded your current quota, please check your plan and billing details. For more information on this error, head to: https://ai.google.dev/gemini-api/docs/rate-limits. To monitor your current 

```

```
question: Something social with free food this week

retrieved 6 event(s) (gemini-embedding-2, nearest first, cosine distance):
  id 174  distance 0.296  Harvard Art Museums at Night
      Event: Harvard Art Museums at Night
      When: Thursday October 29, 2026 at 5:00 PM to 09:00 PM
      Where: Harvard Art Museums, 32 Quincy St., Cambridge
      Category: social
      Tags: social, arts, exhibition, in-person, free, evening, design
      Source: harvard gazette
      
      Join us for an evening of art, fun, food, and more! We’re celebrating our special exhibition On Location: D
  id 150  distance 0.299  Beyond Common Ground: How Everyday Places Solve Big Social Challenges
      Event: Beyond Common Ground: How Everyday Places Solve Big Social Challenges
      When: Monday October 26, 2026 at 12:00 PM to 01:00 PM
      Where: Bowie-Vernon Conference Room (K262), CGIS Knafel Building, 1737 Cambridge St., Cambridge
      Category: social
      Tags: social, in-person, free, competition, social-sciences
      Source: harvard gazette
  id 6  distance 0.305  October Interfaith Dinner hosted with SEAS
      Event: October Interfaith Dinner hosted with SEAS
      When: Thursday October 22, 2026 at 6:00 PM to 07:30 PM
      Where: Science and Engineering Complex (SEC), LL2.229, 150 Western Avenue, Allston, MA 02134
      Category: social
      Tags: social, community, religious-spiritual, in-person, registration-required, evening, religion, ethics
      Source: harvard seas
      
      Join us for a s
  id 173  distance 0.308  ArtsThursdays: Halloween at the Museum
      Event: ArtsThursdays: Halloween at the Museum
      When: Thursday October 29, 2026 at 5:00 PM to 09:00 PM
      Where: Harvard Museum of Natural History, 26 Oxford St., Cambridge
      Category: social
      Tags: social, in-person, free, registration-required, evening, arts, design, open-to-public
      Source: harvard gazette
      
      ree and open to the public. Let us know you are coming!
  id 55  distance 0.309  Fall 2026 George Parker Winship Lecture: "Creativity and Pop Culture: 
      Event: Fall 2026 George Parker Winship Lecture: "Creativity and Pop Culture: Black Panther, House Party, and the Joy of Collecting"
      When: Thursday October 22, 2026 at 5:30 PM to 07:30 PM
      Where: Houghton Library, Lamont Library
      Category: social
      Tags: academic, lecture, social, evening, history, film, free-food
      Source: harvard library
      
      Houghton Library welco
  id 14  distance 0.310  Fill Your Cup at Happy Harvest
      Event: Fill Your Cup at Happy Harvest
      When: Thursday October 29, 2026 at 1:00 PM to 03:00 PM
      Where: Science and Engineering Complex (SEC), 1.307/1.308, 150 Western Avenue, Allston, MA 02134
      Category: social
      Tags: social, in-person, free-food
      Source: harvard seas
      
      The SEAS Social Committee and Office for Belonging, Engagement, and Community welcome staff to

answer: none, the chat call failed and is not retried here: gateway gave up after its own retry (502): {"detail":"upstream returned 429: {'code': 429, 'message': 'You exceeded your current quota, please check your plan and billing details. For more information on this error, head to: https://ai.google.dev/gemini-api/docs/rate-limits. To monitor your current 

```

## 2. The same question over the API

`POST /ask` with a bearer token, as the Ask page does. With quota, the response is
`{"answer": ..., "events": [EventCard, ...]}` holding only the events the model cited; today it is the
502 the backend returns when the gateway has already retried and given up, with the gateway's reason.

```
POST /ask  {"question": "Any machine learning or AI talks in the next two weeks?"}
HTTP 502
{
  "detail": "the model could not answer: gateway gave up after its own retry (502): {\"detail\":\"upstream returned 429: {'code': 429, 'message': 'You exceeded your current quota, please check your plan and billing details. For more information on this error, head to: https://ai.google.dev/gemini-api/docs/rate-limits. To monitor your current usage, head to: https://ai.dev/rate-limit. "
}
```

## 3. Backend log lines

```
backend-1  | INFO  [alembic.runtime.migration] Running upgrade 0008 -> 0009, Retrieval for POST /ask: event text in chunks, each with a pgvector embedding.
backend-1  | INFO:     172.19.0.1:33696 - "POST /ask HTTP/1.1" 502 Bad Gateway
backend-1  | INFO:     172.19.0.1:52800 - "POST /ask HTTP/1.1" 502 Bad Gateway
backend-1  | INFO:     172.19.0.1:51972 - "POST /ask HTTP/1.1" 502 Bad Gateway
```

## 4. The index these queries ran against

```
  embedding_model   | chunks | events |            newest             
--------------------+--------+--------+-------------------------------
 gemini-embedding-2 |    324 |    219 | 2026-10-19 19:44:30.151861+00
(1 row)

```

## Reproducing with chat quota

```bash
EMBED_ARGS='--ask "Any machine learning or AI talks in the next two weeks?"' docker compose run --rm --no-deps embedder
curl -s -X POST localhost:8000/ask -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{"question": "Any machine learning or AI talks in the next two weeks?"}'
```
