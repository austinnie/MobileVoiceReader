package com.austinnie.mobilevoicereader;

import android.app.Activity;
import android.os.Bundle;
import android.view.Gravity;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.TextView;

/**
 * MobileVoiceReader：手机端离线朗读。
 * 女声/男声克隆音色走 Sherpa-ONNX（assets/model/female|male），
 * 缺 AAR/模型时可切系统 TTS 兜底。
 */
public class MainActivity extends Activity {
    private EditText input;
    private TextView status;
    private TextView modelInfo;
    private SeekBar speedBar;
    private SherpaTtsEngine female;
    private SherpaTtsEngine male;
    private SystemTtsEngine system;
    private TtsEngine current;

    private final TtsEngine.Listener listener = new TtsEngine.Listener() {
        @Override public void onStatus(String m) {
            runOnUiThread(() -> status.setText(m));
        }
        @Override public void onDone() {
            runOnUiThread(() -> status.setText("朗读完成"));
        }
        @Override public void onError(String m) {
            runOnUiThread(() -> status.setText(m));
        }
    };

    @Override protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        female = new SherpaTtsEngine(this, "female");
        male = new SherpaTtsEngine(this, "male");
        system = new SystemTtsEngine(this, listener);
        current = female.isReady() ? female : (male.isReady() ? male : system);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        int pad = dp(16);
        root.setPadding(pad, pad, pad, pad);

        TextView title = new TextView(this);
        title.setText("MobileVoiceReader 手机朗读");
        title.setTextSize(20);
        root.addView(title);

        modelInfo = new TextView(this);
        modelInfo.setPadding(0, dp(8), 0, dp(8));
        root.addView(modelInfo);

        RadioGroup voices = new RadioGroup(this);
        voices.setOrientation(LinearLayout.HORIZONTAL);
        RadioButton rbFemale = new RadioButton(this);
        rbFemale.setText("女声克隆");
        RadioButton rbMale = new RadioButton(this);
        rbMale.setText("男声克隆");
        RadioButton rbSystem = new RadioButton(this);
        rbSystem.setText("系统 TTS");
        voices.addView(rbFemale);
        voices.addView(rbMale);
        voices.addView(rbSystem);
        if (current == female) rbFemale.setChecked(true);
        else if (current == male) rbMale.setChecked(true);
        else rbSystem.setChecked(true);
        voices.setOnCheckedChangeListener((group, checkedId) -> {
            if (checkedId == rbFemale.getId()) select(female);
            else if (checkedId == rbMale.getId()) select(male);
            else select(system);
        });
        root.addView(voices);

        input = new EditText(this);
        input.setHint("输入要朗读的文字");
        input.setMinLines(6);
        input.setGravity(Gravity.TOP);
        root.addView(input, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT));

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
        stopBtn.setOnClickListener(v -> {
            if (current != null) current.stop();
            status.setText("已停止");
        });
        row.addView(speakBtn);
        row.addView(stopBtn);
        root.addView(row);

        status = new TextView(this);
        status.setPadding(0, dp(12), 0, 0);
        root.addView(status);

        ScrollView scroll = new ScrollView(this);
        scroll.addView(root);
        setContentView(scroll);
        refreshInfo();
    }

    private void select(TtsEngine engine) {
        if (current != null && current != engine) current.stop();
        current = engine;
        refreshInfo();
        status.setText("当前引擎: " + current.name()
                + (current.isReady() ? "" : "（" + current.notReadyReason() + "）"));
    }

    private void refreshInfo() {
        modelInfo.setText(ModelChecker.report(this)
                + "\n当前引擎: " + current.name());
    }

    private void speak() {
        String text = input.getText().toString().trim();
        if (text.isEmpty()) {
            status.setText("先输入文字");
            return;
        }
        if (!current.isReady()) {
            status.setText(current.notReadyReason());
            return;
        }
        float speed = 0.5f + speedBar.getProgress() / 100.0f;
        status.setText(current.name() + " 朗读中…");
        current.speak(text, speed, listener);
    }

    private int dp(int v) {
        return (int) (v * getResources().getDisplayMetrics().density + 0.5f);
    }

    @Override protected void onDestroy() {
        if (female != null) female.release();
        if (male != null) male.release();
        if (system != null) system.release();
        super.onDestroy();
    }
}
