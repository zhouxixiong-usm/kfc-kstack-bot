package com.kfchook;

import android.content.Context;

import de.robv.android.xposed.IXposedHookLoadPackage;
import de.robv.android.xposed.XC_MethodHook;
import de.robv.android.xposed.XposedBridge;
import de.robv.android.xposed.XposedHelpers;
import de.robv.android.xposed.callbacks.XC_LoadPackage.LoadPackageParam;

/**
 * 只做一件事：让 Constants.isQuickRegisterEnabled() 恒返回 false，
 * 登录页于是走 setUPOldRegistration()，显示邮箱/密码 + Google + Facebook。
 *
 * 仓库里实际编译用的是 smali/ 下的手写版本（本机没有 javac 流程），
 * 这个 Java 文件是等价可读版，便于以后改成正常 Gradle 模块。
 */
public class Hook implements IXposedHookLoadPackage {

    private static final String PKG = "com.kfc.malaysia";
    private static final String TAG = "KFCHook";

    @Override
    public void handleLoadPackage(LoadPackageParam lpparam) {
        if (!PKG.equals(lpparam.packageName)) {
            return;
        }
        try {
            XposedHelpers.findAndHookMethod(
                    "com.kfc.my.utills.Constants",
                    lpparam.classLoader,
                    "isQuickRegisterEnabled",
                    Context.class,
                    new XC_MethodHook() {
                        @Override
                        protected void afterHookedMethod(MethodHookParam param) {
                            param.setResult(Boolean.FALSE);
                        }
                    });
            XposedBridge.log(TAG + ": hooked isQuickRegisterEnabled");
        } catch (Throwable t) {
            XposedBridge.log(TAG + ": hook failed: " + t);
        }
    }
}
