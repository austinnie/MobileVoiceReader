package com.austinnie.mobilevoicereader;

import android.content.Context;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

/** 检查 assets/model/ 下 Sherpa-ONNX VITS 模型文件是否齐全。 */
public final class ModelChecker {
    public static final String MODEL_DIR = "model";
    /** 必需文件：ONNX 模型 + tokens。lexicon/dict 视模型而定，可选。 */
    public static final String[] REQUIRED = {"model.onnx", "tokens.txt"};
    public static final String[] OPTIONAL = {"lexicon.txt", "dict", "espeak-ng-data"};

    private ModelChecker() {}

    public static List<String> listModelFiles(Context context) {
        List<String> out = new ArrayList<>();
        try {
            String[] names = context.getAssets().list(MODEL_DIR);
            if (names != null) {
                for (String n : names) out.add(n);
            }
        } catch (IOException ignored) {
        }
        return out;
    }

    public static List<String> missingRequired(Context context) {
        List<String> present = listModelFiles(context);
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
        } catch (ClassNotFoundException e) {
            return false;
        }
    }

    public static String report(Context context) {
        StringBuilder sb = new StringBuilder();
        sb.append("Sherpa AAR: ").append(sherpaAarPresent() ? "已打包" : "未放入 app/libs/").append('\n');
        sb.append("assets/model/: ").append(listModelFiles(context)).append('\n');
        List<String> missing = missingRequired(context);
        sb.append(missing.isEmpty() ? "模型文件齐全" : "缺模型文件: " + missing);
        return sb.toString();
    }
}
