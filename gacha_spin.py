#!/usr/bin/env python3
"""K-Gacha: spin all tickets of one tier and log every reward."""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kstack_bot as kb


def main():
    ap = argparse.ArgumentParser(description="Spin all K-Gacha tickets of a tier")
    ap.add_argument("--serial", default="94b4fa4a")
    ap.add_argument("--port", type=int, default=9222)
    ap.add_argument("--tier", default="epic", choices=["classic", "rare", "epic"])
    ap.add_argument("--max", type=int, default=100)
    args = ap.parse_args()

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

    def js(e):
        return cdp.eval_json(e)

    def ev(e):
        return cdp.eval(e).get("value")

    def state():
        return js("""
        JSON.stringify((function(){
          var g=window.__game;
          function count(key){
            var s=g.scene.getScene('GachaMain'); if(!s) return null;
            var b=s['_'+key+'Btn']; if(!b||!b._countText) return null;
            var m=/x(\\d+)/.exec(b._countText.text||'');
            return m?parseInt(m[1]):null;
          }
          return {gacha:g.scene.isActive('GachaMain'), result:g.scene.isActive('GachaResult'),
                  classic:count('classic'), rare:count('rare'), epic:count('epic')};
        })())
        """)

    st = state()
    assert st.get("gacha"), "not on K-Gacha screen"
    print(f"[*] start: classic={st['classic']} rare={st['rare']} epic={st['epic']}", flush=True)

    results = []
    for i in range(args.max):
        st = state()
        if not st.get(args.tier):
            print(f"[*] no {args.tier} tickets left", flush=True)
            break
        r = ev("(function(){var s=window.__game.scene.getScene('GachaMain');"
               "if(s._isSpinning) return 'busy'; s.handleSpin('%s'); return 'ok';})()" % args.tier)
        if r != "ok":
            time.sleep(2)
            continue
        res = None
        for _ in range(30):
            time.sleep(0.4)
            if state().get("result"):
                res = js("""
                JSON.stringify((function(){
                  var s=window.__game.scene.getScene('GachaResult');
                  return {name:s._name, type:s._type, dupCoins:s._convertKoins, tier:s._tier};
                })())
                """)
                break
        if not res:
            print(f"[!] spin {i+1}: no result scene", flush=True)
            break
        results.append(res)
        print(f"[+] spin {i+1}: {res['name']} (type={res['type']}, dupCoins={res['dupCoins']})", flush=True)
        ev("(function(){var s=window.__game.scene.getScene('GachaResult');"
           "if(s) s.handleQuit(); return 'closed';})()")
        time.sleep(0.6)

    print(json.dumps(results, ensure_ascii=False, indent=1), flush=True)


if __name__ == "__main__":
    main()
