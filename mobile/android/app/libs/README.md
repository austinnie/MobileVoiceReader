# Sherpa-ONNX AAR 放置（app/libs/）

1. 到 sherpa-onnx GitHub Releases 下载 Android 预编译 AAR
   （文件名类似 `sherpa-onnx-*-android.aar`，选与手机架构匹配的版本）。
2. 把 .aar 文件放进本目录，`app/build.gradle` 已配置 fileTree 自动打包。
3. 重新 `gradlew.bat assembleDebug`。

没有 AAR 时 APK 也能打包运行，只是克隆音色引擎不可用，自动用系统 TTS 兜底。
AAR 不要提交公开仓库（.gitignore 已忽略 *.aar）。
