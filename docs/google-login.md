# Google 登录入口（KFC 2.1.38）

KFC App 2.1.38 的登录页只给手机号 + OTP，Google / Facebook / 邮箱密码都不显示。这些入口没有从客户端删掉，只是被一个**服务端下发的开关**关掉了。本文记录怎么在不改 APK、不破坏签名的前提下把它打开，以及为什么只有这条路走得通。

结论：**原装 APK + Zygisk 框架 + 一个只改一个方法的 hook 模块**。2026-11-28 在一加 Turbo 6（Android 16，Magisk 30.7）上实测，用 Google（`zhouxixiong4@gmail.com`）登录成功，进入主界面并在 My Profile 里核对到该邮箱。

---

## 1. 开关在哪：`is_quick_register_enable`

登录页选哪套 UI 由 `LoginFragment.onCreateView` 决定（`com.kfc.my.views.fragments.LoginFragment`，第 2926 行附近）：

```java
if (Constants.INSTANCE.isQuickRegisterEnabled(context)) {
    setUPQuickRegistration();   // 手机号 + WhatsApp / SMS 发 OTP
} else {
    setUPOldRegistration();     // 邮箱 + 密码 + Continue With Google + Continue With Facebook
}
```

`setUPOldRegistration()` 把 `login_with_phone` 设成 gone、`login_with_email` 设成 visible；`setUPQuickRegistration()` 反过来。所以「有没有 Google 按钮」完全等价于「这个函数返回什么」。

`isQuickRegisterEnabled` 本身不看版本、不看设备，只读 SharedPreferences 里缓存的 GraphQL 配置（`Constants.java:1612`）：

```java
String storeConfig = PreferenceUtill.INSTANCE.getStoreConfig(context);      // prefs 文件 kfc_my，键 STORE_CONFIG
OrderValueConfigQuery.StoreConfig cfg = new Gson().fromJson(storeConfig, ...);
Integer en = cfg.is_quick_register_enable();
return en != null && en.intValue() == 1;
```

服务端下发的是一整段 JSON，这一段里就有 `"is_quick_register_enable": 1`，同时还有 `mobile_otp_login.enable: 1`。也就是说这是**产品侧的灰度开关**，不是版本判断。

## 2. 为什么改文件 / 断网 / 重签名都不行

试过并按失败原因排除：

| 做法 | 结果 |
|---|---|
| 直接改 `shared_prefs/kfc_my.xml` 里的值为 0 | 无效。`SplashActivity.getOrderValueConfig` 和 `HomeActivity` 每次启动都从 `orderValueConfig` 拉最新值再 `setStoreConfig()` 覆盖 |
| 把 prefs 文件 chown root + chmod 444 冻结 | 无效。SharedPreferences 是「写临时文件再 rename」，只读的旧文件直接被换掉，内存里已经是新值 |
| 断网（关 WiFi + 数据）启动 | 无效。`SplashActivity` 在 `isOnline()` 为真时才拉配置，断网时连登录页都进不去，卡在启动或 "No Connection Found" |
| 用 iptables 只 DROP `kfc.com.my` 的 IP | 同样卡在启动，App 没有离线降级路径 |
| 重打包 APK + 把 smali 分支改成固定 false | **UI 能出来，但 Google 登录必然失败**（见下），已回滚 |

重签名那条为什么一定会失败：Google / Firebase 登录校验「包名 + 签名指纹」。用 `generateCustomerToken`（GraphQL）和 `/mvp1/user/validate`（已下线，403）之外，Google 这条路最终落到 `firebaseAuth.signInWithCredential()`，签名不对就被拒，而且**不打日志、不弹框**，表现就是「点了没反应」。

实测两种签名的指纹：

| | SHA-1 |
|---|---|
| 原厂 | `228b5b1015adceead8d811ac081861b585f24814` |
| uber-apk-signer 重签 | `5d08264b44e0e53fbccc70b4f016474cc6c5ab5c` |

即使 hook 掉系统的签名校验、让它返回原厂指纹，也只是把问题引到更靠底层的框架 hook 上。**不改 APK 就没有这个问题**：原厂签名是真的，Google 自然放行。

