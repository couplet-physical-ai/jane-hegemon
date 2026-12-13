# LLM configuration (`JANE_LLM_*`)

Every Jane-side model call can go to an endpoint you choose: OpenAI, Anthropic, or any server that speaks the OpenAI
Chat Completions API (vLLM, llama.cpp, Ollama, LM Studio, LiteLLM). A deterministic `scripted` mode needs no key and no
network; tests and CI use it.

The client is `floor/llm.py` (stdlib only, so it also runs inside an episode's Python); `jhllm.py` at the repo root is
the same module under a short name. `JANE_LLM_API` is the switch: when it is unset, every caller keeps its original
gateway path and nothing on this page applies.

| caller | with `JANE_LLM_API` set |
|---|---|
| Jane realtime, `floor.realtime.Gateway` (the L2 calls in a shift) | every call goes through `floor.llm`; `Gateway.ask` returns the same fields |
| the night agent (`JANE_NIGHT_AGENT=builtin`, `night/agent.py`) | its model; tool calls use OpenAI `tools` or Anthropic `tool_use` |
| the night agent (`JANE_NIGHT_AGENT=pi`) | upstream pi gets a generated `models.json` that points at the same endpoint |
| night preflight, `stage.round.night_preflight` | one connectivity call; text is required, cost may be 0 |
| the canary probe, `veil.canary` | Jane's answers and the classifier (transport `jhllm`) |
| Hegemon's drafter (separate repo) | reads `HEGEMON_LLM_*` first, then the same `JANE_LLM_*` names |

## Variables

| variable | meaning | default |
|---|---|---|
| `JANE_LLM_API` | `openai` (Chat Completions), `anthropic` (Messages API) or `scripted` | unset: the original gateway path |
| `JANE_LLM_BASE_URL` | `openai`: the base that `/chat/completions` is appended to, e.g. `https://api.openai.com/v1` or `http://127.0.0.1:8080/v1`. `anthropic`: `https://api.anthropic.com` (a trailing `/v1` is fine) | the provider's public URL; else the base of `JH_GATEWAY_URL` when that is set |
| `JANE_LLM_API_KEY` | the key, sent as `Authorization: Bearer` (openai) or `x-api-key` (anthropic) | `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` for the matching API; `JH_GATEWAY_KEY` only when the URL came from `JH_GATEWAY_URL` |
| `JANE_LLM_MODEL` | model id | required (no default) |
| `JANE_LLM_EFFORT` | reasoning effort: `low`, `medium`, `high`, ... sent as `reasoning_effort` (openai) or `output_config.effort` (anthropic). `none` or unset sends nothing | unset |
| `JANE_LLM_MAX_TOKENS` | output token cap for every call | the caller's own cap; anthropic needs one and gets 32000 |
| `JANE_LLM_TIMEOUT_S` | seconds per HTTP request, for every call | the caller's own timeout (realtime: the skill's `timeout_s`), else 600 |
| `JANE_LLM_RETRIES` | retries of HTTP 429, 5xx and network errors | 4 |
| `JANE_LLM_PRICE` | `in,out` or `in,out,cache_read,cache_write`, USD per million tokens, used to price each call | unset: cost is unknown (`null`), shown as 0 in totals |
| `JANE_LLM_CACHE` | `0` turns off Anthropic prompt caching (`cache_control` on the system prompt and the newest block) | on |
| `JANE_LLM_SCRIPT` | `scripted` only: a registered policy name or `module:function` | the realtime policy below |

