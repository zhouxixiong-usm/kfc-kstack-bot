#!/usr/bin/env bash
# 编译 login-hook 模块（不需要 Gradle / Android SDK，只需要 JDK 8+ 和 apktool）。
#
#   ./build.sh                 # 产物：out/kfchook.apk（已签名）
#   APKTOOL=/path/apktool.jar ./build.sh
#
# 三点容易踩的坑都写在这一步里了：
#   1. resources.arsc 必须不压缩存放（targetSdk >= 30 的硬要求），所以重新打包一次；
#   2. 必须签名才会被 package manager 接收；
#   3. 产物名带 -aligned-debugSigned 后缀，是签名工具加的。
set -euo pipefail
cd "$(dirname "$0")"

APKTOOL="${APKTOOL:-apktool}"
SIGNER="${SIGNER:-uber-apk-signer.jar}"

rm -rf out build kfchook_unsigned.apk kfchook_stored.apk
java -jar "$APKTOOL" b proj -o kfchook_unsigned.apk

python - <<'PY'
import zipfile
zin = zipfile.ZipFile('kfchook_unsigned.apk')
zout = zipfile.ZipFile('kfchook_stored.apk', 'w')
for info in zin.infolist():
    data = zin.read(info.filename)
    zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
    zi.external_attr = info.external_attr
    zi.compress_type = (zipfile.ZIP_STORED if info.filename == 'resources.arsc'
                        else zipfile.ZIP_DEFLATED)
    zout.writestr(zi, data)
zout.close()
PY

java -jar "$SIGNER" -a kfchook_stored.apk -o out
echo
echo "产物：$(ls out/*.apk)"
