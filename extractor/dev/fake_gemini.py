"""A fake Gemini, so the extractor's LLM path can be tested end to end with no API key.

It stands in for Gemini's native generateContent API, which llm-service calls
in proxy mode. It is not a model. It reads the page text in the prompt and
returns every link whose URL carries a date (careerservices.fas.harvard.edu
links look like /events/2026/10/15/slug/) as an event on that date. It also
adds one invented event and one invented link, which the extractor must reject
and drop. That exercises the real path: extractor -> llm-service (schema
simplification, validation, retry header) -> "Gemini" -> back, with no credits
spent.

    python extractor/dev/fake_gemini.py                    # listens on 127.0.0.1:8002
    cd llm-service && UPSTREAM_BASE_URL=http://127.0.0.1:8002/v1beta UPSTREAM_API_KEY=fake         uvicorn main:app --port 8001                       # gateway in proxy mode

Expect Career Services events to be found. Pages without dated links (HKS,
i-lab) yield only the invented event, which must appear in rejected.jsonl.
For real extraction quality, use a real key; see extractor/README.md.

It also answers the backend classifier's prompt (backend/app/enrich.py, run
as `python -m app.enrich` against the same gateway): a category and one
subcategory picked from a few title words, plus keywords that include
"Harvard" and a year, which the backend's blocklist must drop.
"""
import json
import re
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

LINK = re.compile(r"\[([^\]]{4,200})\]\((https?://[^)\s]*/(20\d\d)/(\d\d)/(\d\d)/[^)\s]*)\)")
CALLS = {"n": 0}


def extract(prompt: str) -> list[dict]:
    text = prompt.split('Page content:', 1)[-1]
    events, seen = [], set()
    for title, url, y, m, d in LINK.findall(text):
        if url in seen or title.startswith("!"):
            continue
        seen.add(url)
        events.append({
            "title": title.strip(), "start_local": f"{y}-{m}-{d}", "end_local": None,
            "description": None, "category": "career",
            "location": None, "event_url": url, "rsvp_url": None, "image_url": None,
            "registration": "unknown", "tags": [],
        })
    soon = (date.today() + timedelta(days=7)).isoformat()
    events.append({  # not on any page: must be rejected
        "title": "Invented Networking Gala For Testing", "start_local": f"{soon}T18:00",
        "end_local": None, "description": None, "category": "social", "location": None,
        "event_url": None, "rsvp_url": None, "image_url": None, "registration": "unknown", "tags": [],
    })
    if len(events) > 1:  # an invented link on a real event: must be dropped
        events[0]["rsvp_url"] = "https://invented.example.com/rsvp"
    return events


CAREER_WORDS = ("career", "interview", "resume", "recruit", "info session", "job", "networking", "employer")
ARTS_WORDS = ("film", "music", "concert", "open mic", "exhibit", "screening", "theater")
SOCIAL_WORDS = ("trivia", "party", "fest", "coffee", "food", "ball", "night")


def classify(prompt: str) -> list[dict]:
    """The backend's classifier prompt (backend/app/enrich.py): one result per
    "### id N" block, decided by a few title words. Valid slugs only, because the
    gateway checks the enums; plus "Harvard" and a year as keywords, which the
    backend's blocklist must drop."""
    results = []
    for block in prompt.split("### id ")[1:]:
        event_id = int(block.split("\n", 1)[0].strip())
        match = re.search(r"^title: (.*)$", block, re.M)
        title = (match.group(1) if match else "").lower()
        if any(w in title for w in CAREER_WORDS):
            primary, sub = "career", ("info-session" if "info session" in title else "career-skills")
        elif any(w in title for w in ARTS_WORDS):
            primary, sub = "arts", ("film-screening" if "film" in title or "screening" in title else "music-concert")
        elif any(w in title for w in SOCIAL_WORDS):
            primary, sub = "social", ("games-trivia" if "trivia" in title else "party-mixer")
        else:
            primary, sub = "academic", "lecture"
        words = re.findall(r"[a-z]{5,}", title)[:3]
        results.append({
            "id": event_id, "primary_category": primary, "secondary_category": "none",
            "subcategories": [sub], "general_tags": [], "keywords": words + ["Harvard", "2026"],
            "confidence": 0.8,
        })
    return results


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        prompt = "".join(p.get("text", "") for c in body.get("contents", []) for p in c.get("parts", []))
        CALLS["n"] += 1
        if "Classify each event" in prompt:
            results = classify(prompt)
            print(f"[fake-gemini] call {CALLS['n']}: classification of {len(results)} events", flush=True)
            answer = {"results": results}
        else:
            events = extract(prompt)
            print(f"[fake-gemini] call {CALLS['n']}: {self.path} schema={'responseSchema' in body.get('generationConfig', {})} "
                  f"prompt={len(prompt)} chars -> {len(events)} events", flush=True)
            answer = {"events": events}
        out = json.dumps({
            "candidates": [{"content": {"role": "model", "parts": [{"text": json.dumps(answer)}]}}],
            "usageMetadata": {"promptTokenCount": len(prompt) // 4, "candidatesTokenCount": 50 * len(next(iter(answer.values()))),
                              "totalTokenCount": len(prompt) // 4 + 50 * len(next(iter(answer.values())))},
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 8002), Handler).serve_forever()
