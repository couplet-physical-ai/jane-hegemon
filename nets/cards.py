"""Render one per-net model card (Markdown) from a registry entry.

Used by ``docs/reference/factory/tools/build_nets.py`` (all cards) and by ``nets.train_skill --register`` (a new
net's card), so every card has the same sections in the same order.
"""
from nets._registry import STANDIN_BANNER

SECTIONS = ("Skill and evidence class", "Engine, embodiment and stage", "Architecture and exact parameter count",
            "Inputs, outputs and action interface", "Teacher", "Recipe and exact train command",
            "Data, samples and wall clock", "Checkpoint and weights sha256", "Judge card numbers",
            "Audit, frames and clean re-run", "Latency", "Known limits and failure modes",
            "Handoff and selection metadata", "Provenance")


def _fmt(v):
    if v is None:
        return "not recorded on disk"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return f"{v:g}"
    if isinstance(v, int):
        return f"{v:,}"
    return str(v)


def _code(v):
    return f"`{v}`" if v else "none"


def render(e):
    L = []
    w = L.append
    title = e.get("name") or e["net_id"]
    w(f"# Model card: `{e['net_id']}`")
    w("")
    w(f"{title}")
    w("")
    if e.get("debug_only"):
        w(f"> **{STANDIN_BANNER}.** {e.get('standin_label', '')} Never quote, caption or film this net as the "
          "lab arm.")
        w("")
    ev = e["evidence_class"]
    w(f"**Evidence class: `{ev}`.** {e.get('evidence_note', '')}")
    w("")
    w(f"Registry id `{e['id']}` · skill `{e['skill_id']}` · row class `{e['row_class']}` · claim status "
      f"**{e['claim_status']}** · registry status `{e['status']}` · eligible {_fmt(e['eligible'])} · debug only "
      f"{_fmt(e['debug_only'])} · in Jane's library {_fmt(e['in_jane_library'])}")
    w("")
    w(f"Skill overview: [{e['skill_card']}](../{e['skill_card'].split('/', 1)[1]}) · registry: "
      "[REGISTRY.md](../../REGISTRY.md) · pipeline: [PIPELINE.md](../../PIPELINE.md)")
    w("")

    w("## 1. Skill and evidence class")
    w(f"- **Skill:** `{e['skill_id']}`. {e.get('skill_summary', '')}")
    w(f"- **Evidence class:** `{ev}`. {e.get('evidence_note', '')}")
    w(f"- **Claim status:** {e['claim_status']}. {e.get('claim_note', '')}")
    if e.get("why_not_eligible"):
        w(f"- **Why not eligible:** {e['why_not_eligible']}")
    w("")

    w("## 2. Engine, embodiment and stage")
    w(f"- **Engine:** `{e['engine']}` ({e['target_engine']}), physics {_fmt(e.get('physics_hz'))} Hz; "
      f"{'tick' if e['kind'] == 'compiled_rust_reflex' else 'decision'} rate {_fmt(e['select']['rate_hz'])} Hz.")
    w(f"- **Embodiment:** `{e['embodiment_id']}`: {e['embodiment']}.")
    w(f"- **Stage / world:** {e.get('stage', 'not recorded')}")
    w("")

    a = e["arch"]
    w("## 3. Architecture and exact parameter count")
    w(f"- **Architecture:** {a['summary']}")
    if e["kind"] == "learned_mlp":
        w(f"- **Policy parameters (exact):** **{a['params']:,}** = {a['param_breakdown']}")
        w(f"- **File parameters:** {_fmt(a.get('file_params_total'))} (includes the value head "
          f"{_fmt(a.get('value_head_params_unused_at_runtime'))}, unused at run time, and log_std)")
        w(f"- **Activations:** {a['hidden_activation']} hidden, {a['output_activation']} output; weights "
          f"{a.get('dtype', 'float32')}; observation normalizer: {a.get('normalizer', 'not recorded')}")
    else:
        w("- **Parameter count:** not applicable: a compiled planner, no learned weights.")
        for o in a.get("objects", []):
            w(f"- **{o['role']}:** `{o['path']}` sha256 `{o['sha256']}`")
        if a.get("built_from"):
            w(f"- **Built from:** {a['built_from']}")
    w("")

    io = e["io"]
    w("## 4. Inputs, outputs and action interface")
    w(f"- **Inputs:** {io['inputs']}")
    w(f"- **Outputs:** {io['outputs']}")
    w(f"- **Action interface (controls layer):** {io['action_interface']}")
    w("")

    w("## 5. Teacher")
    w(e["teacher"])
    w("")

    r = e["recipe"]
    w("## 6. Recipe and exact train command")
    w(f"- **Algorithm:** {r['algo']}")
    w(f"- **Code commit:** {_fmt(r.get('commit'))}")
    w(f"- **Command provenance:** {r['command_provenance']}")
    w(f"- **Doc:** {r.get('doc') or 'none'}")
    w("")
    w("```")
    w(r["train_command"])
    w("```")
    w("")

    d = e["data"]
    w("## 7. Data, samples and wall clock")
    if e["kind"] != "learned_mlp":
        w("- Not applicable: a compiled reflex has no training data and no training run. Its numbers come from the "
          "judge cards in section 9.")
        w("")
        d = None
    if d is not None:
        w(f"- **Labelled teacher states (DAgger, cumulative):** {_fmt(d.get('samples'))}. Source: {d['samples_source']}")
        w(f"- **Recorded training wall clock:** {_fmt(d.get('train_wall_s'))}"
          f"{' s' if d.get('train_wall_s') is not None else ''}. Source: {d['wall_clock_source']}")
        w("")

    c = e["checkpoint"]
    w("## 8. Checkpoint and weights sha256")
    w(f"- **Path:** `{c['path']}`")
    w(f"- **sha256:** `{c['sha256']}`" + (f" ({c['bytes']:,} bytes)" if c.get("bytes") else ""))
    w("")

    j = e["judge"]
    w("## 9. Judge card numbers")
    w(j["headline"])
    w("")
    for card in j["cards"]:
        w(f"**{card['name']}**: `{card['path']}` (sha256 `{card['sha256']}`)")
        w("")
        w("| quantity | value |")
        w("|---|---|")
        for k, v in card["rows"]:
            w(f"| {k} | {_fmt(v)} |")
        w("")

    w("## 10. Audit, frames and clean re-run")
    w("| check | status | detail / source |")
    w("|---|---|---|")
    w(f"| contact and force audit | **{j['audit']['status']}** | {j['audit']['detail']} |")
    w(f"| frames looked at | **{j['frames']['status']}** | {j['frames']['detail']} |")
    w(f"| clean re-run | **{j['clean_repro']['status']}** | {j['clean_repro']['detail']} |")
    w("")

    lat = e["select"].get("latency_ms") or {}
    w("## 11. Latency")
    w(f"- p50 {_fmt(lat.get('p50'))} ms, p99 {_fmt(lat.get('p99'))} ms ({lat.get('source', 'no source')}).")
    if e.get("latency_note"):
        w(f"- {e['latency_note']}")
    w("")

    w("## 12. Known limits and failure modes")
    for x in e["limits"]:
        w(f"- {x}")
    w("")

    h = e["handoff"]
    w("## 13. Handoff and selection metadata")
    w(f"- **Library skill slot:** `{h['library_skill']}` (arm-paddle-and-library-plan.md 2.1)")
    w(f"- **Preconditions:** {h['preconditions']}")
    w(f"- **Exit conditions:** {h['exit_conditions']}")
    w(f"- **warm_start supported:** {_fmt(h['warm_start_supported'])}; blend default {h['blend_ms_default']} ms; "
      f"verified handoff pairs: {', '.join(h['verified_handoff_pairs']) or 'none'}")
    w(f"- **Handoff tests T-H1..T-H4 (240 Hz SkillMux, PhysX 960 Hz):** {h['handoff_tests']}")
    w(f"- **ABI v1 export:** {_fmt(h['abi_v1_export'])}")
    w(f"- **Jane selector compatible:** {_fmt(h['jane_selector_compatible'])}. {h['selector_note']}")
    w(f"- **Production selectable** (`nets.select` default): {_fmt(e['production_selectable'])}")
    w("")

    w("## 14. Provenance")
    for p in e.get("provenance", []):
        w(f"- {p}")
    w("- Every cited file with its sha256: [SOURCES.md](../../SOURCES.md).")
    w("")
    return "\n".join(L)
