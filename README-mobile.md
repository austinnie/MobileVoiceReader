# MobileVoiceReader 手机壳(APK)

手机输入文字 → 局域网连电脑合成 → 手机播放/保存 mp3。音色就是电脑上
GPT-SoVITS 的女声,手机只做壳,不跑模型。

```
手机 APK(WebView) --http--> 电脑 mobile_server.py:9882 --> GPT-SoVITS api_v2 127.0.0.1:9881
                              (分段/语气变调/合并mp3)        (原女声权重)
```

## 1. 电脑端启动服务

```bat
cd /d E:\SD_OpenVINO\MobileVoiceReader
python mobile_server.py
```

- 首次运行 Windows 防火墙弹窗 → 勾「专用网络」允许。
- 启动会打印手机要填的 IP;也可以 `ipconfig` 查 IPv4 地址。
- api_v2 没启动会自动拉起(加载模型约 1-2 分钟)。
- 不装 APK 也能用:手机浏览器打开 `http://电脑IP:9882`。

## 2. 构建 APK

已确认本机有 JDK 21、Android SDK(`E:\Android\Sdk`,platform 35)。
`android/local.properties` 已指向该 SDK;gradle wrapper 复用 PromptForge 的 8.14.3。

```bat
cd /d E:\SD_OpenVINO\MobileVoiceReader\android
gradlew.bat assembleDebug
```

产物:`android\app\build\outputs\apk\debug\app-debug.apk`
(首次构建要联网下载 AGP 8.9.1 依赖。)

也可以用 Android Studio 打开 `android` 文件夹 → Run / Build APK。

## 3. 安装到手机

- 把 app-debug.apk 传到手机点开安装(允许未知来源),或 USB 调试:
  ```bat
  E:\Android\Sdk\platform-tools\adb.exe install -r android\app\build\outputs\apk\debug\app-debug.apk
  ```
- 手机和电脑连同一 WiFi,打开 App 填电脑 IP → 测试连接 → 输入文字朗读。
- 「保存 mp3」存到手机 `Download/FemaleReader/`;电脑端 `output/` 也有一份。

## 说明

- 语气 7 档、语速、长文分段、合并 mp3 与桌面版一致(复用 female_reader.py)。
- 合成在电脑 CPU 上跑,长文等待时间与桌面版相同;一次只合成一个请求,其余排队。
- 仅局域网使用,不要把 9882 端口映射到公网(无鉴权)。
- 改界面:改 `mobile_web.html` 后同步一份到
  `android/app/src/main/assets/index.html` 再重新构建。
