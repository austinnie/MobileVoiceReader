package com.austinnie.mobilevoicereader;

import android.content.Context;
import android.content.res.AssetManager;
import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioTrack;

import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Sherpa-ONNX v2 / Piper 中文克隆音色引擎（female / male 各一份模型）。
 *
 * 用反射调用 AAR 里的 Kotlin API（com.k2fsa.sherpa.onnx.*），这样：
 * - 没有 AAR 时工程仍能编译、运行，自动系统 TTS 兜底；
 * - 放入官方 AAR（v2.0.4 static-link）+ 模型包后即真合成。
 *
 * 官方 Kotlin API（sherpa-onnx/kotlin-api/Tts.kt）：
 *   OfflineTtsVitsModelConfig(model, lexicon, tokens, dataDir(ignored), ...)
 *   OfflineTtsModelConfig(vits, ..., numThreads, debug, provider)
 *   OfflineTtsConfig(model, ruleFsts, ruleFars, maxNumSentences, silenceScale)
 *   OfflineTts(assetManager, config).generate(text, sid, speed)
 *     -> GeneratedAudio(samples: FloatArray, sampleRate: Int)
 *   OfflineTts.free()
 * 中文 Piper 包：lexicon.txt + ruleFsts=phone.fst,date.fst,number.fst，
 * dataDir/espeak-ng-data 在 v2 已忽略，不传。
 */
public final class SherpaTtsEngine implements TtsEngine {
    private final Context context;
    private final String voice;
    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private final AtomicInteger generation = new AtomicInteger();

    private Object tts;              // com.k2fsa.sherpa.onnx.OfflineTts
    private volatile AudioTrack track;
    private volatile boolean released;

    public SherpaTtsEngine(Context context, String voice) {
        this.context = context.getApplicationContext();
        this.voice = voice;
    }

    @Override public String name() {
        return ModelChecker.voiceLabel(voice) + "克隆音色（Sherpa）";
    }

    @Override public boolean isReady() {
        return ModelChecker.sherpaAarPresent()
                && ModelChecker.missingRequired(context, voice).isEmpty();
    }

    @Override public String notReadyReason() {
        if (!ModelChecker.sherpaAarPresent()) {
            return "缺 Sherpa-ONNX AAR：python tools\\download_sherpa_aar.py 后重新打包";
        }
        List<String> missing = ModelChecker.missingRequired(context, voice);
        if (!missing.isEmpty()) {
            return ModelChecker.voiceLabel(voice) + "缺模型文件 " + missing
                    + "：训练导出后 package --voice " + voice;
        }
        return "";
    }

    @Override public void speak(String text, float speed, Listener listener) {
        if (!isReady()) {
            listener.onError(notReadyReason());
            return;
        }
        final int gen = generation.incrementAndGet();
        stopTrack();
        executor.execute(() -> {
            try {
                Object engine = ensureEngine();
                String[] parts = text.split("(?<=[。！？!?；;\\n])");
                boolean any = false;
                for (String part : parts) {
                    String s = part.trim();
                    if (s.isEmpty()) continue;
                    if (gen != generation.get() || released) return;
                    any = true;
                    listener.onStatus(name() + " 合成中…");
                    Object audio = call(engine, "generate",
                            new Class<?>[]{String.class, int.class, float.class},
                            s, 0, speed);
                    float[] samples = readSamples(audio);
                    int sampleRate = readSampleRate(audio);
                    if (samples == null || samples.length == 0 || sampleRate <= 0) {
                        throw new IllegalStateException("Sherpa 返回空音频");
                    }
                    if (gen != generation.get() || released) return;
                    listener.onStatus(name() + " 朗读中…");
                    play(samples, sampleRate, gen);
                }
                if (!any) {
                    listener.onError("没有可朗读的文字");
                } else if (gen == generation.get() && !released) {
                    listener.onDone();
                }
            } catch (Throwable e) {
                if (gen == generation.get() && !released) {
                    listener.onError(name() + " 失败: " + rootMessage(e));
                }
            }
        });
    }

    @Override public void stop() {
        generation.incrementAndGet();
        stopTrack();
    }

