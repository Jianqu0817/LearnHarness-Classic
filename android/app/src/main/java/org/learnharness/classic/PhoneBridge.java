package org.learnharness.classic;

import android.content.Context;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.speech.tts.Voice;
import android.webkit.WebResourceResponse;

import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.core.content.FileProvider;

import org.json.JSONException;
import org.json.JSONObject;
import org.learnharness.classic.library.Library;
import org.learnharness.classic.net.Network;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.IOException;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.Collections;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

/** An origin-checked, asynchronous message port. Never accepts filesystem paths from JS. */
final class PhoneBridge {
    // Serializing writes across activity recreations keeps the last accepted draft authoritative.
    private static final ExecutorService DISK = Executors.newSingleThreadExecutor();
    private static Library shelf;
    private static synchronized Library library(Context context) {
        if (shelf == null) shelf = new Library(context);
        return shelf;
    }
    private final MainActivity activity;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Library library;
    private final Network network;
    private final ExecutorService requests = Executors.newFixedThreadPool(2);
    private final ActivityResultLauncher<String[]> open;
    private final ActivityResultLauncher<String> create;
    private final ActivityResultLauncher<Uri> camera;
    private Reply picker;
    private String pickerOp;
    private File capture;
    private Uri captureUri;
    private Uri inspected;
    private TextToSpeech speech;
    private Reply reading;
    private boolean speakingReady;
    private volatile boolean closed;

    PhoneBridge(MainActivity activity) {
        this.activity = activity;
        library = library(activity);
        network = new Network(activity.getApplicationContext(), this::jpeg);
        open = activity.registerForActivityResult(new ActivityResultContracts.OpenDocument(), this::picked);
        create = activity.registerForActivityResult(new ActivityResultContracts.CreateDocument("application/zip"), this::picked);
        camera = activity.registerForActivityResult(new ActivityResultContracts.TakePicture(),
                success -> picked(success ? captureUri : null));
    }

    private final class Reply {
        final String id;
        final Consumer<String> proxy;
        Reply(String id, Consumer<String> proxy) {
            this.id = id;
            this.proxy = proxy;
        }

        void send(String key, Object value) {
            try {
                String json = new JSONObject().put("id", id).put(key, value == null ? JSONObject.NULL : value).toString();
                main.post(() -> { if (!closed) proxy.accept(json); });
            } catch (JSONException impossible) { throw new IllegalArgumentException(impossible); }
        }

        void error(Exception failure) {
            // Only the library and network adapters produce user-safe IOExceptions.
            send("error", failure instanceof IOException && failure.getMessage() != null
                    ? failure.getMessage() : "操作未完成，请检查文件或输入。");
        }
    }

    void receive(String json, Consumer<String> proxy) {
        if (closed || json == null) return;
        final JSONObject message;
        try { message = new JSONObject(json); }
        catch (JSONException invalid) { return; }
        Reply reply = new Reply(message.optString("id"), proxy);
        String op = message.optString("op");
        JSONObject args = message.optJSONObject("args");
        if (args == null) { reply.send("error", "缺少操作参数。"); return; }
        switch (op) {
            case "config.get", "config.clear", "config.test", "model.complete", "search" ->
                    requests.execute(() -> {
                        if (closed) return;
                        try {
                            reply.send("result", network.execute(op, args, part -> reply.send("delta", part)));
                        } catch (Exception e) { reply.error(e); }
                    });
            case "cancel", "cancel.search" -> {
                if ("cancel".equals(op)) network.cancel(); else network.cancelSearch();
                reply.send("result", true);
            }
            case "library.load", "library.save", "material.read", "material.remove",
                    "backup.restore", "backup.cancel" -> DISK.execute(() -> storage(op, args, reply));
            case "material.import", "material.capture", "backup.export", "backup.inspect" -> choose(op, reply);
            case "open" -> {
                if (activity.openExternal(Uri.parse(args.optString("url")))) reply.send("result", true);
                else reply.send("error", "未找到能打开此链接的浏览器。");
            }
            case "theme" -> {
                if (args.optBoolean("legacyHint")) {
                    // Device-only UI state. Never add this flag to a transferable lesson backup.
                    var prefs = activity.getPreferences(Context.MODE_PRIVATE);
                    boolean first = !prefs.getBoolean("oldWebViewNotice", false);
                    if (first) prefs.edit().putBoolean("oldWebViewNotice", true).apply();
                    reply.send("result", first);
                } else {
                    main.post(() -> activity.theme(args.optBoolean("dark")));
                    reply.send("result", true);
                }
            }
            case "haptic" -> {
                main.post(() -> activity.haptic(args.optString("style", "light")));
                reply.send("result", true);
            }
            case "speak" -> speak(args.optString("text"), reply);
            case "quiet" -> { quiet(); reply.send("result", true); }
            default -> reply.send("error", "不支持此操作。");
        }
    }

    private void storage(String op, JSONObject args, Reply reply) {
        try {
            Object result = true;
            switch (op) {
                case "library.load" -> result = library.load();
                case "library.save" -> library.save(args.getJSONObject("data"));
                case "material.read" -> result = library.read(args.getString("id"), args.getInt("page"));
                case "material.remove" -> library.remove(args.getString("id"));
                case "backup.cancel" -> { library.cancelRestore(); inspected = null; }
                case "backup.restore" -> {
                    if (inspected == null) throw new IOException("请重新选择并检查要恢复的备份。");
                    result = library.restore(inspected);
                    inspected = null;
                }
            }
            reply.send("result", result);
        } catch (Exception e) { reply.error(e); }
    }

