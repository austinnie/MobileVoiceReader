package com.austinnie.femalereader;

import android.app.Activity;
import android.content.ContentValues;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.speech.tts.Voice;
import android.util.Base64;
import android.webkit.JavascriptInterface;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/**
 * FemaleReader 手机壳:WebView 加载 assets/index.html。
 * 两种朗读模式:
 *  1) 电脑合成:页面通过局域网 http 调电脑端 mobile_server(9882),克隆音色;
 *  2) 手机离线 TTS:Android 系统 TextToSpeech 引擎,中文女声,无需电脑/网络
 *     (前提:手机已装中文语音包,如 Google 语音服务/小米语音引擎的中文离线包)。
 * 保存 mp3 走 JS 桥写到 Download/FemaleReader(仅电脑合成模式)。
 */
public class MainActivity extends Activity implements TextToSpeech.OnInitListener {
    private WebView webView;
    private TextToSpeech tts;
    private boolean ttsReady = false;
    private String ttsVoiceName = "";
    private String pendingText = null;   // TTS 未就绪时先到的朗读请求
    private float pendingRate = 1.0f;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        tts = new TextToSpeech(this, this);
        webView = new WebView(this);
        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);          // localStorage 记电脑 IP/语气/模式
        s.setMediaPlaybackRequiresUserGesture(false);
        webView.setWebViewClient(new WebViewClient());
        webView.addJavascriptInterface(new Bridge(), "Android");
        setContentView(webView);
        webView.loadUrl("file:///android_asset/index.html");
    }

    @Override
    public void onInit(int status) {
        if (status != TextToSpeech.SUCCESS || tts == null) {
            notifyJs("error", "系统 TTS 引擎初始化失败,请到手机设置>语言和输入法>文字转语音确认引擎");
            return;
        }
        int r = tts.setLanguage(Locale.SIMPLIFIED_CHINESE);
        if (r == TextToSpeech.LANG_MISSING_DATA || r == TextToSpeech.LANG_NOT_SUPPORTED) {
            r = tts.setLanguage(Locale.CHINESE);
        }
        if (r == TextToSpeech.LANG_MISSING_DATA || r == TextToSpeech.LANG_NOT_SUPPORTED) {
            notifyJs("error", "手机没有中文语音包:请在系统 TTS 设置里下载中文(简体)离线语音包");
            return;
        }
        pickChineseFemaleVoice();
        tts.setPitch(1.05f);
        tts.setOnUtteranceProgressListener(new UtteranceProgressListener() {
            @Override public void onStart(String id) { notifyJs("start", id); }
            @Override public void onDone(String id) {
                if (id != null && id.endsWith("_last")) notifyJs("done", "离线朗读完成");
            }
            @Override public void onError(String id) { notifyJs("error", "离线朗读出错: " + id); }
        });
        ttsReady = true;
        notifyJs("ready", ttsVoiceName);
        if (pendingText != null) {
            String t = pendingText; float rate = pendingRate;
            pendingText = null;
            speakOffline(t, rate);
        }
    }

    /** 优先选离线、中文、女声的系统 voice;找不到就用引擎默认中文声。 */
    private void pickChineseFemaleVoice() {
        try {
            Set<Voice> voices = tts.getVoices();
            if (voices == null) return;
            Voice best = null; int bestScore = -1;
            for (Voice v : voices) {
                Locale loc = v.getLocale();
                if (loc == null || !"zh".equals(loc.getLanguage())) continue;
                String name = v.getName() == null ? "" : v.getName().toLowerCase(Locale.ROOT);
                int score = 0;
                if (!v.isNetworkConnectionRequired()) score += 4;      // 离线优先
                if (name.contains("female") || name.contains("xiaoxiao")
                        || name.contains("xiaoyi") || name.contains("huihui")
                        || name.contains("-f") || name.contains("_f")) score += 3;
                if (name.contains("male") && !name.contains("female")) score -= 3;
                score += Math.min(v.getQuality(), 3);
                if (score > bestScore) { bestScore = score; best = v; }
            }
            if (best != null && tts.setVoice(best) == TextToSpeech.SUCCESS) {
                ttsVoiceName = best.getName()
                        + (best.isNetworkConnectionRequired() ? "(需网络)" : "(离线)");
            }
        } catch (Exception ignored) { }
    }

    private void notifyJs(String event, String msg) {
        runOnUiThread(() -> {
            if (webView == null) return;
            String js = "window.onTtsEvent && window.onTtsEvent('" + event + "','"
                    + msg.replace("\\", "\\\\").replace("'", "\\'")
                         .replace("\n", " ") + "')";
            webView.evaluateJavascript(js, null);
        });
    }

    /** 长文按句切段排队朗读,避开系统单次长度上限。 */
    private String speakOffline(String text, float rate) {
        if (text == null || text.trim().isEmpty()) return "❌ 先输入文字";
        if (!ttsReady) { pendingText = text; pendingRate = rate;
            return "⏳ 系统 TTS 初始化中,就绪后自动朗读"; }
        tts.stop();
        tts.setSpeechRate(Math.max(0.5f, Math.min(2.0f, rate)));
        List<String> parts = new ArrayList<>();
        for (String seg : text.split("(?<=[。！？!?；;\\n])")) {
            String s = seg.trim();
            while (s.length() > 500) { parts.add(s.substring(0, 500)); s = s.substring(500); }
            if (!s.isEmpty()) parts.add(s);
        }
        if (parts.isEmpty()) return "❌ 先输入文字";
        for (int i = 0; i < parts.size(); i++) {
            String id = "fr_" + i + (i == parts.size() - 1 ? "_last" : "");
            tts.speak(parts.get(i),
                    i == 0 ? TextToSpeech.QUEUE_FLUSH : TextToSpeech.QUEUE_ADD,
                    null, id);
        }
        return "▶ 离线朗读中(" + parts.size() + " 段"
                + (ttsVoiceName.isEmpty() ? "" : "," + ttsVoiceName) + ")";
    }

    @Override
    protected void onDestroy() {
        if (tts != null) { tts.stop(); tts.shutdown(); tts = null; }
        super.onDestroy();
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) webView.goBack();
        else super.onBackPressed();
    }

    public class Bridge {
        /** 手机离线 TTS 朗读(系统引擎中文女声),rate 为语速倍率。 */
        @JavascriptInterface
        public String ttsSpeak(String text, double rate) {
            return speakOffline(text, (float) rate);
        }

        @JavascriptInterface
        public String ttsStop() {
            pendingText = null;
            if (tts != null) tts.stop();
            return "⏹ 已停止";
        }

        /** 返回离线 TTS 状态:ready/pending + 当前 voice 名。 */
        @JavascriptInterface
        public String ttsStatus() {
            return (ttsReady ? "ready" : "pending")
                    + (ttsVoiceName.isEmpty() ? "" : ":" + ttsVoiceName);
        }

        /** 页面把 mp3 以 base64 传过来,存到 Download/FemaleReader,返回提示文字。 */
        @JavascriptInterface
        public String saveBase64(String base64, String filename) {
            try {
                byte[] data = Base64.decode(base64, Base64.DEFAULT);
                String name = (filename == null || filename.isEmpty())
                        ? "female_reader.mp3" : filename.replaceAll("[\\\\/:*?\"<>|]", "_");
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    ContentValues v = new ContentValues();
                    v.put(MediaStore.Downloads.DISPLAY_NAME, name);
                    v.put(MediaStore.Downloads.MIME_TYPE,
                            name.endsWith(".wav") ? "audio/wav" : "audio/mpeg");
                    v.put(MediaStore.Downloads.RELATIVE_PATH,
                            Environment.DIRECTORY_DOWNLOADS + "/FemaleReader");
                    Uri uri = getContentResolver().insert(
                            MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
                    if (uri == null) return "❌ 保存失败(MediaStore)";
                    try (OutputStream out = getContentResolver().openOutputStream(uri)) {
                        out.write(data);
                    }
                } else {
                    File dir = new File(getExternalFilesDir(
                            Environment.DIRECTORY_DOWNLOADS), "FemaleReader");
                    if (!dir.exists()) dir.mkdirs();
                    try (FileOutputStream out = new FileOutputStream(new File(dir, name))) {
                        out.write(data);
                    }
                }
                runOnUiThread(() -> Toast.makeText(MainActivity.this,
                        "已保存到 Download/FemaleReader/" + name, Toast.LENGTH_LONG).show());
                return "✅ 已保存到 Download/FemaleReader/" + name;
            } catch (Exception e) {
                return "❌ 保存失败: " + e.getMessage();
            }
        }
    }
}