    @Override public void release() {
        released = true;
        stop();
        executor.shutdownNow();
        synchronized (this) {
            if (tts != null) {
                try {
                    call(tts, "free", new Class<?>[0]);
                } catch (Throwable ignored) {
                    try {
                        call(tts, "release", new Class<?>[0]);
                    } catch (Throwable ignored2) {
                    }
                }
                tts = null;
            }
        }
    }

    // ------------------------------------------------------------ engine ----

    private synchronized Object ensureEngine() throws Exception {
        if (tts != null) return tts;
        String dir = ModelChecker.modelDir(voice);
        ClassLoader cl = getClass().getClassLoader();

        Object vits = newConfig(Class.forName(
                "com.k2fsa.sherpa.onnx.OfflineTtsVitsModelConfig", true, cl));
        setProp(vits, "model", dir + "/model.onnx");
        setProp(vits, "lexicon", dir + "/lexicon.txt");
        setProp(vits, "tokens", dir + "/tokens.txt");
        setProp(vits, "noiseScale", 0.667f);
        setProp(vits, "noiseScaleW", 0.8f);
        setProp(vits, "lengthScale", 1.0f);

        Object model = newConfig(Class.forName(
                "com.k2fsa.sherpa.onnx.OfflineTtsModelConfig", true, cl));
        setProp(model, "vits", vits);
        setProp(model, "numThreads", 2);
        setProp(model, "debug", false);
        setProp(model, "provider", "cpu");

        Object config = newConfig(Class.forName(
                "com.k2fsa.sherpa.onnx.OfflineTtsConfig", true, cl));
        setProp(config, "model", model);
        setProp(config, "ruleFsts",
                dir + "/phone.fst," + dir + "/date.fst," + dir + "/number.fst");
        setProp(config, "ruleFars", "");
        setProp(config, "maxNumSentences", 1);
        setProp(config, "silenceScale", 0.2f);

        Class<?> ttsClass = Class.forName(
                "com.k2fsa.sherpa.onnx.OfflineTts", true, cl);
        Constructor<?> ctor = ttsClass.getConstructor(
                AssetManager.class, config.getClass());
        tts = ctor.newInstance(context.getAssets(), config);
        return tts;
    }

    /**
     * 实例化 Kotlin data class（参数全有默认值）：
     * 优先无参构造，其次 Kotlin 合成的默认参数构造
     * （末参 DefaultConstructorMarker + mask 全 1 = 全用默认值），
     * 最后全参构造填类型默认值。
     */
    private static Object newConfig(Class<?> cls) throws Exception {
        try {
            Constructor<?> c = cls.getDeclaredConstructor();
            c.setAccessible(true);
            return c.newInstance();
        } catch (NoSuchMethodException ignored) {
        }
        for (Constructor<?> c : cls.getDeclaredConstructors()) {
            Class<?>[] types = c.getParameterTypes();
            if (types.length >= 2
                    && types[types.length - 1].getName()
                            .endsWith("DefaultConstructorMarker")
                    && types[types.length - 2] == int.class) {
                Object[] args = new Object[types.length];
                for (int i = 0; i < types.length - 2; i++) {
                    args[i] = defaultValue(types[i]);
                }
                args[types.length - 2] = (1 << (types.length - 2)) - 1;
                args[types.length - 1] = null;
                c.setAccessible(true);
                return c.newInstance(args);
            }
        }
        Constructor<?> best = null;
        for (Constructor<?> c : cls.getDeclaredConstructors()) {
            if (best == null
                    || c.getParameterCount() > best.getParameterCount()) {
                best = c;
            }
        }
        if (best == null) throw new IllegalStateException("无构造器: " + cls);
        Class<?>[] types = best.getParameterTypes();
        Object[] args = new Object[types.length];
        for (int i = 0; i < types.length; i++) args[i] = defaultValue(types[i]);
        best.setAccessible(true);
        return best.newInstance(args);
    }

    private static Object defaultValue(Class<?> t) {
        if (t == String.class) return "";
        if (t == int.class || t == Integer.class) return 0;
        if (t == long.class || t == Long.class) return 0L;
        if (t == float.class || t == Float.class) return 0f;
        if (t == double.class || t == Double.class) return 0d;
        if (t == boolean.class || t == Boolean.class) return false;
        return null;
    }

