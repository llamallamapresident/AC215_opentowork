"""DEV ONLY: a fake WhatsApp (Meta's Cloud API and a phone) for trying the chatbot locally.

What it stubs: Meta. The backend sends messages to the Graph API and Meta posts students'
messages to the backend's webhook, signed with the app secret.
What it does: answers the backend's Graph API calls (POST /<version>/<phone id>/messages)
and records them; serves a phone at http://localhost:8003 where you type as a student
(or press a message's buttons), and posts each one to the backend's webhook, signed as
Meta would sign it.
What the real version is: Meta's Cloud API and a real phone; nothing here ships.

    cd backend && uv run python dev/fake_whatsapp.py
    # the backend needs, e.g. in backend/.env or the root .env for compose:
    WHATSAPP_API_BASE=http://localhost:8003/v23.0    (compose: http://fake-whatsapp:8003/v23.0)
    WHATSAPP_TOKEN=dev  WHATSAPP_APP_SECRET=dev-secret  WHATSAPP_VERIFY_TOKEN=dev
    WHATSAPP_PHONE_NUMBER_ID=100000000000001  WHATSAPP_BUSINESS_NUMBER=15550000000

Environment of this script: BACKEND_URL (http://localhost:8000), WHATSAPP_APP_SECRET
(dev-secret, the same as the backend's), PORT (8003).
"""
import hashlib
import hmac
import json
import os
import time
import uuid

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse

BACKEND_URL = os.environ.get("BACKEND_URL", "http://localhost:8000").rstrip("/")
SECRET = os.environ.get("WHATSAPP_APP_SECRET", "dev-secret")
PORT = int(os.environ.get("PORT", "8003"))

app = FastAPI(title="fake WhatsApp")
LOG: list[dict] = []  # {"at", "number", "direction": "in"|"out", "message"}


@app.post("/{version}/{phone_id}/messages")
async def graph_send(version: str, phone_id: str, request: Request):
    """The Graph API's send call: record it, answer as Meta does."""
    body = await request.json()
    if body.get("status") == "read":
        return {"success": True}
    wamid = f"wamid.fake.{uuid.uuid4().hex[:12]}"
    LOG.append({"at": time.time(), "number": "+" + str(body.get("to", "")), "direction": "out", "message": body,
                "id": wamid})
    kind = body.get("type")
    text = (body.get("text") or {}).get("body") or ((body.get("interactive") or {}).get("body") or {}).get("text") \
        or json.dumps(body.get("template"))
    print(f"--> {body.get('to')} [{kind}] {text}\n", flush=True)
    return {"messaging_product": "whatsapp", "contacts": [{"input": body.get("to"), "wa_id": body.get("to")}],
            "messages": [{"id": wamid}]}


def _webhook(number: str, message: dict) -> int:
    payload = {"object": "whatsapp_business_account", "entry": [{"id": "waba", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "metadata": {"phone_number_id": "fake"},
        "contacts": [{"wa_id": number.lstrip("+"), "profile": {"name": "Dev"}}],
        "messages": [{"from": number.lstrip("+"), "id": f"wamid.in.{uuid.uuid4().hex[:12]}",
                      "timestamp": str(int(time.time())), **message}]}}]}]}
    raw = json.dumps(payload).encode()
    signature = "sha256=" + hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
    response = httpx.post(f"{BACKEND_URL}/whatsapp/webhook", content=raw, timeout=60,
                          headers={"Content-Type": "application/json", "X-Hub-Signature-256": signature})
    return response.status_code


@app.post("/_say")
async def say(request: Request):
    """The phone: {number, text} or {number, button_id, title} (a pressed reply button)."""
    body = await request.json()
    number = "+" + "".join(ch for ch in str(body.get("number", "")) if ch.isdigit())
    if body.get("button_id"):
        message = {"type": "interactive", "interactive": {"type": "button_reply", "button_reply": {
            "id": body["button_id"], "title": body.get("title", "")}}}
        shown = f"[{body.get('title', body['button_id'])}]"
    else:
        message = {"type": "text", "text": {"body": str(body.get("text", ""))}}
        shown = str(body.get("text", ""))
    LOG.append({"at": time.time(), "number": number, "direction": "in", "message": {"type": "text",
                                                                                     "text": {"body": shown}}})
    status = _webhook(number, message)
    return {"webhook_status": status}


