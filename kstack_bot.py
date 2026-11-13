#!/usr/bin/env python3
"""
KFC K-Town「K-Arcade」第一个游戏 K-STACK 自动完美落子。

做的事情：
  1. 校验 adb 设备 + root + KFC 进程
  2. 通过 Frida 在 KFC 进程里开启 WebView 远程调试（UI 线程调用）
  3. adb forward + CDP 连接到 K-Town 的 WebView 页面
  4. 用 Runtime.queryObjects 在 V8 堆里定位 Phaser.Game 实例
  5. 注入 bot_inpage.js：每帧读取游戏内存状态（吊臂角速度/方块位置），
     预测落点，在落点与目标中心对齐的那一帧触发落子 → 全程 PERFECT
  6. 轮询分数，达到目标分后停手；--end 时正常结算并打印奖励

依赖：pip install frida-tools websocket-client
用法：
  python3 -m venv .venv && ./.venv/bin/pip install -r requirements.txt
  ./.venv/bin/python kstack_bot.py --serial 94b4fa4a --target-score 400 --end
前置：平板上打开 KFC App → K-Arcade → GAME 1 (K-STACK) 的 TAP TO PLAY 界面。

注意：每局消耗 1 个 Drumstick（结算界面才会提交分数/发奖励）。
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

import websocket

BOT_JS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot_inpage.js")


def sh(args, timeout=20):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def adb(serial, *args, timeout=20):
    return sh(["adb", "-s", serial, *args], timeout=timeout)


def need(ok, msg):
    if not ok:
        print(f"[x] {msg}")
        sys.exit(1)


class CDP:
    def __init__(self, url):
        self.ws = websocket.create_connection(url, timeout=20, suppress_origin=True)
        self.i = 0

    def cmd(self, method, params=None):
        self.i += 1
        self.ws.send(json.dumps({"id": self.i, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == self.i:
                return msg

    def eval(self, expr, by_value=True):
        r = self.cmd("Runtime.evaluate", {
            "expression": expr, "returnByValue": by_value,
            "awaitPromise": True, "userGesture": True,
        })
        res = r.get("result", {}).get("result", {})
        if "exceptionDetails" in r.get("result", {}):
            raise RuntimeError(json.dumps(r["result"]["exceptionDetails"])[:400])
        return res

    def eval_json(self, expr):
        return json.loads(self.eval(expr)["value"])

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


def ensure_frida_server(serial):
    out = adb(serial, "shell", "su -c 'ps -A | grep frida-server'").stdout
    if "frida-server" in out:
        return
    print("[*] frida-server 未运行，启动中 ...")
    adb(serial, "shell",
        "su -c 'nohup /data/local/tmp/frida-server >/dev/null 2>&1 &'")
    for _ in range(20):
        time.sleep(0.5)
        out = adb(serial, "shell", "su -c 'ps -A | grep frida-server'").stdout
        if "frida-server" in out:
            return
    need(False, "frida-server 启动失败（/data/local/tmp/frida-server 是否存在？）")


def enable_webview_debug(serial, pid):
    """用 frida CLI（自带 Java 桥）在 UI 线程打开 WebView 调试。"""
    frida_cli = os.path.join(os.path.dirname(sys.executable), "frida")
    if not os.path.exists(frida_cli):
        frida_cli = "frida"
    js = os.path.join(tempfile.gettempdir(), "kstack_enable_wv.js")
    with open(js, "w", encoding="utf-8") as f:
        f.write("""
        Java.perform(function () {
            Java.scheduleOnMainThread(function () {
                try {
                    Java.use('android.webkit.WebView').setWebContentsDebuggingEnabled(true);
                    console.log('[+] enabled OK');
                } catch (e) { console.log('[-] ' + e); }
            });
        });
        setInterval(function () {}, 1000);
        """)
    proc = subprocess.Popen(
        [frida_cli, "-D", serial, "-p", str(pid), "-l", js],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True)
    time.sleep(3)
    proc.terminate()
    try:
        text, _ = proc.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        text, _ = proc.communicate()
    if "enabled OK" not in text:
        print("[!] frida 输出:", text.strip()[-300:])
    return "enabled OK" in text


def wait_socket(serial, pid, timeout=10):
    name = f"webview_devtools_remote_{pid}"
    for _ in range(timeout * 4):
        out = adb(serial, "shell", "su -c 'cat /proc/net/unix'").stdout
        if name in out:
            return name
        time.sleep(0.25)
    return None


def find_page(port, timeout=10):
    for _ in range(timeout * 4):
        try:
            pages = json.loads(urllib.request.urlopen(
                f"http://127.0.0.1:{port}/json", timeout=3).read())
            for p in pages:
                if "ktown.superapp.my" in p.get("url", ""):
                    return p
        except Exception:
            pass
        time.sleep(0.25)
    return None


def find_game_instance(cdp):
    """把 Phaser.Game 实例挂到 window.__game（堆对象查询）。"""
    r = cdp.eval("(window.__game && window.__game.scene) ? 'have' : 'no'")
    if r.get("value") == "have":
        return True
    proto = cdp.eval("Phaser.Game.prototype", by_value=False)
    if "objectId" not in proto:
        return False
    arr = cdp.cmd("Runtime.queryObjects", {"prototypeObjectId": proto["objectId"]})
    arr_id = arr.get("result", {}).get("objects", {}).get("objectId")
    if not arr_id:
        return False
    cdp.cmd("Runtime.callFunctionOn", {
        "objectId": arr_id,
        "functionDeclaration":
            "function(){ if(!this.length) return 0; window.__game=this[0]; return this.length; }",
        "returnByValue": True,
    })
    r = cdp.eval("(window.__game && window.__game.scene) ? 'have' : 'no'")
    return r.get("value") == "have"


def scene_keys(cdp):
    return cdp.eval_json(
        "JSON.stringify(window.__game.scene.scenes.map(s=>s.sys.settings.key))")


def arm_miss(cdp):
    """停止完美落子，故意在远离塔的位置落一块，触发正常 Game Over 结算。"""
    return cdp.eval("""
    (function () {
      if (window.__kstackBot) window.__kstackBot.stop();
      var s = window.__game.scene.getScene('TowerStackMain');
      var done = false;
      var tick = function () {
        if (done || s._gameover) return;
        var b = s._activeBlock; if (!b) return;
        var L = s._blockList; if (L.length < 2) return;
        var t = L[L.length - 2];
        var err = b.body.position.x - t.body.position.x;
        if (Math.abs(err) > 250) {
          done = true; s.events.off('postupdate', tick);
          s.input.emit('pointerdown');
        }
      };
      s.events.on('postupdate', tick);
      return 'armed';
    })()
    """)["value"]


def gameover_texts(cdp):
    return cdp.eval_json("""
    JSON.stringify((function () {
      var sc = window.__game.scene.getScene('TowerStackGameOverUI');
      if (!sc) return [];
      var out = [];
      (function walk(list) {
        list.forEach(function (o) {
          if (typeof o.text === 'string' && o.text.length < 30) out.push(o.text);
          if (o.list) walk(o.list);
        });
      })(sc.children.list);
      return out;
    })())
    """)


def main():
    ap = argparse.ArgumentParser(description="K-STACK perfect-play bot")
    ap.add_argument("--serial", default="94b4fa4a", help="adb 设备序列号（平板）")
    ap.add_argument("--port", type=int, default=9222, help="本地 CDP 端口")
    ap.add_argument("--target-score", type=int, default=400,
                    help="达到该显示分数后停手（>400 为最高档 Epic 券）")
    ap.add_argument("--end", action="store_true",
                    help="达到目标分后故意打空、结算并打印奖励")
    ap.add_argument("--bot-js", default=BOT_JS, help="页面内 bot 脚本路径")
    args = ap.parse_args()

    out = sh(["adb", "devices"])
    need(args.serial in out.stdout, f"找不到设备 {args.serial}（adb devices）")
    need("uid=0" in adb(args.serial, "shell", "su -c id").stdout, "平板没有 root")

    pid = adb(args.serial, "shell", "pidof com.kfc.malaysia").stdout.strip()
    need(pid.isdigit(), "KFC 进程未运行：请先打开 KFC App 并进入 K-Arcade → GAME 1")

    ensure_frida_server(args.serial)
    if not enable_webview_debug(args.serial, int(pid)):
        print("[!] WebView 调试开关调用未确认，尝试继续 ...")
    sock = wait_socket(args.serial, int(pid))
    need(sock, "没有出现 webview_devtools_remote socket")

    adb(args.serial, "forward", f"tcp:{args.port}", f"localabstract:{sock}")
    page = find_page(args.port)
    need(page, "CDP 页面未找到（WebView 未加载 ktown.superapp.my）")

    cdp = CDP(page["webSocketDebuggerUrl"])
    try:
        need(find_game_instance(cdp), "页面里找不到 Phaser.Game 实例")
        keys = scene_keys(cdp)
        need("TowerStackMain" in keys,
             "当前不在 K-STACK：请打开 K-Arcade → GAME 1 (K-STACK) 的 TAP TO PLAY 界面")

        st = cdp.eval_json("JSON.stringify(window.__game.scene.getScene('TowerStackMain')._gameover)")
        need(not st, "游戏已结束：请点 Replay 进入新一局后再运行")

        bot = open(args.bot_js, encoding="utf-8").read()
        print("[*] 注入 bot ...")
        r = cdp.eval(bot)
        print("[*] bot:", r.get("value"))

        last = None
        while True:
            time.sleep(1)
            s = cdp.eval_json("JSON.stringify(window.__kstackBot.status())")
            line = (f"score={s['score']} floor={s['stacks']} mult=x{s['multiplier']} "
                    f"drops={s['drops']} perfect_chain={s['perfectCount']}")
            if line != last:
                print("   ", line)
                last = line
            if s["gameover"]:
                print("[!] 意外 game over")
                break
            if s["score"] >= args.target_score:
                print(f"[+] 达到目标分 {s['score']}，停止落子")
                cdp.eval("window.__kstackBot.stop(); 'stopped'")
                break

        if args.end:
            print("[*] 触发结算 ...")
            arm_miss(cdp)
            for _ in range(40):
                time.sleep(0.5)
                go = cdp.eval_json(
                    "JSON.stringify(window.__game.scene.getScene('TowerStackMain')._gameover)")
                if go:
                    break
            time.sleep(1.5)
            texts = gameover_texts(cdp)
            print("[+] 结算界面文本:", json.dumps(texts, ensure_ascii=False))
            print("    顺序：SCORE / 数字 / FLOOR / 层数 / MAX COMBO / xN / REWARDS / "
                  "经典券 / 稀有券 / Epic券 / Koin")
        print("[*] 完成。")
    finally:
        cdp.close()
        adb(args.serial, "forward", "--remove", f"tcp:{args.port}")


if __name__ == "__main__":
    main()
