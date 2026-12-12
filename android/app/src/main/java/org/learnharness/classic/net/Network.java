package org.learnharness.classic.net;

import android.content.Context;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.io.InterruptedIOException;
import java.util.HashSet;
import java.util.Set;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.Consumer;

import javax.net.ssl.SSLException;

import okhttp3.Call;
import okhttp3.MediaType;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.RequestBody;
import okhttp3.Response;
import okhttp3.ResponseBody;
import okio.Buffer;
import okio.BufferedSource;
import okio.ForwardingSource;
import okio.Okio;

/** Only sanitized failures and public configuration cross the native bridge. */
public final class Network {
    public interface ImageSource {
        byte[] jpeg(String id) throws Exception;
    }

    static final class Failure extends IOException {
        Failure(String message) { super(message); }
    }

    // Also stop protocol-level replays such as a 503 with Retry-After: 0.
    private static final OkHttpClient MODEL = new OkHttpClient.Builder()
            .followRedirects(false).followSslRedirects(false).retryOnConnectionFailure(false)
            .addNetworkInterceptor(chain -> {
                if (chain.request().tag(AtomicBoolean.class).getAndSet(true))
                    throw new Failure("服务要求重发请求，已停止。");
                return chain.proceed(chain.request());
            })
            .connectTimeout(15, TimeUnit.SECONDS).readTimeout(90, TimeUnit.SECONDS)
            .callTimeout(240, TimeUnit.SECONDS).build();
    private static final OkHttpClient SEARCH = MODEL.newBuilder().callTimeout(12, TimeUnit.SECONDS).build();

    private final Settings.Store store;
    private final ImageSource images;
    private final AtomicReference<Job> model = new AtomicReference<>();
    private final AtomicReference<Job> search = new AtomicReference<>();

    public Network(Context context, ImageSource images) {
        this(new Settings.Encrypted(context), images);
    }

    Network(Settings.Store store, ImageSource images) {
        this.store = store;
        this.images = images;
    }

    public void cancel() {
        Job job = model.get();
        if (job != null) job.cancel();
        cancelSearch();
    }

    public void cancelSearch() {
        Job job = search.get();
        if (job != null) job.cancel();
    }

    public JSONObject execute(String op, JSONObject args, Consumer<String> onDelta) throws Exception {
        boolean lookingUp = "search".equals(op);
        AtomicReference<Job> active = lookingUp ? search : model;
        Job job = new Job(lookingUp ? SEARCH : MODEL);
        try {
            if ("config.get".equals(op)) return Settings.view(store.read());
            if (!active.compareAndSet(null, job)) throw new Failure("上一次请求尚未结束。");
            if ("config.clear".equals(op)) {
                cancelSearch();
                store.clear();
                return Settings.view(new JSONObject());
            }
            JSONObject config = store.read();
            switch (op) {
                case "config.test":
                    return testAndSave(job, Settings.candidate(args, config));
                case "model.complete":
                    if (!config.has("model")) throw new Failure("请先连接主模型。");
                    return Model.complete(job, config, args, images, onDelta);
                case "search":
                    return Search.lookup(job, config, Settings.field(args, "query"));
                default:
                    throw new Failure("不支持的网络操作。");
            }
        } catch (Exception e) {
            if (job.cancelled) throw new Failure("已取消。");
            if (e instanceof Failure) throw e;
            if (e instanceof SSLException) throw new Failure("无法验证服务的 HTTPS 连接。");
            if (e instanceof InterruptedIOException) throw new Failure("服务响应超时，请检查网络或稍后再试。");
            if (e instanceof JSONException) throw new Failure("请求或返回内容格式不正确，请检查接口协议。");
            throw new Failure("无法完成请求，请检查网络及服务地址。");
        } finally {
            active.compareAndSet(job, null);
        }
    }

    private JSONObject testAndSave(Job job, JSONObject config) throws Exception {
        long start = System.nanoTime();
        JSONObject probe = new JSONObject().put("maxTokens", 1024);
        probe.put("messages", new JSONArray().put(new JSONObject().put("role", "user").put("text", "请用文字回复 OK。")));
        Model.complete(job, config, probe, images, null);
        JSONObject schema = new JSONObject().put("type", "object")
                .put("properties", new JSONObject().put("text", new JSONObject().put("type", "string")))
                .put("required", new JSONArray().put("text"));
        probe.put("tool", new JSONObject().put("name", "whiteboard_patch")
                .put("description", "把 text 写到板书上。").put("schema", schema));
        probe.put("messages", new JSONArray().put(new JSONObject().put("role", "user")
                .put("text", "请只调用一次 whiteboard_patch 工具，text 参数必须是 OK，不要输出文字。")));
        JSONObject reply = Model.complete(job, config, probe, images, null);
        JSONObject call = reply.optJSONObject("call");
        if (call == null || !"OK".equalsIgnoreCase(Settings.field(call.getJSONObject("args"), "text")))
            throw new Failure("文字已连通，但板书工具调用未通过。请换用支持工具调用的主模型。");
        job.check();
        long latency = (System.nanoTime() - start) / 1_000_000L;
        store.save(config);
        return Settings.view(config).put("latencyMs", latency);
    }

    static RequestBody json(JSONObject payload) {
        return RequestBody.create(payload.toString(), MediaType.get("application/json; charset=utf-8"));
    }

    static BufferedSource bounded(ResponseBody body) {
        return Okio.buffer(new ForwardingSource(body.source()) {
            private long bytes;

            @Override public long read(Buffer sink, long count) throws IOException {
                long read = super.read(sink, count);
                bytes += read;
                if (bytes > 4 * 1024 * 1024) throw new Failure("服务回复过大，已停止读取。");
                return read;
            }
        });
    }

    interface Reader<T> {
        T read(ResponseBody body) throws Exception;
    }

    /** All calls in one operation, including parallel search sources, share a stop signal. */
    static final class Job {
        private final OkHttpClient client;
        private final Set<Call> calls = new HashSet<>();
        private volatile boolean cancelled;

        Job(OkHttpClient client) {
            this.client = client;
        }

        synchronized void cancel() {
            cancelled = true;
            for (Call call : calls) call.cancel();
        }

        void check() throws Failure {
            if (cancelled) throw new Failure("已取消。");
        }

        <T> T send(Request.Builder request, Reader<T> reader) throws Exception {
            Call call = client.newCall(request.tag(AtomicBoolean.class, new AtomicBoolean()).build());
            synchronized (this) {
                check();
                calls.add(call);
            }
            try (Response response = call.execute()) {
                if (!response.isSuccessful()) throw status(response.code());
                T result = reader.read(response.body());
                check();
                return result;
            } finally {
                synchronized (this) { calls.remove(call); }
            }
        }

        private Failure status(int code) {
            String hint = switch (code) {
                case 400, 422 -> "请检查协议、模型名称和工具或图片支持。";
                case 401, 403 -> "请检查密钥和访问权限。";
                case 402 -> "请检查服务账户余额。";
                case 404 -> "请检查服务地址和模型名称。";
                case 413 -> "内容过长，请缩短文字或压缩图片。";
                case 429 -> "已达到请求或用量上限。";
                default -> code >= 300 && code < 400 ? "不跟随跳转，请直接填写最终接口地址。" : "请稍后再试。";
            };
            return new Failure("服务返回 HTTP " + code + "。" + hint);
        }
    }
}