A missing model, an unknown API or an unparseable number never raises at import: the client records the problem and
every call fails open with that message (realtime then keeps Jev's answer; the night preflight stops the night).

Behaviour common to both HTTP providers:

- Retries back off exponentially with jitter (2 s, 4 s, 8 s, ... capped at 60 s) or follow the server's `Retry-After`,
  and never run past the caller's deadline. Other 4xx answers are not retried.
- An HTTP 400 that names an optional parameter the server does not take (`reasoning_effort`, `max_tokens` where it
  wants `max_completion_tokens`, `cache_control`, `output_config`) is resent once without it, and the client remembers.
- The key is never logged, written to a file or echoed in an error message: errors are scrubbed, and the config's
  printable form shows only which variable the key came from.
- A LiteLLM proxy's `x-litellm-response-cost` header, when present, is used as the call's cost.

Check a configuration (prints no key; `check` makes one real call):

```bash
python3 -m floor.llm show
python3 -m floor.llm check
```

### Examples

```bash
# OpenAI (the key from OPENAI_API_KEY)
export JANE_LLM_API=openai JANE_LLM_MODEL=<model id> JANE_LLM_EFFORT=medium

# Anthropic (the key from ANTHROPIC_API_KEY)
export JANE_LLM_API=anthropic JANE_LLM_MODEL=<model id> JANE_LLM_EFFORT=high

# a local OpenAI-compatible server (llama.cpp, vLLM, Ollama's /v1): no key needed
export JANE_LLM_API=openai JANE_LLM_BASE_URL=http://127.0.0.1:8080/v1 JANE_LLM_MODEL=<model id>

# offline and deterministic: no key, no network, cost 0
export JANE_LLM_API=scripted
```

Use a model id your provider lists. Leave `JANE_LLM_EFFORT` unset for a model or server without a reasoning setting.

## The scripted provider

`JANE_LLM_API=scripted` answers every call from a reply policy, with token counts estimated from the text and cost 0.
The default policy is Jane's realtime role:

- an `accept` question (the reply spec offers `GO_ON`) gets `GO_ON`;
- a `decide` question gets `REGRASP` the first time in a shift, `REPLAN_TO_OBSERVED` the second time, then `GIVE_UP`
  (one `Gateway` per shift, so the count starts over each shift);
- anything without a reply spec, such as a connectivity check, gets `ready`.

Every reply is JSON that `floor.realtime.parse_reply` accepts. Code can add policies with
`floor.llm.register_policy(name, fn)`, where `fn(request, state)` returns a string or
`{"text": ..., "tool_calls": [{"name", "arguments"}]}`; `request` holds the system prompt, the messages, the tools and
the newest user text.

## The night on one machine

Production nights run `phi` (a build of the pi coding agent) inside bubblewrap as a separate `jane` user, with the
model reached only through a relay. A single machine without sudo can run the same night (same workspace, rehearsal
spool, code gate and ship rule) under `LocalIsolation` instead:

| variable | meaning | default |
|---|---|---|
| `JH_NIGHT_ISOLATION` | `local`: run the night under `LocalIsolation` (no sudo, no bubblewrap, no `jane` user) | unset: the production sandbox |
| `JANE_NIGHT_AGENT` | `builtin` (`night/agent.py`), `pi` (upstream pi), `scripted` (`night/scripted_agent.py`) or `phi` (production) | with `JH_NIGHT_ISOLATION=local`: `scripted` when `JANE_LLM_API=scripted`, else `builtin`; otherwise `phi` |
| `JH_DEMO_NIGHT_MIN` | cap the night's wall time at this many minutes (at least 1, never longer than the recipe's cap) | unset. Refused on a run dir named `lineage-N` |
| `JH_FLOOR_ROOT` | where night dirs are created | `<run dir>/night-floor` (local nights) |
| `JANE_NIGHT_MAX_TURNS` | `builtin`: model turns per night | 200 |
| `JANE_NIGHT_MAX_MIN` | `builtin`: wall minutes for the agent (the night's own cap always applies) | unset |
| `JANE_NIGHT_CONTEXT_CHARS` | `builtin`: older tool results are elided above this many characters of conversation | 600000 |
| `JANE_PI_BIN` | `pi`: the pi executable | `pi` on `PATH` |
| `JANE_PI_AGENT_DIR` | `pi`: pi's agent dir (`PI_CODING_AGENT_DIR`), where `models.json` is written | `<floor root>/pi-agent` |
| `JANE_LLM_CONTEXT` | `pi`: the model's context window written to `models.json` | 200000 |

`JANE_NIGHT_AGENT=builtin`, `pi` or `scripted` without `JH_NIGHT_ISOLATION=local` is refused.

**builtin.** A small loop: messages to the model, tool calls back, results in, until the model stops or a cap is hit.
The tools match production's `--tools read,bash,edit,write`. `read`, `write` and `edit` resolve every path inside the
workspace (symlinks included; a `/work/...` path, the sandbox's name for the workspace, maps to it). `bash` runs
`bash -c` with the workspace as its working directory, at most 600 s per command, with variables that look like
credentials removed from its environment. The agent prints phi-format JSON events (`message_end` with usage, `tool_execution_start/end`),
so `night.run.phi_usage` prices it like phi. A small or local model may not write a passing library; the night then
does not ship, which is a valid outcome.

**pi.** Install upstream pi yourself (Node 22+, `npm install -g @earendil-works/pi-coding-agent`, pinned). The night
writes `models.json` with one provider, `jane`, whose `apiKey` is `$<the variable that holds your key>` (pi reads the
variable when it calls; the key never lands in the file) or `none` for a local server, and runs
`pi -p --mode json --model jane/<model> --tools read,bash,edit,write --no-session --system-prompt <file> ...` with the
task prompt on stdin. `--thinking` is passed only when `JANE_LLM_EFFORT` is set.

**scripted.** No model, cost 0. It reads `shiftlogs/calls.jsonl`, finds the decision points the fast layer left to Jev
or Jane, and learns, per failure kind, the answer that worked (at least once and at least half the times it was given;
never `GIVE_UP`). It writes library `r{k+1}` as a subclass of `r{k}` whose `decide()` keeps `r{k}`'s confident answers
and otherwise answers a learned failure kind itself, plus `test_r{k+1}.py`, runs the tests, rehearses all orders
through the real `rehearse` client and writes `night-report.md`. Same shift logs, same bytes.

In a local night the shift logs name each row's frames relative to the workspace (`./shiftlogs/WO-1234`), since the
agent's working directory is the workspace; in the sandbox they stay under `/work`.

The night preflight goes through `floor.llm` whenever `JANE_LLM_API` is set or `JH_NIGHT_ISOLATION=local`, accepts a
cost of 0, and is skipped for a scripted night. A scripted night counts as having run when its turn is in the event
stream, even with zero tokens.

**LocalIsolation is not a sandbox.** The agent runs as you, with your files and your network. The path confinement
covers the agent's file tools only; its `bash` can read anything you can, so the Veil holds only as far as the agent
keeps to its workspace. Use it on a machine and account you are willing to hand to the model. Production nights use
the bubblewrap sandbox.

## Entry points

| what | how |
|---|---|
| the client | `from floor import llm` (or `import jhllm`); `llm.Client().ask(system, text, images)` or `.chat(system, messages, tools=[...])` |
| a connectivity check | `python3 -m floor.llm check`, or `jhllm.ping()` in code (raises unless the endpoint answers text) |
| a local night from code | `iso, drv = night.run.local_night(floor_root, lab)`, then `run_night(..., driver=drv, isolation=iso)` |
| a local night from a round | set `JH_NIGHT_ISOLATION=local` (and `JANE_NIGHT_AGENT`); `stage.round` does the rest |
| the built-in agent by hand | `python3 night/agent.py --system-prompt FILE --work DIR < task.md` |
| the scripted night by hand | `python3 night/scripted_agent.py --work DIR [--no-rehearse]` |
