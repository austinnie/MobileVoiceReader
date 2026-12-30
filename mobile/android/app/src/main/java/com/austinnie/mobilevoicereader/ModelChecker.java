package com.austinnie.mobilevoicereader;

import android.content.Context;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

/**
 * 检查 assets/model/female 与 assets/model/male 下 Sherpa-ONNX v2
 * 中文 Piper 模型包是否齐全。
 *
 * 必需：model.onnx + tokens.txt + lexicon.txt + phone/date/number.fst。
 * Sherpa v2 已移除 espeak-ng/piper-phonemize，中文靠 lexicon + rule FST；
 * dict/、espeak-ng-data/ 只兼容旧包，不要求。
 */
public final class ModelChecker {
    public static final String[] VOICES = {"female", "male"};
    public static final String[] REQUIRED = {
            "model.onnx", "tokens.txt", "lexicon.txt",
            "phone.fst", "date.fst", "number.fst"};
    public static final String[] OPTIONAL = {
            "model.onnx.json", "new_heteronym.fst", "dict", "espeak-ng-data"};

    private ModelChecker() {}

    public static String modelDir(String voice) {
        return "model/" + voice;
    }

    public static String voiceLabel(String voice) {
        return "male".equals(voice) ? "男声" : "女声";
    }

    public static List<String> listModelFiles(Context context, String voice) {
        List<String> out = new ArrayList<>();
        try {
            String[] names = context.getAssets().list(modelDir(voice));
            if (names != null) {
                for (String n : names) out.add(n);
            }
        } catch (IOException ignored) {
        }
        return out;
    }

    public static List<String> missingRequired(Context context, String voice) {
        List<String> present = listModelFiles(context, voice);
        List<String> missing = new ArrayList<>();
        for (String req : REQUIRED) {
            if (!present.contains(req)) missing.add(req);
        }
        return missing;
    }

    public static boolean sherpaAarPresent() {
        try {
            Class.forName("com.k2fsa.sherpa.onnx.OfflineTts");
            return true;
        } catch (ClassNotFoundException | LinkageError e) {
            return false;
        }
    }

    public static String report(Context context) {
        StringBuilder sb = new StringBuilder();
        sb.append("Sherpa AAR: ")
                .append(sherpaAarPresent() ? "已打包" : "未放入 app/libs/")
                .append('\n');
        for (String voice : VOICES) {
            List<String> missing = missingRequired(context, voice);
            sb.append(voiceLabel(voice)).append(" assets/model/")
                    .append(voice).append("/: ")
                    .append(missing.isEmpty() ? "模型齐全" : "缺 " + missing)
                    .append('\n');
        }
        return sb.toString().trim();
    }
}
