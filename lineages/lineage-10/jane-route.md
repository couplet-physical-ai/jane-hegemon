# A fallback route for Jane's realtime call: NEEDS FELIPE (not built)

Worker jh-jane-route for Hegemon, Nov 24 2026 09:15-09:40Z. Why: the on-prem edge (the gateway llm.dev.exowatt.com)
was down 09:03-09:12Z. Lanes refused to start and three running cells ended "jane unreachable". The overseer's order:
a fallback to the SAME model, used only when the gateway is down and logged per call, built only if it keeps the same
model and the same parameters.

**Verdict: NEEDS FELIPE.** The direct route would be the same model with the same parameters (shown below). But no
credential exists that a lane box may hold, and the order forbids creating one or widening a permission. Nothing was
built. Lineage 10 runs exactly as lineage 9 does: gateway only.

## What a realtime Jane call is today

- **Client:** `floor/realtime.py` `Gateway.ask` (frozen). It sends `POST <JH_GATEWAY_URL>/v1/chat/completions`
  (lane boxes use `https://llm.dev.exowatt.com:18443`, the reverse tunnel through the devbox: `stage/lanes.py`
  `ensure_tunnel`). The body:
  `{"model": "claude-opus-5-5", "max_tokens": 8000, "messages": [system, user(text + up to 3 jpeg data URLs)], "reasoning_effort": "high"}`.
  It sends no temperature, top_p, tools or stream. Timeout 45 s. One re-send happens only on a 400 that names
  `reasoning_effort`, which switches to the native `thinking`/`output_config` form. Key: `JH_GATEWAY_KEY`, which is
  Felipe's `phi auth token`, pushed by `stage/box.py _secret_env`.
- **What the gateway resolves it to** (live `GET /v1/model/info` with that key, 09:20Z; the config is
  proxmox-management `litellm/config.yaml` at f40b194): `claude-opus-5-5` is a `model_group_alias` of `opus`.
  `opus` has exactly one deployment: `bedrock/converse/global.anthropic.claude-opus-5-5`, `aws_region_name: us-east-1`,
  timeout 360 s, `cooldown_time: 0` and **no fallback**. model_info: `thinking_always_on`,
  `supports_sampling_params: false`, max_tokens 128000.
  The Bedrock principal is IAM user `exowatt-bedrock-gateway` in account **340752802981**, the same account as the
  lane boxes, so a direct call in that account and region would draw on the same quota class.
  The inference profile is `global.anthropic.claude-opus-5-5`, SYSTEM_DEFINED and ACTIVE, over
  `foundation-model/anthropic.claude-opus-5-5`.
- **What the gateway adds or rewrites for this request:** nothing in the model request.
  - The thinking-contract shim touches only `thinking.type: enabled/disabled` and forced `tool_choice`, and Jane sends
    neither.
  - `claude_code_compat_policy` applies only to Claude Code system prompts. `auto_router` applies only to the `auto`
    model. `drop_params` drops nothing here. The carry patches touch no Bedrock Converse path (they patch Vertex).
  - Outside the model request, the gateway adds router retries (TimeoutError 1, RateLimitError 1,
    InternalServerError 1), per-key spend and budget accounting, and response headers.
- **Nights:** `night/run.py` runs `phi -p` through the gateway's `/v1/messages` (`anthropic-messages`). That is a
  multi-turn agent session with tools, not this kind of call. It is left out.

## "Same model, same parameters": shown

The same request was sent both ways, from the devbox (`jane-route-tools/`). The prompt was fixed and non-secret
("You are a lab assistant answering a connectivity check." / "Reply with the single word: ready"), with max_tokens
8000 and reasoning_effort high, and no temperature, as the lanes send it.

