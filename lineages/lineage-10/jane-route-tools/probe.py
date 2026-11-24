"""Same-request probe: one fixed non-secret request to the gateway (exactly floor.realtime's body) and the same
request on Bedrock Converse directly. Prints no key. Usage: python3 probe.py gateway|direct|info"""
import json, os, subprocess, sys, time, urllib.request, urllib.error

SYSTEM = "You are a lab assistant answering a connectivity check."
TEXT = "Reply with the single word: ready"
MAXTOK = 8000
GW = "https://llm.dev.exowatt.com"


def key():
    p = subprocess.run(["bash", "-c", "timeout 20 phi auth token | tail -1"], capture_output=True, text=True, timeout=30)
    return p.stdout.strip()


def gw(path, body=None):
    k = key()
    req = urllib.request.Request(GW + path, data=json.dumps(body).encode() if body else None,
                                 method="POST" if body else "GET",
                                 headers={"Authorization": f"Bearer {k}", "Content-Type": "application/json",
                                          "User-Agent": "exowatt-jane-floor/0.1"})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            st, h, raw = r.status, dict(r.headers.items()), r.read()
    except urllib.error.HTTPError as e:
        st, h, raw = e.code, dict(e.headers.items()), e.read()
    return st, h, raw.decode("utf-8", "replace").replace(k, "***"), 1e3 * (time.perf_counter() - t0)


mode = sys.argv[1]
if mode == "gateway":
    body = {"model": "claude-opus-5-5", "max_tokens": MAXTOK,
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": [{"type": "text", "text": TEXT}]}],
            "reasoning_effort": "high"}
    st, h, raw, ms = gw("/v1/chat/completions", body)
    hl = {k.lower(): v for k, v in h.items() if k.lower().startswith("x-litellm") or k.lower() in ("x-request-id",)}
    hl = {k: v for k, v in hl.items() if not any(w in k for w in ("cost", "budget", "spend"))}
    print(json.dumps({"status": st, "ms": round(ms), "headers": hl, "body": json.loads(raw) if st == 200 else raw[:800]}, indent=1))
elif mode == "info":
    for path in ("/v1/models", "/model/info?litellm_model_id=", "/v1/model/info"):
        st, h, raw, ms = gw(path)
        print(path, st)
        try:
            d = json.loads(raw)
        except ValueError:
            print(raw[:300]); continue
        for m in d.get("data", []):
            s = json.dumps(m)
            if "opus-5-5" in s or m.get("model_name") in ("opus", "claude-opus-5-5") or m.get("id") in ("opus", "claude-opus-5-5"):
                lp = m.get("litellm_params") or {}
                mi = m.get("model_info") or {}
                print(" ", json.dumps({"name": m.get("model_name") or m.get("id"),
                                       "litellm_params": {k: v for k, v in lp.items() if "cost" not in k and "key" not in k and "secret" not in k},
                                       "model_info": {k: mi.get(k) for k in ("id", "key", "thinking_always_on", "supports_sampling_params", "max_tokens")}}))
elif mode == "direct":
    import boto3
    c = boto3.Session(profile_name=os.environ.get("AWS_PROFILE", "exowatt-sso"), region_name="us-east-1").client("bedrock-runtime")
    req = json.loads(open(sys.argv[2]).read()) if len(sys.argv) > 2 else {
        "modelId": "global.anthropic.claude-opus-5-5",
        "system": [{"text": SYSTEM}],
        "messages": [{"role": "user", "content": [{"text": TEXT}]}],
        "inferenceConfig": {"maxTokens": MAXTOK},
        "additionalModelRequestFields": {"thinking": {"type": "adaptive"}, "output_config": {"effort": "high"}}}
    t0 = time.perf_counter()
    r = c.converse(**req)
    ms = 1e3 * (time.perf_counter() - t0)
    r.pop("ResponseMetadata", None)
    print(json.dumps({"ms": round(ms), "sent": req, "resp": r}, indent=1, default=str))