@app.get("/_log")
def log(number: str = "", after: float = 0):
    digits = "+" + "".join(ch for ch in number if ch.isdigit())
    return [e for e in LOG if e["number"] == digits and e["at"] > after]


PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fake WhatsApp</title><style>
body{margin:0;font:15px/1.4 -apple-system,Segoe UI,Helvetica,Arial,sans-serif;background:#0b141a;color:#e9edef;display:flex;justify-content:center}
main{width:100%;max-width:440px;height:100vh;display:flex;flex-direction:column;background:#0b141a}
header{padding:12px 16px;background:#202c33;display:flex;gap:8px;align-items:center}
header input{flex:1;background:#2a3942;border:0;color:#e9edef;border-radius:8px;padding:8px}
#log{flex:1;overflow:auto;padding:12px;display:flex;flex-direction:column;gap:6px}
.msg{max-width:85%;padding:8px 10px;border-radius:8px;white-space:pre-wrap;word-wrap:break-word}
.in{align-self:flex-end;background:#005c4b}.out{align-self:flex-start;background:#202c33}
.foot{font-size:12px;color:#8696a0;margin-top:4px}.btns{display:flex;flex-direction:column;gap:4px;margin-top:6px}
.btns button{background:#2a3942;border:0;color:#53bdeb;border-radius:6px;padding:7px;font:inherit;cursor:pointer}
form{display:flex;gap:8px;padding:10px;background:#202c33}form input{flex:1;background:#2a3942;border:0;color:#e9edef;border-radius:20px;padding:10px 14px;font:inherit}
form button{background:#00a884;border:0;color:#fff;border-radius:20px;padding:0 16px;font-weight:600;cursor:pointer}
</style></head><body><main>
<header>Phone <input id="num" value="+16175550123" aria-label="Your number"></header>
<div id="log"></div>
<form id="f"><input id="t" placeholder="Message (try LINK ABC123, help, jazz this weekend)" autocomplete="off"><button>Send</button></form>
</main><script>
const log=document.getElementById('log');let after=0;
const fmt=s=>s.replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c])).replace(/\\*([^*\\n]+)\\*/g,'<b>$1</b>').replace(/_([^_\\n]+)_/g,'<i>$1</i>');
function draw(e){const m=e.message,d=document.createElement('div');d.className='msg '+e.direction;
 if(m.type==='text'){d.innerHTML=fmt(m.text.body)}
 else if(m.type==='interactive'){const i=m.interactive;d.innerHTML=fmt(i.body.text)+(i.footer?'<div class="foot">'+fmt(i.footer.text)+'</div>':'');
  const b=document.createElement('div');b.className='btns';for(const x of i.action.buttons){const k=document.createElement('button');k.textContent=x.reply.title;
  k.onclick=()=>send({button_id:x.reply.id,title:x.reply.title});b.appendChild(k)}d.appendChild(b)}
 else if(m.type==='template'){d.innerHTML='<i>template '+m.template.name+'</i>\\n'+fmt(m.template.components[0].parameters.map(p=>p.text).join('\\n'));
  const b=document.createElement('div');b.className='btns';const k=document.createElement('button');k.textContent="Can't make it";
  k.onclick=()=>send({button_id:m.template.components[1].parameters[0].payload,title:"Can't make it"});b.appendChild(k);d.appendChild(b)}
 log.appendChild(d);log.scrollTop=log.scrollHeight}
async function poll(){try{const r=await fetch('/_log?number='+encodeURIComponent(num.value)+'&after='+after);for(const e of await r.json()){after=Math.max(after,e.at);draw(e)}}catch{}}
async function send(body){await fetch('/_say',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({number:num.value,...body})});poll()}
document.getElementById('f').onsubmit=e=>{e.preventDefault();const v=t.value.trim();if(v){t.value='';send({text:v})}};
num.onchange=()=>{after=0;log.innerHTML='';poll()};setInterval(poll,800);poll();
</script></body></html>"""


@app.get("/", response_class=HTMLResponse)
def phone():
    return PAGE


if __name__ == "__main__":
    print(f"fake WhatsApp on http://localhost:{PORT}  ->  webhook {BACKEND_URL}/whatsapp/webhook", flush=True)
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="warning")