顺带一个观察：重签名后 `SignInHubActivity` 会正常返回 result（授权成功），失败发生在之后换 Firebase 凭据那一步——所以「Google 弹窗走完了却回到登录页」正是签名不匹配的典型症状。

## 3. 可行方案

组成：

1. **ZygiskNext**（`ZygiskNext.zip`，v1.5.3）—— 独立 Zygisk 实现。Magisk 30.7 自带 Zygisk 也能用，但在一加 + Android 16 上直接开原生 Zygisk 有把 `system_server` 搞崩的记录，所以用独立实现。
2. **Vector**（`Vector-v2.2-3119-Release.zip`，JingMatrix 维护，Xposed API 兼容，官方声明支持 Android 8.1–17）—— 运行时 ART hook 框架。
3. **`login-hook`（`com.kfchook`）** —— 只挂一个方法，见本仓库 `login-hook/`。

模块做的事，等价于把上面那个 `if` 的判断条件按死：

```java
XposedHelpers.findAndHookMethod(
        "com.kfc.my.utills.Constants", lpparam.classLoader,
        "isQuickRegisterEnabled", Context.class,
        new XC_MethodHook() {
            @Override protected void afterHookedMethod(MethodHookParam param) {
                param.setResult(Boolean.FALSE);
            }
        });
```

作用域只有 `com.kfc.malaysia`，不碰其他应用，也不 hook 系统框架。

### 步骤

```bash
# 1) 装框架（两个都是 Magisk 模块）
adb shell su -c 'magisk --install-module /data/local/tmp/ZygiskNext.zip'
adb shell su -c 'magisk --install-module /data/local/tmp/Vector.zip'
adb reboot

# 2) 装管理器（Vector 自带在模块目录里）
adb shell su -c 'chmod 644 /data/adb/modules/zygisk_vector/manager.apk'
adb shell su -c 'pm install -r /data/adb/modules/zygisk_vector/manager.apk'

# 3) 编译并安装 hook 模块（见 login-hook/README）
adb push out/kfchook.apk /data/local/tmp/
adb shell su -c 'pm install -r /data/local/tmp/kfchook.apk'

# 4) 启用 + 设作用域（用 Vector 自带 CLI，别依赖管理器的模块列表）
adb shell su -c '/data/adb/modules/zygisk_vector/cli modules enable com.kfchook'
adb shell su -c '/data/adb/modules/zygisk_vector/cli scope add com.kfchook com.kfc.malaysia/0'

# 5) 冷启动 KFC，确认 hook 生效
adb shell am force-stop com.kfc.malaysia
adb shell am start -n com.kfc.malaysia/com.kfc.my.views.activity.SplashActivity
adb shell su -c '/data/adb/modules/zygisk_vector/cli log cat | grep KFCHook'
#   I/VectorLegacyBridge ] KFCHook: hooked isQuickRegisterEnabled
```

登录页出现 `Email / Mobile Number` + `Continue With Google` 即成功。

### 回滚

```bash
adb shell su -c '/data/adb/modules/zygisk_vector/cli modules disable com.kfchook'
```

下次冷启动就回到手机号 OTP 那套。APK 没动过，不需要重装。

## 4. 踩过的坑

- **`findAndHookMethod` 的返回类型**：Vector 的 legacy 实现里是 `XC_MethodHook$Unhook`，不是老教程里的 `java.util.Set`。按 `Set` 写会在运行时抛
  `NoSuchMethodError: No static method findAndHookMethod(...)Ljava/util/Set;`。
  签名以 `legacy/src/main/java/de/robv/android/xposed/XposedHelpers.java` 为准。
- **`resources.arsc` 必须 STORED**：apktool 默认压缩它，`pm install` 直接报
  `Targeting R+ (version 30 and above) requires the resources.arsc ... stored uncompressed`。要在打包后用 zip 重写一次（`build.sh` 里已处理）。
