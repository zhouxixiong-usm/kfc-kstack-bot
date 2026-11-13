/**
 * K-STACK (KFC K-Town "K-Arcade" 第一个游戏) 自动完美落子脚本。
 *
 * 原理：游戏是 Phaser 3 (WebView/H5)。本脚本在页面内每帧读取 Phaser 场景
 * 的实时对象图（V8 堆内存），用 Matter 物理参数预测当前吊臂速度下的落点，
 * 当预测落点与目标方块中心对齐时，直接触发游戏自身的 pointerdown 处理器。
 * 游戏判定 |落点-目标| <= 30px 为 PERFECT 并自动吸附，因此可持续 0px 误差。
 *
 * 要求：宿主已通过 CDP (Runtime.evaluate) 把 Phaser.Game 实例挂到 window.__game。
 * 由 kstack_bot.py 自动完成注入与监控。
 */
(() => {
  if (window.__kstackBot && window.__kstackBot.stop) window.__kstackBot.stop();
  const cfg = Object.assign({ baseTol: 2, maxDrops: Infinity }, window.__kstackCfg || {});
  const game = window.__game;
  const s = game.scene.getScene('TowerStackMain');
  const G = 0.003 * Math.pow(16.6667, 2); // Matter: gravity.y * scale * dt^2 = 0.8333 px/step^2

  const st = {
    running: true, drops: 0, lastStackCount: s._stackCount,
    pending: null, log: [], reason: null, lastPred: null,
  };

  function targetInfo() {
    const list = s._blockList; // last element is the active block
    if (list.length >= 2) {
      const t = list[list.length - 2];
      return { x: t.body.position.x, top: t.body.bounds.min.y };
    }
    for (const b of s.matter.world.localWorld.bodies) { // first drop: platform
      if (b.isStatic && (b.bounds.max.x - b.bounds.min.x) > 700) {
        return { x: b.position.x, top: b.bounds.min.y };
      }
    }
    return null;
  }

  function predict(blk, ti) {
    const b = blk.body;
    const halfH = b.bounds.max.y - b.position.y;
    let x = b.position.x, y = b.position.y, vx = s._curSwingVelocity, vy = 0, steps = 0;
    while (y + halfH < ti.top && steps < 900) {
      vx *= 0.99;                       // Matter frictionAir = 0.01 / step
      vy = vy * 0.99 + G;
      x += vx; y += vy; steps++;
    }
    return { x, steps, err: x - ti.x };
  }

  function tick() {
    if (s._gameover) { st.reason = 'gameover'; stop(); return; }
    if (!st.running) return;

    if (s._stackCount > st.lastStackCount && st.pending) {
      const list = s._blockList;
      const landed = list.length >= 2 ? list[list.length - 2] : null;
      st.log.push({
        drop: st.drops,
        predErr: +st.pending.predErr.toFixed(2),
        actualErr: landed ? +(landed.body.position.x - st.pending.targetX).toFixed(2) : null,
        score: s._score, mult: s._multiplier, stacks: s._stackCount,
      });
      st.pending = null;
    }
    st.lastStackCount = s._stackCount;
    if (st.drops >= cfg.maxDrops) { stop(); return; }

    const blk = s._activeBlock;
    if (!blk) return;
    const ti = targetInfo();
    if (!ti) return;
    const p = predict(blk, ti);
    st.lastPred = { err: +p.err.toFixed(2), blockX: +blk.body.position.x.toFixed(1),
                    vx: +s._curSwingVelocity.toFixed(2), steps: p.steps };

    // 同一方块等待越久，容差逐步放宽（游戏硬阈值 30px）
    if (st.lastBlk !== blk) { st.lastBlk = blk; st.blockSince = Date.now(); }
    const waitMs = Date.now() - st.blockSince;
    const w = waitMs > 8000 ? 18 : waitMs > 4000 ? 10 : cfg.baseTol;
    if (Math.abs(p.err) <= w) {
      st.pending = { targetX: ti.x, predErr: p.err };
      st.drops++;
      s.input.emit('pointerdown'); // 触发游戏自身的落子处理器（与点击等价）
    }
  }

  function stop() {
    if (!st.running) return;
    st.running = false;
    s.events.off('postupdate', tick);
  }

  s.events.on('postupdate', tick);
  window.__kstackBot = {
    st, stop,
    status() {
      return {
        running: st.running, reason: st.reason, drops: st.drops,
        stacks: s._stackCount, score: s._score * s._inflate, scoreRaw: s._score,
        multiplier: s._multiplier, perfectCount: s._perfectCount,
        highestCombo: s._highestCombo, gameover: s._gameover, started: s._started,
        lastPred: st.lastPred, recent: st.log.slice(-8),
      };
    },
  };
  return JSON.stringify({ installed: true, G: G, cfg: cfg });
})()
