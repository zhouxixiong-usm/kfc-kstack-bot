# KFC K-Town · K-STACK 自动完美落子

针对 KFC Malaysia App「K-Town → K-Arcade → GAME 1 (K-STACK)」的自动化脚本。通过读取游戏 WebView 的运行时内存状态，逐帧预测方块落点，在最佳时机触发落子，实现全程 **PERFECT**（落点误差约 0px），稳定拿到最高档奖励（>400 分 → Epic Gacha Ticket）。

## 原理

K-Town 是一个运行在 KFC App WebView 里的 Phaser 3 (H5) 游戏。脚本不依赖截图识别，而是直接读取游戏进程内的实时状态：

1. **Frida** 在 KFC 进程的 UI 线程调用 `WebView.setWebContentsDebuggingEnabled(true)`，打开 WebView 远程调试。
2. **CDP**（Chrome DevTools Protocol）连接 `ktown.superapp.my` 页面，用 `Runtime.queryObjects` 在 V8 堆里枚举 `Phaser.Game` 实例，定位 `TowerStackMain` 场景。
3. **每帧读取** 场景对象图：`_activeBlock.body.position`、`_curSwingVelocity`、`_blockList`、`_perfectThreshold`。
4. **物理预测**：按 Matter 引擎参数（重力 `0.833 px/step²`、空气阻力 `0.01/step`）模拟下落，计算当前帧松手后的水平落点。
5. 当预测落点与目标方块中心对齐（误差 ≤ 2px，超时自适应放宽）时，触发游戏自身的 `pointerdown` 处理器落子。游戏判定 ≤30px 为 PERFECT 并自动吸附对齐。

```
adb/root ──► Frida ──► WebView 调试 socket ──► CDP
                                                │
                      ┌─────────────────────────┘
                      ▼
        Phaser 场景对象图（V8 堆）
                      │  每帧预测
                      ▼
        scene.input.emit('pointerdown')  ← 与真实点击等价
```

## 环境要求

- 已 root 的 Android 设备（脚本默认序列号 `94b4fa4a`）
- 设备上已放置 `frida-server`（`/data/local/tmp/frida-server`，arm64）
- 本机安装 `adb`、Python 3.10+
- KFC App 已登录并进入 K-Town

> 2.1.38 的登录页默认只给手机号 + OTP，Google / 邮箱入口被服务端开关关掉了。
> 不改 APK 打开它的方法（Zygisk + Xposed 模块）见 [docs/google-login.md](docs/google-login.md)，
> 模块源码在 [login-hook/](login-hook/)。

## 安装

```bash
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
```

## 使用

### 1. 单次/批量完美落子

前置：平板打开 **K-Arcade → GAME 1 (K-STACK)** 的 `TAP TO PLAY` 界面。

```bash
./.venv/bin/python kstack_bot.py --serial 94b4fa4a --target-score 400 --end
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `--serial` | `94b4fa4a` | adb 设备序列号 |
| `--target-score` | `400` | 达到该显示分数后停止落子（>400 为最高档） |
| `--end` | 关 | 达标后故意打空，正常结算并打印奖励 |

### 2. N 连跑（自动 Replay）

前置同上；每局达标后自动结算并点 Replay 进下一局。

```bash
./.venv/bin/python batch_runs.py --serial 94b4fa4a --runs 15 --target 500
```

每局消耗 1 个 Drumstick；体力不足时会检测到「Tak Cukup Drumsticks?」弹窗并停止。

### 3. K-Gacha 抽券

前置：打开 K-Town 菜单 → **K-Gacha** 抽奖界面。

```bash
./.venv/bin/python gacha_spin.py --serial 94b4fa4a --tier epic
```

会依次抽完当前券种的券并输出每条奖励（券/金币/服饰，重复物品折算 K 币）。

## 奖励与循环

游戏按结算分档发奖：

| Score | Reward |
|---|---|
| 0–49 | N/A |
| 50–100 | 100 Koins |
| 101–200 | 200 Koins |
| 201–300 | Gacha Ticket – Classic |
| 301–400 | Gacha Ticket – Rare |
| >400 | Gacha Ticket – Epic |

每局 15–17 层即可稳定 >400 分。抽 Epic 券平均每张约 300–400 K 币，而 K-Shop 的 15 个 Drumstick 售价 2000 K 币，因此「打局 → 抽券 → 买体力」可以形成正循环。

## 项目结构

```
├── kstack_bot.py     # 主控：Frida/CDP 注入、进度轮询、结算
├── bot_inpage.js     # 页面内自动落子逻辑（读状态 + 落点预测）
├── batch_runs.py     # N 连跑（达标→结算→Replay）
├── gacha_spin.py     # K-Gacha 自动抽券
├── docs/
│   └── google-login.md   # 打开 Google / 邮箱登录入口（不改 APK）
├── login-hook/       # 对应的 Xposed 模块（com.kfchook）
├── requirements.txt
└── .gitignore
```

## 说明

- 脚本只读取运行时状态并调用游戏自身的输入处理器，不修改游戏代码或服务端数据。
- 每次开局消耗 1 个 Drumstick（游戏内体力），体力不足时脚本会停止。
- 截图/日志中的账号名、设备序列号等仅为本地调试信息，仓库为私有。
- 仅供个人学习与自动化研究，请遵守游戏与平台的使用条款。