- **管理器的模块列表可能一直是「尚未安装任何模块」**：daemon 启动后才 scan，新装的模块不一定会刷新出来。用 `vector-cli modules ls` 看到 `enabled` 就是生效的，不必纠结 GUI。
- **`pm install` 期间 `system_server` 可能崩一次**：崩完 `cmd package` 会短暂 `Can't find service: package`，等 `sys.boot_completed=1` 再看，安装会成功。
- **`am start` 偶发 `Error type 3 / Activity does not exist`**：这是包管理器正忙时的瞬时状态，重试或稍等即可；`cmd package resolve-activity --brief com.kfc.malaysia` 能正常解析就说明 APK 没坏。

## 5. 重装 APK 之后的坑（与 hook 无关，但会伪装成「登录不上」）

如果为了别的原因重装过 KFC，会有两个坑，表现都是**登录静默失败**：

1. **UID 变了**。`pm uninstall` 再 `pm install` 会分配新 appId（实测 10434 → 10440 → 10441），而 `/data/user/0/com.kfc.malaysia` 里恢复进去的数据还是旧属主，App 连自己的 `databases/` 都建不了。
2. **SELinux MCS 类别对不上**。进程是 `u:r:untrusted_app:s0:c185,...`，目录若还是 `c184`，一样 Permission denied。

典型日志：

```
E SQLiteLog: (14) os_unix.c:44436: (13) lstat(/data/data/com.kfc.malaysia/databases)
E SQLiteDatabase: Cannot open database ... code 14 SQLITE_CANTOPEN: Permission denied
```

看起来像 reCAPTCHA 的锅（栈顶确实是 `com.google.android.recaptcha`），实际是数据目录不可写，登录流程在那里静默中断。修法（全部取自 `dumpsys package` 的实际 appId 和 `/proc/<pid>/attr/current` 的实际类别，不要照抄数字）：

```bash
adb shell su -c 'chown -R u0_aNNN:u0_aNNN /data/user/0/com.kfc.malaysia'
adb shell su -c 'chmod 700 /data/user/0/com.kfc.malaysia'
adb shell su -c 'chcon -R u:object_r:app_data_file:s0:cNNN,c257,c512,c768 /data/user/0/com.kfc.malaysia'
```

`restorecon -R` 在这台机器上不一定会把 MCS 类别改对，用 `chcon` 直接写更可靠。

## 6. 走不通的岔路：把别的设备上的登录态搬过来

试过把平板上已登录的 KFC 整个 `/data/data` 打包搬到一加上（版本相同 2.1.38）。数据目录、属主、SELinux 标签都修对了，App 也能启动，但**登录态没有被接受**：启动后 `TOKEN` / `JWT_TOKEN` 被服务端判失效并清掉，界面回到未登录。

用平板那份 token 直接打 GraphQL 也验证过：

```
POST https://kfc.com.my/graphql   Authorization: Bearer <token>
{ "errors":[{"message":"The current customer isn't authorized.","category":"graphql-authorization"}] }
```

有两种可能：token 过期，或者服务端按设备绑定。**不要指望拷数据目录来登录**，走一遍真实登录（本文第 3 节）更快。

## 7. 相关但没用上的东西

- `AuthLoginActivity`（`com.kfc.my.views.activity.AuthLoginActivity`）是另一个独立的「Username / Password」页，可以 `am start` 直接拉起，但它 POST 的是 `${BASE_URL}user/validate`，服务端现在返回
  `403 {"message":"Missing Authentication Token"}`（API Gateway 找不到路由），**接口已下线，不要走这条**。
- GraphQL 的 `mutation Login($email,$password) { generateCustomerToken(...) }` 仍然可用（用假账号能拿到
  `Invalid email or password`，说明路由和校验都在）。如果哪天手上有 KFC 账号密码，这条路不依赖 Google 签名校验，可以直接用；缺点是要重签名才能改出邮箱表单 UI，而重签名又会挡住 Google 登录，两者互斥。
- 登录页的旧模式要求**邮箱和密码同时存在**才允许提交（`onCreateView$lambda$4`）：只填邮箱点 Log In 不会有任何反应，因为错误被设在了隐藏的密码框上。密码框只在邮箱通过 `isValidEmail` 后才变为可见——这就是「输入完邮箱没反应」的原因，不是 bug。
