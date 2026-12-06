"""A stand-in for llm-service, so the browser can be driven with no credentials.

    python dev/fake_gateway.py                 serves on http://127.0.0.1:8042/v1
    LLM_BASE_URL=http://127.0.0.1:8042/v1 BROWSER_VERIFY=false \
        python main.py --brief "Boston, MA"

It invents plausible candidates from a small table of real-looking hosts, and
honours exclude_domains and the prefer/avoid wording in the prompt -- enough to
watch the loop steer itself. It is not a model: delete nothing in the real
pipeline on the strength of what it says. Replace it with the real gateway
(Vertex, grounding on) as soon as credentials exist.
"""
import json
import re
from http.server import BaseHTTPRequestHandler, HTTPServer

PLACES = [
    ("massachusetts", "university", ["mit.example", "tufts.example", "brandeis.example",
                                     "northeastern.example", "bu.example", "umass.example"]),
    ("massachusetts", "museum", ["mfa.example", "isabella.example", "peabody.example"]),
    ("massachusetts", "city", ["cambridgema.example", "somervillema.example"]),
    ("california", "university", ["berkeley.example", "caltech.example", "ucsd.example"]),
    ("california", "venue", ["fillmore.example", "greektheatre.example"]),
    ("catalonia", "city", ["barcelona.example"]),
]


def pool():
    for region, kind, hosts in PLACES:
        for host in hosts:
            yield {"url": f"https://{host}/events", "name": host.split(".")[0].title(),
                   "region": region, "kind": kind, "language": "en",
                   "why": f"a {kind} in {region} listing upcoming public events"}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        prompt = body["messages"][-1]["content"]
        excluded = set((body.get("tools") or [{}])[0].get("exclude_domains") or [])
        wanted = int(re.search(r"Find (\d+)", prompt).group(1))

        favoured = re.search(r"keeping sites like these: ([^.]+)\.", prompt)
        avoided = re.search(r"rejecting sites like these: ([^.]+)\.", prompt)
        prefer = favoured.group(1) if favoured else ""
        avoid = avoided.group(1) if avoided else ""

        found = []
        for item in pool():
            host = item["url"].split("/")[2]
            if host in excluded:
                continue
            if avoid and item["region"] in avoid:
                continue
            if prefer and item["region"] not in prefer:
                continue
            found.append(item)
            if len(found) == wanted:
                break

        payload = json.dumps({"candidates": found})
        self.respond({"id": "chatcmpl-fake", "object": "chat.completion", "model": "fake",
                      "choices": [{"index": 0, "finish_reason": "stop",
                                   "message": {"role": "assistant", "content": payload}}],
                      "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})

    def respond(self, obj):
        raw = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print("fake gateway on http://127.0.0.1:8042/v1 -- Ctrl-C to stop")
    HTTPServer(("127.0.0.1", 8042), Handler).serve_forever()
