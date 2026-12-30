package com.austinnie.mobilevoicereader;

import android.content.Context;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.speech.tts.Voice;

import java.util.Locale;
import java.util.Set;

/** 系统 TTS 兜底：无克隆模型时也能离线朗读（通用中文女声）。 */
public final class SystemTtsEngine implements TtsEngine {
    private TextToSpeech tts;
    private boolean ready;
    private Listener listener;

    public SystemTtsEngine(Context context, final Listener initListener) {
        tts = new TextToSpeech(context.getApplicationContext(), status -> {
            if (status != TextToSpeech.SUCCESS) {
                initListener.onError("系统 TTS 初始化失败");
                return;
            }
            int r = tts.setLanguage(Locale.SIMPLIFIED_CHINESE);
            if (r == TextToSpeech.LANG_MISSING_DATA || r == TextToSpeech.LANG_NOT_SUPPORTED) {
                initListener.onError("手机未装中文离线语音包，去设置里给文字转语音引擎下载中文包");
                return;
            }
            pickFemaleVoice();
            ready = true;
            initListener.onStatus("系统 TTS 就绪");
        });
        tts.setOnUtteranceProgressListener(new UtteranceProgressListener() {
            @Override public void onStart(String id) {}
            @Override public void onDone(String id) { if (listener != null) listener.onDone(); }
            @Override public void onError(String id) {
                if (listener != null) listener.onError("系统 TTS 朗读出错");
            }
        });
    }

    private void pickFemaleVoice() {
        try {
            Set<Voice> voices = tts.getVoices();
            if (voices == null) return;
            for (Voice v : voices) {
                String n = v.getName().toLowerCase(Locale.ROOT);
                boolean zh = v.getLocale() != null
                        && "zh".equals(v.getLocale().getLanguage());
                if (zh && !v.isNetworkConnectionRequired()
                        && (n.contains("female") || n.contains("woman"))) {
                    tts.setVoice(v);
                    return;
                }
            }
        } catch (Exception ignored) {
        }
    }

    @Override public String name() { return "系统 TTS（通用女声）"; }
    @Override public boolean isReady() { return ready; }
    @Override public String notReadyReason() { return ready ? "" : "系统 TTS 未就绪/缺中文语音包"; }

    @Override public void speak(String text, float speed, Listener listener) {
        this.listener = listener;
        if (!ready) { listener.onError(notReadyReason()); return; }
        tts.setSpeechRate(speed);
        // 长文按句切段排队，避免一次喂几千字
        String[] parts = text.split("(?<=[。！？!?；;\\n])");
        boolean first = true;
        for (String p : parts) {
            String s = p.trim();
            if (s.isEmpty()) continue;
            tts.speak(s, first ? TextToSpeech.QUEUE_FLUSH : TextToSpeech.QUEUE_ADD,
                    null, "seg" + System.nanoTime());
            first = false;
        }
        if (first) listener.onError("没有可朗读的文字");
    }

    @Override public void stop() { if (tts != null) tts.stop(); }

    @Override public void release() {
        if (tts != null) { tts.stop(); tts.shutdown(); tts = null; }
    }
}