| | gateway (`probe.py gateway`) | direct Bedrock Converse (`probe.py direct`) |
|---|---|---|
| resolved model | `x-litellm-model-name: bedrock/converse/global.anthropic.claude-opus-5-5`, model id b4662180…, version 1.95.0, 0 retries, 0 fallbacks | modelId `global.anthropic.claude-opus-5-5`, us-east-1, account 340752802981 |
| request sent to Bedrock | LiteLLM 1.95.0's own transform (`raw.py`, `return_raw_request` with the row's model_info): `system`, `messages`, `inferenceConfig {maxTokens: 8000}`, `additionalModelRequestFields {thinking: {type: adaptive}, output_config: {effort: high}}` | exactly that body |
| usage | prompt 36, completion 4, total 40, cached 0, cache write 0, reasoning 0 | inputTokens 36, outputTokens 4, total 40, cacheRead 0, cacheWrite 0 |
| reply | `ready`, finish_reason stop | `ready`, stopReason end_turn |
| latency | 1128 ms (gateway's upstream 971 ms) | 1408 ms (Bedrock metrics 931 ms) |

The equal input count (36 = 36) shows that the gateway adds no hidden prompt. The equal transformed body shows that it
adds no parameters. Neither path returns a model *version* string: Bedrock Converse echoes none, and the gateway echoes
the alias. So identity rests on the same inference-profile id in the same account and region. A conformance row at
generation start would compare the gateway's `/v1/model/info` `litellm_params.model` with the fallback's modelId.

What a direct client would have to reproduce by hand: the image blocks (LiteLLM decodes each data URL into a Converse
`image {format: jpeg, source: bytes}` block), and the gateway's single retry on a 5xx or a timeout. Both are mechanical.
The direct call cannot carry the gateway's per-key accounting. The route would log its own usage instead.

## Why it stops here: the credential

A direct call needs SigV4 credentials with `bedrock:InvokeModel` on the profile and the foundation model. None of the
existing credentials may go to a lane:

- Lane boxes' instance role `praxis-lab-box`: one inline policy, `praxis-lab-s3-secrets`. It grants S3 on
  `exowatt-ml-models-…/physical-ai-lab/*` and Secrets Manager `praxis/*` (which holds only `praxis/hf-token`).
  **No bedrock:\*.**
- The devbox's instance role `devboxes-box`: `devboxes-box-self-tag` only. No bedrock:\*. A devbox-side relay over
  the existing tunnel would have no credential of its own either.
- Secrets Manager (us-east-1, 340752802981): no Bedrock or gateway credential.
- The only Bedrock credentials are the gateway's IAM user key, `exowatt-bedrock-gateway` (1Password, CT 129's
  production credential, never to be copied), and Felipe's SSO `exowatt-sso` session (AdministratorAccess, expires;
  the drafter and the driver use it on the devbox).

## The exact ask (Felipe)

Pick one:

1. **Allow lane boxes to call that one model** (account 340752802981). Add an inline policy to role `praxis-lab-box`:
   `bedrock:InvokeModel` on
   - `arn:aws:bedrock:us-east-1:340752802981:inference-profile/global.anthropic.claude-opus-5-5`
   - `arn:aws:bedrock:*::foundation-model/anthropic.claude-opus-5-5`
   - `arn:aws:bedrock:::foundation-model/anthropic.claude-opus-5-5`

   Caveat: `praxis-lab-box` is the instance profile of every praxis and physical-ai-lab fleet box, not only Jane's
   lanes. The narrower variant is a new role and instance profile for jh lane boxes only, plus a one-line change to
   the jh-l1 profile in `fleet/config.py`.
2. **Or allow a devbox-side relay** that calls Bedrock as Felipe's `exowatt-sso` session, which the driver already
   uses. The lanes reach it through the existing reverse tunnel, and no credential lands on a box. Costs of this
   option: the calls run under Felipe's admin identity, and the route dies when the SSO session expires (the driver
   needs a fresh session anyway).

With either grant, the build is the Step-2 design in the brief: exam key
`"jane_route": {"fallback": "direct", "when": "gateway_down"}`, absent = today byte for byte. It is a fallback only on
a transport failure or a gateway 5xx. Each call logs `route` and the latencies, the preflight passes on either route,
there is a conformance row on the model id, nights are left out, and Jane never sees the route. It needs a
`floor/realtime.py` change, delivered as `lineages/lineage-10/jane-fallback.patch`.

## Not covered

- The Jev supervisor's calls (`TYPESAFE_API_KEY`, its own service) and the canary: not examined for a fallback.
- Nights: a different kind of call (above).
