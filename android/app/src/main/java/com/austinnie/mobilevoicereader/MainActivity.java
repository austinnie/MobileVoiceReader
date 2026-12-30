package com.austinnie.mobilevoicereader;

import android.app.Activity;
import android.os.Bundle;
import android.view.Gravity;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.TextView;

/** MobileVoiceReader：手机端离线朗读。克隆音色走 Sherpa-ONNX，缺模型时系统 TTS 兜底。 */
public class MainActivity extends Activity {
    private EditText input;
    private TextView status;
    private SeekBar speedBar;
    private SherpaTtsEngine sherpa;
    private SystemTtsEngine system;
    private TtsEngine current;

    private final TtsEngine.Listener listener = new TtsEngine.Listener() {
        @Override public void onStatus(String m) { runOnUiThread(() -> status.setText(m)); }
        @Override public void onDone() { runOnUiThread(() -> status.setText("朗读完成")); }
        @Override public void onError(String m) { runOnUiThread(() -> status.setText(m)); }
    };

    @Override protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        sherpa = new SherpaTtsEngine(this);
        system = new SystemTtsEngine(this, listener);
        current = sherpa.isReady() ? sherpa : system;

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        int pad = dp(16);
        root.setPadding(pad, pad, pad, pad);

        TextView title = new TextView(this);
        title.setText("MobileVoiceReader 手机朗读");
        title.setTextSize(20);
        root.addView(title);

        TextView modelInfo = new TextView(this);
        modelInfo.setText(ModelChecker.report(this)
                + "\n当前引擎: " + current.name()
                + (sherpa.isReady() ? "" : "\n" + sherpa.notReadyReason()));
        modelInfo.setPadding(0, dp(8), 0, dp(8));
        root.addView(modelInfo);

        input = new EditText(this);
        input.setHint("输入要朗读的文字");
        input.setMinLines(6);
        input.setGravity(Gravity.TOP);
        root.addView(input, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT));

        TextView speedLabel = new TextView(this);
        speedLabel.setText("语速");
        root.addView(speedLabel);
        speedBar = new SeekBar(this);
        speedBar.setMax(100);
        speedBar.setProgress(50); // 0.5x ~ 1.5x，中间 1.0x
        root.addView(speedBar);

        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        Button speakBtn = new Button(this);
        speakBtn.setText("朗读");
        speakBtn.setOnClickListener(v -> speak());
        Button stopBtn = new Button(this);
        stopBtn.setText("停止");
        stopBtn.setOnClickListener(v -> { if (current != null) current.stop(); });
        Button switchBtn = new Button(this);
        switchBtn.setText("切换引擎");
        switchBtn.setOnClickListener(v -> switchEngine(modelInfo));
        row.addView(speakBtn);
        row.addView(stopBtn);
        row.addView(switchBtn);
        root.addView(row);

        status = new TextView(this);
        status.setPadding(0, dp(12), 0, 0);
        root.addView(status);

        ScrollView scroll = new ScrollView(this);
        scroll.addView(root);
        setContentView(scroll);
    }

    private void switchEngine(TextView modelInfo) {
        current = (current == sherpa) ? system : sherpa;
        status.setText("当前引擎: " + current.name()
                + (current.isReady() ? "" : "（" + current.notReadyReason() + "）"));
        modelInfo.setText(ModelChecker.report(this) + "\n当前引擎: " + current.name());
    }

    private void speak() {
        String text = input.getText().toString().trim();
        if (text.isEmpty()) { status.setText("先输入文字"); return; }
        float speed = 0.5f + speedBar.getProgress() / 100.0f;
        status.setText(current.name() + " 朗读中…");
        current.speak(text, speed, listener);
    }

    private int dp(int v) {
        return (int) (v * getResources().getDisplayMetrics().density + 0.5f);
    }

    @Override protected void onDestroy() {
        if (sherpa != null) sherpa.release();
        if (system != null) system.release();
        super.onDestroy();
    }
}
