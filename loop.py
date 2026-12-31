#!/usr/bin/env python3
"""K-Town 循环：打局 → 抽券 → 买体力 → 再打局。

每个环节都用游戏自己的场景方法驱动（CDP 里 emit pointerdown / 调 handler），
只在必须走原生触摸的地方用 adb input tap，并且每步都回读场景核对。

用法：
  python loop.py --serial 3B663W005T800000 --cycles 3
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kstack_bot as kb

# 页面刷新后 window.__game 不存在时，沿 React Fiber 树找 Phaser 实例
FIBER_SCAN_JS = """(function(){
  var cv=document.querySelector('canvas');
  var el=cv, fiberKey=null;
  while(el && !fiberKey){
    for(var k in el){ if(k.indexOf('__reactFiber')===0){ fiberKey=k; break; } }
    el=el.parentElement;
  }
  if(!fiberKey) return 'no fiber';
  var root=el[fiberKey];
  while(root.return) root=root.return;
  var found=null, nodes=0;
  function isGame(o){ return o && typeof o==='object' && o.scene && o.scene.getScenes && o.config; }
  function scanObj(o, depth){
    if(found || !o || depth>3 || typeof o!=='object') return;
    if(isGame(o)) { found=o; return; }
    if(o.current) scanObj(o.current, depth+1);
    if(o.memoizedState && typeof o.memoizedState==='object') scanObj(o.memoizedState, depth+1);
  }
  function walkFiber(f, depth){
    if(found || !f || depth>80 || nodes>5000) return;
    nodes++;
    scanObj(f.memoizedProps, 0);
    scanObj(f.stateNode, 0);
    var h=f.memoizedState;
    while(h && !found){ scanObj(h.memoizedState, 0); h=h.next; }
    walkFiber(f.child, depth+1);
    walkFiber(f.sibling, depth+1);
  }
  walkFiber(root, 0);
  if(!found) return 'not found, scanned '+nodes;
  window.__game=found;
  return 'ok scenes='+JSON.stringify(found.scene.getScenes(true).map(function(s){return s.scene.key}));
})()"""

# K-Shop 体力档位：(场景字段名, K 币价格, 个数)
ENERGY_SKUS = [
    ("_energyS", 300, 2),
    ("_energyM", 450, 3),
    ("_energyL", 700, 5),
    ("_energyXL", 2000, 15),
]


class Loop:
    def __init__(self, serial, port=9222):
        self.serial = serial
        self.port = port
        pid = kb.adb(serial, "shell", "pidof com.kfc.malaysia").stdout.strip()
        assert pid.isdigit(), "KFC 没在跑"
        sock = kb.wait_socket(serial, int(pid), timeout=5)
        assert sock, "没有 webview devtools socket（hook 模块负责打开它）"
        kb.adb(serial, "forward", f"tcp:{port}", f"localabstract:{sock}")
        page = kb.find_page(port)
        assert page, "没找到 ktown 页面"
        self.cdp = kb.CDP(page["webSocketDebuggerUrl"])
        self.ensure_game()
        assert kb.find_game_instance(self.cdp), "页面里没有 Phaser.Game"

    def ensure_game(self):
        """页面不暴露 window.__game 时，沿 React Fiber 树把 Phaser 实例找出来挂上。"""
        if self.ev("typeof window.__game") == "object":
            return
        res = self.ev(FIBER_SCAN_JS)
        print(f"  [__game] 页面没暴露实例，Fiber 扫描：{res}", flush=True)

    # ---------------------------------------------------------------- 基础
    def ev(self, expr):
        return self.cdp.eval(expr).get("value")

    def js(self, expr):
        return self.cdp.eval_json(expr)

    def active(self):
        return self.js("JSON.stringify(window.__game.scene.getScenes(true).map(function(s){return s.scene.key}))")

    def tap(self, x, y):
        kb.adb(self.serial, "shell", "input tap", str(int(x)), str(int(y)))

    def wait_scene(self, key, timeout=10, want=True):
        for _ in range(timeout * 4):
            if (key in self.active()) == want:
                return True
            time.sleep(0.25)
        return False

    def click_text(self, scene_key, text, container="_controlsContainer"):
        """在场景里找到写着 text 的对象并点它（含嵌套容器）。"""
        root = ("sc.%s.list" % container) if container else "(sc.children?sc.children.list:null)"
        return self.ev("""
        (function(){
          var sc=window.__game.scene.getScene('%s');
          if(!sc) return 'no scene';
          var root = %s;
          var hit=null;
          (function walk(l){ (l||[]).forEach(function(x){
            if(!hit && x.text && String(x.text).indexOf('%s')>=0) hit=x;
            if(!hit && x.list) walk(x.list);
          });})(root);
          if(!hit) return 'not found';
          hit.emit('pointerdown',{x:hit.x,y:hit.y});
          hit.emit('pointerup',{x:hit.x,y:hit.y});
          return 'clicked';
        })()""" % (scene_key, root, text))

    def tap_text(self, scene_key, text):
        """用 CDP 真实触摸点场景里写着 text 的对象（弹窗按钮用，emit 事件对它们无效）。"""
        raw = self.ev("""JSON.stringify((function(){
          var sc=window.__game.scene.getScene('%s');
          if(!sc) return null;
          var hit=null;
          (function walk(l){ (l||[]).forEach(function(x){
            if(!hit && x.text && String(x.text).indexOf('%s')>=0) hit=x;
            if(!hit && x.list) walk(x.list);
          });})(sc.children.list);
          if(!hit) return null;
          var m=hit.getWorldTransformMatrix();
          var cv=window.__game.scale.canvas, r=cv.getBoundingClientRect(), cfg=window.__game.config;
          return {px:r.left+m.tx*(r.width/cfg.width), py:r.top+m.ty*(r.height/cfg.height)};
        })())""" % (scene_key, text))
        d = json.loads(raw) if isinstance(raw, str) else raw
        if not d:
            return False
        self.cdp.cmd("Input.dispatchTouchEvent",
                     {"type": "touchStart", "touchPoints": [{"x": d["px"], "y": d["py"]}]})
        time.sleep(0.15)
        self.cdp.cmd("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        return True

    def read_counters(self):
        return self.js("""
        JSON.stringify((function(){
          var ru=window.__game.scene.getScene('ResourceUI'), out={};
          if(!ru) return out;
          ['_energyCounter','_ticketsCounter'].forEach(function(k){
            var o=ru[k]; if(!o) return;
            var t=[]; (function w(l){(l||[]).forEach(function(x){ if(x.text) t.push(x.text); if(x.list) w(x.list); });})(o.list||[]);
            out[k]=t.join('');
          });
          return out;
        })())""")

    # ---------------------------------------------------------------- 导航
    def to_overworld(self):
        """从任意 K-Town 子场景退回主街。"""
        for _ in range(10):
            act = set(self.active())
            if "Overworld" in act and "MainMenuUI" not in act:
                return True
            if "MainMenuUI" in act:
                self.ev("(function(){var sc=window.__game.scene.getScene('MainMenuUI');"
                        "if(sc&&sc.handleBack){sc.handleBack();return 1;}return 0;})()")
                time.sleep(1.2)
                continue
            if "TowerStackNoEnergyDialog" in act:
                # 体力耗尽弹窗：回主街，体力交给后面的 K-Shop 环节买
                self.tap_text("TowerStackNoEnergyDialog", "Back To Home")
                time.sleep(1.5)
            if "TowerStackExitDialog" in act:
                # 中途退出确认：放弃本局回主街
                self.tap_text("TowerStackExitDialog", "Leave Game")
                time.sleep(1.5)
            if "TowerStackGameOverUI" in act:
                # Results：先点 Replay 回到 TAP TO PLAY，再走退出箭头
                self.tap(636, 2044)
                time.sleep(2)
            if "GachaMain" in act:
                self.ev("(function(){var sc=window.__game.scene.getScene('GachaMenuUI');if(sc)sc.handleBackClick();return 1;})()")
                time.sleep(1.5)
            if "KShopMain" in act:
                self.ev("(function(){var sc=window.__game.scene.getScene('KShopMenuUI');"
                        "if(sc&&sc.handleBackClick){sc.handleBackClick();return 1;}return 0;})()")
                time.sleep(1.5)
            if "KArcadeMain" in act:
                self.ev("(function(){var sc=window.__game.scene.getScene('KArcadeMenuUI');"
                        "if(sc&&sc.handleBackClick){sc.handleBackClick();return 1;}return 0;})()")
                time.sleep(1.5)
            if any(k in act for k in ("TowerStackMain", "TowerStackPlayUI")):
                # 游戏内：左上角返回箭头
                self.tap(70, 350)
                time.sleep(1.5)
        return "Overworld" in set(self.active())

    def open_menu_item(self, text):
        self.ev("(function(){var sc=window.__game.scene.getScene('OverworldUI');"
                "if(sc) sc.handleMenuClick(); return 1;})()")
        if not self.wait_scene("MainMenuUI", 6):
            return False
        time.sleep(0.8)
        return self.click_text("MainMenuUI", text) == "clicked"

    # ---------------------------------------------------------------- 抽券
    def spin_all(self, tier="epic", cap=200):
        """把该档券抽完，返回每条奖励。"""
        got = []
        for i in range(cap):
            if not self.wait_scene("GachaMain", 6):
                break
            if self.ev("(function(){var sc=window.__game.scene.getScene('GachaHelpPopup');"
                       "if(!sc) return 'none'; return 'open';})()") == "open":
                for _ in range(12):
                    if self.ev("(function(){var g=window.__game;"
                               "if(!g.scene.isActive('GachaHelpPopup')) return 'closed';"
                               "g.scene.getScene('GachaHelpPopup').handleNext(); return 'next';})()") == "closed":
                        break
                    time.sleep(0.6)
            left = self.ev("(function(){var sc=window.__game.scene.getScene('GachaMain');"
                           "var b=sc&&sc._%sBtn; if(!b||!b._countText) return 0;"
                           "var m=/x(\\d+)/.exec(b._countText.text||'');"
                           "return m?parseInt(m[1]):0;})()" % tier)
            if not left:
                break
            r = self.ev("(function(){var sc=window.__game.scene.getScene('GachaMain');"
                        "if(sc._isSpinning) return 'busy'; sc.handleSpin('%s'); return 'ok';})()" % tier)
            if r != "ok":
                time.sleep(1.0)
                continue
            res = None
            for _ in range(40):
                time.sleep(0.4)
                if self.ev("(function(){return window.__game.scene.isActive('GachaResult')?1:0;})()"):
                    res = self.js("""JSON.stringify((function(){
                      var s=window.__game.scene.getScene('GachaResult');
                      return {name:s._name, type:s._type, dupCoins:s._convertKoins};
                    })())""")
                    break
            if not res:
                break
            got.append(res)
            print(f"    [抽奖] {res['name']} (type={res['type']})", flush=True)
            self.ev("(function(){var s=window.__game.scene.getScene('GachaResult');"
                    "if(s) s.handleQuit(); return 1;})()")
            time.sleep(0.6)
        return got

    def koins(self):
        """读右上角 K 币余额（ResourceUI 的第一个数字）。"""
        raw = self.ev("""JSON.stringify((function(){
          var ru=window.__game.scene.getScene('ResourceUI');
          if(!ru) return null;
          var t=[];
          (function w(l){(l||[]).forEach(function(x){
            if(x.text) t.push(String(x.text));
            if(x.list) w(x.list);});})(ru.children?ru.children.list:null);
          for(var i=0;i<t.length;i++){ if(/^\d+$/.test(t[i])) return parseInt(t[i]); }
          return null;
        })())""")
        try:
            v = json.loads(raw) if isinstance(raw, str) else raw
            return int(v) if v is not None else None
        except Exception:
            return None

    # ---------------------------------------------------------------- 买体力
    def shop_skus(self):
        return self.js("""
        JSON.stringify((function(){
          var sc=window.__game.scene.getScene('KShopMain');
          if(!sc) return null;
          var out=[];
          ['_energyS','_energyM','_energyL','_energyXL'].forEach(function(k){
            var o=sc._energyList&&sc._energyList[k];
            if(!o) return;
            var t=[]; (function w(l){(l||[]).forEach(function(x){ if(x.text) t.push(x.text); if(x.list) w(x.list); });})(o.list||[]);
            out.push({key:k, txts:t});
          });
          return out;
        })())""")

    def find_by_text(self, needle, click=True):
        """在活着的场景里找包含 needle 的字，点它（或它最近的可点祖先）。"""
        return self.ev("""
        (function(){
          var g=window.__game, tried=null;
          var keys=g.scene.getScenes(true).map(function(s){return s.scene.key;});
          for (var i=0;i<keys.length;i++){
            var sc=g.scene.getScene(keys[i]); if(!sc) continue;
            var stack=[];
            var hit=null;
            (function walk(l){
              (l||[]).forEach(function(x){
                if(hit) return;
                if(x.text && String(x.text).indexOf('%s')>=0) hit=x;
                if(!hit && x.list){ stack.push(x); walk(x.list); stack.pop(); }
              });
            })(sc.children?sc.children.list:null);
            if(!hit) continue;
            if(hit.input && hit.input.enabled){ hit.emit('pointerdown',{x:hit.x,y:hit.y}); hit.emit('pointerup',{x:hit.x,y:hit.y}); return 'text'; }
            for (var j=stack.length-1;j>=0;j--){
              if(stack[j].input && stack[j].input.enabled){
                stack[j].emit('pointerdown',{x:stack[j].x,y:stack[j].y});
                stack[j].emit('pointerup',{x:stack[j].x,y:stack[j].y});
                return 'parent';
              }
            }
            tried='found but not clickable:'+keys[i];
          }
          return tried || 'not found';
        })()""" % needle)

    def buy_energy(self):
        """买一档体力：滚到卡片 → 点开 → 点 BUY → 关成功弹窗。买成一档就停。"""
        bal = self.koins()
        print(f"  [买体力] 现有 {bal} K 币", flush=True)
        for key, price, cnt in reversed(ENERGY_SKUS):
            if bal is not None and price > bal:
                continue
            print(f"  [买体力] 试 {key} {price} K 币 → {cnt} 个", flush=True)
            raw = self.ev("""JSON.stringify((function(){
              var sc=window.__game.scene.getScene('KShopMain');
              var o=sc._energyList['%s']; if(!o) return {err:'no sku'};
              var cam=sc.cameras.main, b=o.getBounds();
              cam.scrollY = Math.round(b.y + b.height/2 - 960);
              b=o.getBounds();
              return {cx:Math.round(b.x+b.width/2),
                      cy:Math.round(b.y-cam.scrollY+b.height/2)};
            })())""" % key)
            d = json.loads(raw) if isinstance(raw, str) else raw
            if d.get("err"):
                print(f"    [!] {d['err']}")
                continue
            # 游戏 1080x1920 → 屏幕 1271x2261，画布从 y=44 起
            sx = d["cx"] * 1271 / 1080
            sy = 44 + d["cy"] * 2261 / 1920
            self.tap(sx, sy)
            if not self.wait_scene("PurchaseItem", 6):
                act = self.active()
                if "NoKoins" in act:
                    # 钱不够：调它自己的回调退出（等于点 Play Now）
                    self.ev("(function(){var sc=window.__game.scene.getScene('PurchaseItemNoKoins');"
                            "if(sc&&sc._onConfirm) sc._onConfirm(); return 1;})()")
                    time.sleep(2.5)
                    print("    余额不足，降档", flush=True)
                    self.to_overworld()
                    if not self.open_menu_item("K-Shop"):
                        return False
                    self.wait_scene("KShopMain", 10)
                    time.sleep(1)
                else:
                    print(f"    [!] 没弹出购买确认（{act}）")
                continue
            time.sleep(1.2)
            # BUY 按钮在弹窗底部，用场景里可点区域换算位置
            rawb = self.ev("""JSON.stringify((function(){
              var sc=window.__game.scene.getScene('PurchaseItem');
              var cam=sc.cameras.main, best=null;
              (function walk(l){(l||[]).forEach(function(x){
                if(x.type==='Rectangle' && x.input && x.input.enabled){
                  var b=x.getBounds(); best={x:b.x+b.width/2, y:b.y-cam.scrollY+b.height/2, h:b.height};
                }
                if(x.list) walk(x.list);});})(sc.children.list);
              return best||{};
            })())""")
            btn = json.loads(rawb) if isinstance(rawb, str) else rawb
            if btn:
                # BUY 靠弹窗底部，取可点区域下沿往上一点
                gy = btn["y"] + btn["h"] * 0.32
                gx = btn["x"]
            else:
                gx, gy = 540, 1664
            self.tap(gx * 1271 / 1080, 44 + gy * 2261 / 1920)
            time.sleep(3)
            if self.ev("(function(){return window.__game.scene.isActive('PurchaseEnergySuccess')?1:0;})()"):
                self.ev("(function(){var sc=window.__game.scene.getScene('PurchaseEnergySuccess');"
                        "if(sc&&sc._onConfirm) sc._onConfirm(); return 1;})()")
                time.sleep(2)
                print(f"    [成功] 体力 {self.read_counters().get('_energyCounter')}", flush=True)
                return True
            # 失败：可能余额不足，关弹窗换下一档
            self.ev("(function(){var sc=window.__game.scene.getScene('PurchaseItem');"
                    "if(sc&&sc.handlePurchaseFail) sc.handlePurchaseFail(); return 1;})()")
            self.tap(1140, 580)
            time.sleep(1.5)
            print("    没确认，换下一档")
        return False

    # ---------------------------------------------------------------- 打局
    def tap_scene_object(self, scene_key, expr):
        """expr 是 JS 表达式，返回 {x,y}（游戏屏幕坐标），换算后点击。"""
        try:
            raw = self.ev("""JSON.stringify((function(){
              var sc=window.__game.scene.getScene('%s');
              if(!sc) return {err:'no scene'};
              var cam=sc.cameras.main;
              var o=%s;
              if(!o) return {err:'no object'};
              var b=o.getBounds?o.getBounds():{x:o.x,y:o.y,width:0,height:0};
              return {x:b.x+b.width/2, y:b.y-cam.scrollY+b.height/2};
            })())""" % (scene_key, expr))
            d = json.loads(raw) if isinstance(raw, str) else raw
        except Exception as e:
            print(f"    [!] 位置读取失败：{e}")
            return False
        if d.get("err"):
            print(f"    [!] {d['err']}")
            return False
        self.tap(d["x"] * 1271 / 1080, 44 + d["y"] * 2261 / 1920)
        return True

    def to_kstack(self):
        """从主街走到 K-STACK 的 TAP TO PLAY。"""
        act = set(self.active())
        if "TowerStack" in act and "TowerStackPlayUI" in act:
            return True
        if "TowerStackGameOverUI" in act:
            self.tap(636, 2044)  # Replay
            time.sleep(2)
            if "TowerStackPlayUI" in set(self.active()):
                return True
        if not self.to_overworld():
            return False
        time.sleep(1)
        # 主街点 K-Arcade（位置随相机滚动变化，每次现读）
        if not self.tap_scene_object("Overworld", "sc._karcade"):
            return False
        if not self.wait_scene("KArcadeMain", 8):
            print(f"    [!] 没进 K-Arcade，当前 {self.active()}")
            return False
        time.sleep(1.5)
        # K-Arcade 点 GAME 1 (K-STACK)
        if not self.tap_scene_object("KArcadeMain", self._kstack_card_expr()):
            self.tap(637, 1206)
        return self.wait_scene("TowerStackPlayUI", 10)

    @staticmethod
    def _kstack_card_expr():
        """KArcadeMain 里 GAME 1 那张卡的表达式。"""
        return ("(function(){var best=null;(function walk(l){(l||[]).forEach(function(x){"
                "if(!best&&x.input&&x.input.enabled&&x.y>200&&x.y<1100)best=x;"
                "if(!best&&x.list)walk(x.list);});})(sc.children.list);return best;})()")

    def play(self, runs, target):
        if not self.to_kstack():
            print("  [!] 进不到 K-STACK 的 TAP TO PLAY，跳过打局", flush=True)
            return -1
        cmd = [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "batch_runs.py"),
               "--serial", self.serial, "--runs", str(runs), "--target", str(target)]
        import subprocess
        return subprocess.call(cmd)


def main():
    ap = argparse.ArgumentParser(description="K-Town 打局→抽券→买体力 循环")
    ap.add_argument("--serial", default="94b4fa4a")
    ap.add_argument("--cycles", type=int, default=3, help="循环多少轮")
    ap.add_argument("--runs", type=int, default=15, help="每轮最多打几局")
    ap.add_argument("--target", type=int, default=500)
    ap.add_argument("--min-koins", type=int, default=2000, help="低于这个 K 币就不买 15 个那档")
    args = ap.parse_args()

    lp = Loop(args.serial)
    log = []
    for cyc in range(1, args.cycles + 1):
        print(f"\n=== 第 {cyc} 轮 ===", flush=True)
        if not lp.to_overworld():
            print("[!] 回不到主街，停", flush=True)
            break
        print(f"  体力/券：{json.dumps(lp.read_counters(), ensure_ascii=False)}", flush=True)

        # 1) 打局
        print(f"  [打局] 最多 {args.runs} 局", flush=True)
        rc = lp.play(args.runs, args.target)
        log.append({"cycle": cyc, "stage": "play", "rc": rc})

        # 2) 抽券
        if not lp.to_overworld():
            print("[!] 打完后回不到主街，停", flush=True)
            break
        if lp.open_menu_item("K-Gacha"):
            lp.wait_scene("GachaMain", 10)
            print("  [抽券] 抽 Epic", flush=True)
            rewards = lp.spin_all("epic")
            print(f"  [抽券] 得到 {len(rewards)} 条", flush=True)
            log.append({"cycle": cyc, "stage": "gacha", "rewards": rewards})
            lp.to_overworld()

        # 3) 买体力：只在体力耗尽时才买
        energy = lp.read_counters().get("_energyCounter", "")
        cur = energy.split("/")[0]
        if cur.isdigit() and int(cur) > 0:
            print(f"  [买体力] 跳过（还有 {energy}）", flush=True)
        elif lp.open_menu_item("K-Shop"):
            lp.wait_scene("KShopMain", 10)
            time.sleep(1)
            print(f"  [K-Shop] 档位：{lp.shop_skus()}", flush=True)
            bought = lp.buy_energy()
            log.append({"cycle": cyc, "stage": "buy", "ok": bought})
            time.sleep(2)
            lp.to_overworld()

    print("\n=== 汇总 ===")
    print(json.dumps(log, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
