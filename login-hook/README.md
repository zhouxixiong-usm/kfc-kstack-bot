# login-hook：让 KFC 显示 Google / 邮箱登录入口

一个 13KB 的 Xposed 模块，只做一件事：让 `com.kfc.my.utills.Constants.isQuickRegisterEnabled()` 恒返回 `false`，登录页于是走旧模式，显示邮箱密码 + Google + Facebook。

**不改 KFC 的 APK，签名保持原厂** —— 这一点是关键，见 [../docs/google-login.md](../docs/google-login.md) 第 2 节：重签名会让 Google 登录必然失败。

## 依赖

- Magisk（或 KernelSU）
- 一个 Zygisk 实现（ZygiskNext 1.5.3 实测可用）
- Vector v2.2+（Xposed API 兼容框架，支持 Android 8.1–17）
- 编译：JDK 8+、[apktool](https://github.com/iBotPeaches/Apktool/releases)、[uber-apk-signer](https://github.com/patrickfav/uber-apk-signer/releases)

不需要 Android SDK / Gradle。

## 编译

```bash
APKTOOL=/path/to/apktool.jar SIGNER=/path/to/uber-apk-signer.jar ./build.sh
# 产物 out/kfchook_stored-aligned-debugSigned.apk
```

`build.sh` 里做了两件 apktool 不会替你做的事：

1. 把 `resources.arsc` 改成不压缩存放（targetSdk ≥ 30 的安装硬要求，否则报 `Failed parse during installPackageLI`）；
2. 签名（不签名 `pm install` 直接拒绝）。

## 安装与启用

```bash
adb push out/kfchook_stored-aligned-debugSigned.apk /data/local/tmp/kfchook.apk
adb shell su -c 'pm install -r /data/local/tmp/kfchook.apk'

adb shell su -c '/data/adb/modules/zygisk_vector/cli modules enable com.kfchook'
adb shell su -c '/data/adb/modules/zygisk_vector/cli scope add com.kfchook com.kfc.malaysia/0'
```

作用域只给 `com.kfc.malaysia`，不会注入别的应用。

## 验证

```bash
adb shell am force-stop com.kfc.malaysia
adb shell am start -n com.kfc.malaysia/com.kfc.my.views.activity.SplashActivity
adb shell su -c '/data/adb/modules/zygisk_vector/cli log cat | grep KFCHook'
```

期望：

```
I/VectorLegacyBridge ] KFCHook: hooked isQuickRegisterEnabled
```

登录页出现 `Email / Mobile Number` 和 `Continue With Google`。

## 关闭

```bash
adb shell su -c '/data/adb/modules/zygisk_vector/cli modules disable com.kfchook'
```

## 文件

| 路径 | 说明 |
|---|---|
| `proj/smali/com/kfchook/Hook.smali` | 实际编译的入口类（手写 smali） |
| `proj/smali/com/kfchook/Hook$1.smali` | `XC_MethodHook`，`afterHookedMethod` 里 `setResult(FALSE)` |
| `proj/AndroidManifest.xml` | Xposed 模块声明 + `xposed_scope` |
| `proj/assets/xposed_init` | 入口类名 |
| `java/com/kfchook/Hook.java` | 等价 Java 版，仅作可读参考（未参与编译） |

改 hook 逻辑时注意：`findAndHookMethod` 的返回类型是 `Lde/robv/android/xposed/XC_MethodHook$Unhook;`，不是 `java.util.Set`。写错会在 App 启动时抛 `NoSuchMethodError`，日志里只有一行 `KFCHook: hook failed`。