    private static void setProp(Object obj, String name, Object value)
            throws Exception {
        String setter = "set" + Character.toUpperCase(name.charAt(0))
                + name.substring(1);
        for (Method m : obj.getClass().getMethods()) {
            if (m.getName().equals(setter) && m.getParameterCount() == 1
                    && wrap(m.getParameterTypes()[0])
                            .isAssignableFrom(wrap(value.getClass()))) {
                m.invoke(obj, value);
                return;
            }
        }
        Field f = obj.getClass().getDeclaredField(name);
        f.setAccessible(true);
        f.set(obj, value);
    }

    private static Class<?> wrap(Class<?> t) {
        if (!t.isPrimitive()) return t;
        if (t == int.class) return Integer.class;
        if (t == long.class) return Long.class;
        if (t == float.class) return Float.class;
        if (t == double.class) return Double.class;
        if (t == boolean.class) return Boolean.class;
        return t;
    }

    private static Object call(Object obj, String name, Class<?>[] types,
                               Object... args) throws Exception {
        Method m = obj.getClass().getMethod(name, types);
        return m.invoke(obj, args);
    }

    private static float[] readSamples(Object audio) throws Exception {
        try {
            Object v = call(audio, "getSamples", new Class<?>[0]);
            if (v instanceof float[]) return (float[]) v;
        } catch (NoSuchMethodException ignored) {
        }
        Field f = audio.getClass().getDeclaredField("samples");
        f.setAccessible(true);
        Object v = f.get(audio);
        return v instanceof float[] ? (float[]) v : null;
    }

    private static int readSampleRate(Object audio) throws Exception {
        try {
            Object v = call(audio, "getSampleRate", new Class<?>[0]);
            if (v instanceof Number) return ((Number) v).intValue();
        } catch (NoSuchMethodException ignored) {
        }
        Field f = audio.getClass().getDeclaredField("sampleRate");
        f.setAccessible(true);
        return f.getInt(audio);
    }

    private static String rootMessage(Throwable e) {
        Throwable t = e;
        while (t instanceof InvocationTargetException
                && ((InvocationTargetException) t).getTargetException() != null) {
            t = ((InvocationTargetException) t).getTargetException();
        }
        String m = t.getMessage();
        return t.getClass().getSimpleName() + (m == null ? "" : ": " + m);
    }

    // ----------------------------------------------------------- playback ----

    private void play(float[] samples, int sampleRate, int gen) {
        int minBuf = AudioTrack.getMinBufferSize(sampleRate,
                AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_FLOAT);
        int buf = Math.max(minBuf, 8192);
        AudioTrack at = new AudioTrack.Builder()
                .setAudioAttributes(new AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                        .build())
                .setAudioFormat(new AudioFormat.Builder()
                        .setEncoding(AudioFormat.ENCODING_PCM_FLOAT)
                        .setSampleRate(sampleRate)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                        .build())
                .setBufferSizeInBytes(buf)
                .setTransferMode(AudioTrack.MODE_STREAM)
                .build();
        track = at;
        try {
            at.play();
            int offset = 0;
            while (offset < samples.length
                    && gen == generation.get() && !released) {
                int n = Math.min(4096, samples.length - offset);
                int written = at.write(samples, offset, n,
                        AudioTrack.WRITE_BLOCKING);
                if (written < 0) break;
                offset += written;
            }
            // write 只是入队，等播放头走完（或被 stop 打断）
            while (gen == generation.get() && !released
                    && at.getPlaybackHeadPosition() < offset) {
                try {
                    Thread.sleep(50);
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                    break;
                }
            }
        } finally {
            if (track == at) track = null;
            try {
                at.pause();
                at.flush();
                at.stop();
            } catch (IllegalStateException ignored) {
            }
            at.release();
        }
    }

    private void stopTrack() {
        AudioTrack at = track;
        if (at != null) {
            try {
                at.pause();
                at.flush();
            } catch (IllegalStateException ignored) {
            }
        }
    }
}