    private void choose(String op, Reply reply) {
        if (picker != null) { reply.send("error", "请先完成文件选择。"); return; }
        picker = reply;
        pickerOp = op;
        try {
            switch (op) {
                case "material.import" -> open.launch(new String[]{
                        "application/pdf", "image/jpeg", "image/png", "image/webp", "text/*"});
                case "material.capture" -> {
                    File dir = new File(activity.getCacheDir(), "capture");
                    if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException();
                    capture = File.createTempFile("photo-", ".jpg", dir);
                    String time = LocalDateTime.now().format(DateTimeFormatter.ofPattern("yyyy-MM-dd HH.mm.ss"));
                    captureUri = FileProvider.getUriForFile(activity, activity.getPackageName() + ".photo",
                            capture, "拍题 " + time + ".jpg");
                    camera.launch(captureUri);
                }
                case "backup.export" -> create.launch("LearnHarness-" + java.time.LocalDate.now() + ".zip");
                case "backup.inspect" -> open.launch(new String[]{"application/zip", "application/x-zip-compressed",
                        "application/octet-stream"});
            }
        } catch (Exception e) {
            if (capture != null) capture.delete();
            capture = null;
            captureUri = null;
            picker = null;
            reply.send("error", "material.capture".equals(op)
                    ? "无法启动相机，请改用导入照片。" : "无法打开系统文件选择器。");
        }
    }

    private void picked(Uri uri) {
        Reply reply = picker;
        if (reply == null) return;
        String op = pickerOp;
        File temp = capture;
        capture = null;
        captureUri = null;
        picker = null;
        DISK.execute(() -> {
            try {
                if (uri == null) { reply.send("result", null); return; }
                switch (op) {
                    case "material.capture", "material.import" -> reply.send("result", library.importFile(uri));
                    case "backup.export" -> { library.exportTo(uri); reply.send("result", true); }
                    case "backup.inspect" -> {
                        inspected = null;
                        JSONObject backup = library.inspect(uri);
                        inspected = uri;
                        reply.send("result", backup);
                    }
                }
            } catch (Exception e) { reply.error(e); }
            finally { if (temp != null) temp.delete(); }
        });
    }

    private byte[] jpeg(String key) throws Exception {
        String[] parts = key.split(":", 2);
        return library.jpeg(parts[0], parts.length == 1 ? 1 : Integer.parseInt(parts[1]));
    }

    WebResourceResponse image(String path) {
        try {
            String[] parts = path.split("/");
            if (parts.length != 2) return null;
            byte[] bytes = library.jpeg(parts[0], Integer.parseInt(parts[1]));
            return new WebResourceResponse("image/jpeg", null, 200, "OK",
                    Collections.singletonMap("Cache-Control", "no-store"), new ByteArrayInputStream(bytes));
        } catch (Exception unavailable) { return null; }
    }

    private void speak(String text, Reply reply) {
        quiet();
        reading = reply;
        if (speakingReady) {
            read(text, reply);
            return;
        }
        speech = new TextToSpeech(activity.getApplicationContext(), status -> main.post(() -> {
            if (closed || reading != reply || speech == null) return;
            if (status == TextToSpeech.SUCCESS && speech.getVoices() != null) {
                for (Voice voice : speech.getVoices()) {
                    if (!voice.isNetworkConnectionRequired()
                            && Locale.CHINESE.getLanguage().equals(voice.getLocale().getLanguage())
                            && speech.setVoice(voice) == TextToSpeech.SUCCESS) {
                        speech.setOnUtteranceProgressListener(new UtteranceProgressListener() {
                            @Override public void onStart(String id) {}
                            @Override public void onDone(String id) { main.post(() -> completeRead(id, null)); }
                            @Override public void onStop(String id, boolean interrupted) { onDone(id); }
                            @Override public void onError(String id) {
                                main.post(() -> completeRead(id, "本机语音未能完成朗读。"));
                            }
                        });
                        speakingReady = true;
                        read(text, reply);
                        return;
                    }
                }
            }
            speech.shutdown();
            speech = null;
            completeRead(reply.id, "未找到离线中文语音，请在系统文字转语音设置中安装。");
        }));
    }

    private void read(String text, Reply reply) {
        if (!activity.hasWindowFocus() || speech.speak(text, TextToSpeech.QUEUE_FLUSH, null, reply.id)
                != TextToSpeech.SUCCESS) completeRead(reply.id, "本机语音暂不可用。");
    }

    private void completeRead(String id, String error) {
        if (reading == null || !reading.id.equals(id)) return;
        if (error != null) reading.send("error", error); else reading.send("result", true);
        reading = null;
    }

    void quiet() {
        if (reading == null) return;
        if (speakingReady) speech.stop();
        else if (speech != null) {
            speech.shutdown();
            speech = null;
        }
        completeRead(reading.id, null);
    }

    void close() {
        closed = true;
        network.cancel();
        requests.shutdownNow();
        if (speech != null) speech.shutdown();
        DISK.execute(() -> { if (inspected != null) library.cancelRestore(); });
    }
}
