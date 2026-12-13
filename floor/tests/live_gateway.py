"""LIVE check (not in CI, costs a few cents): one real veiled Jane realtime request through the Exowatt gateway.

    cd <repo> && JH_GATEWAY_KEY="$(timeout 20 phi auth token | tail -1)" \\
        timeout 180 /data/robo-novel/venv/bin/python floor/tests/live_gateway.py [--moment decide|accept] [--n 1]

Builds the same decision state the hook builds (veiled, linted), attaches three camera frames (a P4a bench render from
physical-ai-lab, read only, passed through the hard-profile sensing faults), calls Opus 5.5 at effort high and prints
the typed reply, the wall latency, the cost and which effort parameter the gateway took. The key is read from the
environment only and never printed.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from floor import faults as F  # noqa: E402
from floor import realtime as R  # noqa: E402
from floor.tests.fakes import ACCEPT_TEXT, HARD, TASK_TEXT  # noqa: E402

IMG = Path(os.path.expanduser("~/src/physical-ai-lab/learning/eden/media/p4a_nyx_pathtraced_top_hero.png"))


def frames(path: Path) -> dict:
    import numpy as np
    from PIL import Image

    im = np.asarray(Image.open(path).convert("RGB"))
    h, w = im.shape[:2]
    left, right = im[:, : w // 2], im[:, w // 2:]
    raw = {"top": left, "wrist_l": right, "wrist_r": right[:, ::-1]}
    f = F.Faults("live/check", 1, HARD)
    return {c: f.frame(c, rgb, 1.0) for c, rgb in raw.items()}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--moment", choices=("decide", "accept"), default="decide")
    ap.add_argument("--n", type=int, default=1)
    ap.add_argument("--image", default=str(IMG))
    a = ap.parse_args()
    if not os.environ.get(R.KEY_ENV):
        print(f"set {R.KEY_ENV} in the environment (never on the command line)", file=sys.stderr)
        return 2
    rt = R.Realtime(R.load_settings())
    if rt.system is None:
        print(f"notes: {rt.system_error}", file=sys.stderr)
        return 2
    imgs = R.encode_images(frames(Path(a.image)), int(rt.s["image_side"]), int(rt.s["max_images"]))
    sensors = {"left_gripper_opening_mm": 31.4, "left_gripper_effort": 0.04, "left_gripper_closed_on_object": False,
               "left_arm_moving": False, "right_gripper_opening_mm": 80.2, "right_gripper_effort": 0.0,
               "right_gripper_closed_on_object": False, "right_arm_moving": False}
    if a.moment == "decide":
        text = R.decide_message(
            work_order=R.work_order_id("live-check"), task="P4a", task_text=TASK_TEXT["P4a"], elapsed_s=74.0,
            stage="lift: ball to the boat", failure="nothing between the fingers after the lift",
            history=R.history_rows([{"n": 1, "success": False, "reason": "grasp missed",
                                     "jev_next": {"action": "RETRY_STAGE", "src": "l2"}}]),
            sensors=sensors, reason="give_up", cams=[c for c, _ in imgs],
            jev={"ok": True, "action": "GIVE_UP", "p": 0.74, "probs": {"GIVE_UP": 0.74, "REGRASP": 0.18,
                                                                       "RETRY_STAGE": 0.08}, "hand": 0.03})
        allowed = R.DECIDE_ACTIONS
    else:
        text = R.accept_message(
            work_order=R.work_order_id("live-check"), task="P4a", task_text=TASK_TEXT["P4a"], elapsed_s=41.0,
            stage="pick: close on the ball", check="ball 5.1 mm off the aim after one side-step",
            question=ACCEPT_TEXT["ball"], sensors=sensors, jev={"action": "GO_ON", "p": 0.52},
            cams=[c for c, _ in imgs])
        allowed = R.ACCEPT_ACTIONS
    for i in range(a.n):
        r = rt.ask(text, imgs, allowed, moment=a.moment)
        print(json.dumps({"moment": a.moment, "ok": r.get("ok"), "action": r.get("action"), "why": r.get("why"),
                          "parsed": r.get("parsed"), "latency_ms": round(float(r.get("latency_ms") or 0), 1),
                          "usd": r.get("usd"), "usd_source": r.get("usd_source"), "usage": r.get("usage"),
                          "model": r.get("model"), "effort_param": r.get("effort_param"), "error": r.get("error"),
                          "skipped": r.get("skipped"), "images": [c for c, _ in imgs],
                          "image_kb": [round(len(u) * 3 / 4 / 1024, 1) for _, u in imgs],
                          "prompt_chars": len(text), "system_chars": len(rt.system)}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
