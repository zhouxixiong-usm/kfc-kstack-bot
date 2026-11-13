#!/usr/bin/env python3
"""K-STACK batch runner: play N perfect runs, end each, claim rewards.

Starts on the K-STACK TAP TO PLAY screen (or its Results screen). Each run is
played by bot_inpage.js until the target score, then finished with a deliberate
miss so the score is submitted, and the next run starts via Replay.
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kstack_bot as kb


def main():
    ap = argparse.ArgumentParser(description="K-STACK perfect-run batch")
    ap.add_argument("--serial", default="94b4fa4a")
    ap.add_argument("--port", type=int, default=9222)
    ap.add_argument("--runs", type=int, default=10)
    ap.add_argument("--target", type=int, default=500, help="stop a run at this score")
    args = ap.parse_args()

    bot = open(kb.BOT_JS, encoding="utf-8").read()
    pid = kb.adb(args.serial, "shell", "pidof com.kfc.malaysia").stdout.strip()
    assert pid.isdigit(), "KFC not running"
    sock = kb.wait_socket(args.serial, int(pid), timeout=3)
    if not sock:
        kb.enable_webview_debug(args.serial, int(pid))
        sock = kb.wait_socket(args.serial, int(pid))
    assert sock, "no devtools socket"
    kb.adb(args.serial, "forward", f"tcp:{args.port}", f"localabstract:{sock}")
    page = kb.find_page(args.port)
    assert page, "no ktown page"
    cdp = kb.CDP(page["webSocketDebuggerUrl"])
    assert kb.find_game_instance(cdp), "no Phaser.Game"

    def ev(e):
        return cdp.eval(e).get("value")

    def js(e):
        return cdp.eval_json(e)

    def scene_state():
        return js("""
        JSON.stringify((function(){
          var s=window.__game.scene.getScene('TowerStackMain');
          if(!s) return {exists:false};
          return {exists:true, gameover:s._gameover, active:!!s._activeBlock};
        })())
        """)

    def status():
        return js("JSON.stringify(window.__kstackBot.status())")

    def wait_ready(timeout=15):
        for _ in range(timeout * 4):
            st = scene_state()
            if st["exists"] and not st["gameover"] and st["active"]:
                return st
            time.sleep(0.25)
        return None

    assert scene_state()["exists"], "K-STACK not loaded: open K-Arcade -> GAME 1"

    results = []
    for run in range(1, args.runs + 1):
        st = scene_state()
        if st["exists"] and st["gameover"]:
            r = ev("(function(){var sc=window.__game.scene.getScene('TowerStackGameOverUI');"
                   "if(sc&&sc._restart){sc._restart();return 'ok';}return 'no';})()")
            assert r == "ok", f"restart failed: {r}"
            time.sleep(1)
        assert wait_ready(), f"scene not ready at run {run}"

        print(f"[*] run {run}: inject bot, target {args.target}", flush=True)
        cdp.eval(bot)
        while True:
            time.sleep(0.7)
            if js("JSON.stringify(window.__game.scene.isActive('TowerStackNoEnergyDialog'))"):
                print(f"[!] run {run}: no drumsticks left", flush=True)
                return results
            s = status()
            if s["gameover"]:
                break
            if s["score"] >= args.target:
                break

        s = status()
        print(f"[+] run {run}: stop at score={s['score']} floor={s['stacks']} combo=x{s['highestCombo']}", flush=True)
        cdp.eval("window.__kstackBot.stop();'stopped'")
        kb.arm_miss(cdp)
        for _ in range(40):
            time.sleep(0.5)
            if js("JSON.stringify(window.__game.scene.getScene('TowerStackMain')._gameover)"):
                break
        texts = []
        for _ in range(16):
            time.sleep(0.5)
            texts = kb.gameover_texts(cdp)
            tail = texts[-4:] if len(texts) >= 4 else []
            if any(t not in ("0", "") for t in tail):
                break
        print(f"[+] run {run}: results -> {json.dumps(texts, ensure_ascii=False)}", flush=True)
        results.append({"run": run, "score": s["score"], "floor": s["stacks"],
                        "combo": s["highestCombo"], "texts": texts})

    print(json.dumps(results, ensure_ascii=False, indent=1), flush=True)


if __name__ == "__main__":
    main()
