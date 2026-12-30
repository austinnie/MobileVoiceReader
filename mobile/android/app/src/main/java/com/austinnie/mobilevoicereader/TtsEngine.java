package com.austinnie.mobilevoicereader;

/** 朗读引擎接口：Sherpa-ONNX 克隆音色 / 系统 TTS 兜底共用。 */
public interface TtsEngine {
    interface Listener {
        void onStatus(String message);
        void onDone();
        void onError(String message);
    }

    String name();

    /** 是否可用（模型/AAR/语音包齐全）。不可用时 reason 说明缺什么。 */
    boolean isReady();

    String notReadyReason();

    void speak(String text, float speed, Listener listener);

    void stop();

    void release();
}
