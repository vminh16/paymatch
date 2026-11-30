"""Nghiệm thu hỏi đáp với model thật. Cần stack đang chạy và agent-worker ở LLM_MODE=live.

Chạy: python3 docs/handoff/tools/ask_chat.py
"""
import json, sys, time, uuid, urllib.request, urllib.error
def call(method, url, body=None, token=None):
    h = {"Content-Type": "application/json"}
    if token: h["Authorization"] = f"Bearer {token}"
    if method == "POST": h["Idempotency-Key"] = str(uuid.uuid4())
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(), headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r: return r.status, json.loads(r.read() or "null")
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read() or "null")
def login(phone):
    _, a = call("POST", "http://localhost:8200/sim/identity/merchant-logins", {"phone": phone, "password": "demo1234"})
    return call("POST", "http://localhost:8001/m/auth/session", {"momo_token": a["momo_token"]})[1]["session_jwt"]
M = "http://localhost:8001/m"
def ask(token, question, context=None):
    body = {"title": "Nghiệm thu hỏi đáp"} | ({"context": context} if context else {})
    cid = call("POST", M + "/conversations", body, token)[1]["conversation_id"]
    s, sent = call("POST", f"{M}/conversations/{cid}/messages", {"text": question}, token)
    start = time.time()
    while time.time() - start < 200:
        reply = call("GET", f"{M}/conversations/{cid}", token=token)[1]["messages"][-1]
        if reply["status"] != "pending": break
        time.sleep(3)
    job = call("GET", f"{M}/jobs/{sent['job_id']}", token=token)[1]
    print(f"\n### {question}\nstatus={reply['status']} {time.time()-start:.0f}s bots={[b['bot_id'] for b in job.get('bots_called') or []]}")
    print(reply["text"])
    print("unverified:", reply["unverified_values"], "| citations:", len(reply["citations"]), "| tables:", len(reply["tables"]), "| actions:", [a["kind"] for a in reply["proposed_actions"]])
    call("POST", f"{M}/conversations/{cid}:archive", {}, token)
if __name__ == "__main__":
    owner = login("0901000001")
    inv = call("GET", M + "/invoices?limit=100", token=owner)[1]["items"]
    flagged = [i for i in inv if i.get("severity") in ("yellow", "red")]
    if flagged:
        i = flagged[0]
        ask(owner, "Vì sao hóa đơn này bị cảnh báo?", {"invoice_id": i["invoice_id"]})
    else:
        print("no flagged invoice in tenant;", len(inv), "invoices")
    for q in ["Tuần này cần chi những khoản nào?", "Tháng này chi bao nhiêu cho từng nhà cung cấp?", "Mặt hàng nào tăng giá?", "Số dư có đủ trả các khoản đang chờ không?"]:
        ask(owner, q)
