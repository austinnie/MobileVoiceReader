package com.austinnie.mobilevoicereader;

import android.content.Context;

import java.util.List;

/**
 * Sherpa-ONNX / VITS 手机端克隆音色引擎（占位实现）。
 *
 * 真正合成需要两样东西，缺一不可，缺了就明确报错、不假装成功：
 * 1. 官方预编译 AAR 放到 android/app/libs/（类 com.k2fsa.sherpa.onnx.OfflineTts）
 * 2. 训练导出的 ONNX 模型放 assets/model/（model.onnx + tokens.txt 等）
 *
 * 两样齐全后，把下面 speak() 里的 TODO 换成 OfflineTts 调用：
 *   OfflineTtsConfig config = ... VITS model/tokens/lexicon ...
 *   OfflineTts tts = new OfflineTts(assetManager, config);
 *   GeneratedAudio audio = tts.generate(text, speakerId, speed);
 *   用 AudioTrack 播放 audio.getSamples()（采样率 audio.getSampleRate()）。
 * 参考官方 Android 示例 sherpa-onnx/android/SherpaOnnxTts。
 */
public final class SherpaTtsEngine implements TtsEngine {
    private final Context context;

    public SherpaTtsEngine(Context context) {
        this.context = context.getApplicationContext();
    }

    @Override public String name() { return "Sherpa-ONNX 克隆音色"; }

    @Override public boolean isReady() {
        return ModelChecker.sherpaAarPresent()
                && ModelChecker.missingRequired(context).isEmpty();
    }

    @Override public String notReadyReason() {
        if (!ModelChecker.sherpaAarPresent()) {
            return "缺 Sherpa-ONNX AAR：下载官方 AAR 放到 android/app/libs/ 后重新打包";
        }
        List<String> missing = ModelChecker.missingRequired(context);
        if (!missing.isEmpty()) {
            return "缺模型文件 " + missing + "：训练导出 ONNX 后放 assets/model/";
        }
        return "";
    }

    @Override public void speak(String text, float speed, Listener listener) {
        if (!isReady()) {
            listener.onError(notReadyReason());
            return;
        }
        // TODO: AAR + 模型齐全后接 OfflineTts.generate + AudioTrack 播放（见类注释）。
        listener.onError("Sherpa 合成代码待接入 OfflineTts（AAR 与模型已齐全）");
    }

    @Override public void stop() {}

    @Override public void release() {}
}
