package org.learnharness.classic.net;

import android.content.Context;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;

import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.security.KeyStore;
import java.util.Arrays;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

import okhttp3.HttpUrl;

final class Settings {
    interface Store {
        JSONObject read() throws Exception;
        void save(JSONObject settings) throws Exception;
        void clear() throws Exception;
    }

    private static final String[] FIELDS = {"baseUrl", "protocol", "model", "strong", "cheap", "vision", "searchUrl"};

    static String field(JSONObject value, String name) {
        Object raw = value.opt(name);
        return raw instanceof String ? ((String) raw).trim() : "";
    }

    static JSONObject view(JSONObject config) throws Exception {
        JSONObject result = new JSONObject();
        for (String key : FIELDS) result.put(key, field(config, key));
        if (!config.has("protocol")) result.put("protocol", "openai");
        return result.put("ready", config.has("model"))
                .put("hasKey", !field(config, "apiKey").isEmpty())
                .put("hasSearchKey", !field(config, "searchKey").isEmpty());
    }

    static JSONObject candidate(JSONObject form, JSONObject previous) throws Exception {
        JSONObject config = new JSONObject();
        for (String key : FIELDS) config.put(key, field(form, key));
        String protocol = config.getString("protocol");
        if (!protocol.equals("openai") && !protocol.equals("anthropic"))
            throw new Network.Failure("请选择 OpenAI 或 Anthropic 协议。");
        if (config.getString("model").isEmpty()) throw new Network.Failure("请填写主模型名称。");

        String base = endpoint(config.getString("baseUrl"));
        config.put("baseUrl", base);
        boolean sameService = base.equals(field(previous, "baseUrl")) && protocol.equals(field(previous, "protocol"));
        String key = field(form, "apiKey");
        if (key.isEmpty() && sameService) key = field(previous, "apiKey");
        if (form.optBoolean("deleteApiKey")) key = "";
        if (base.startsWith("http:") && !key.isEmpty())
            throw new Network.Failure("本机 HTTP 模型不能使用密钥，请清空密钥。");

        String search = config.getString("searchUrl");
        String searchKey = field(form, "searchKey");
        if (form.optBoolean("deleteSearchKey")) searchKey = "";
        else if (!search.isEmpty()) {
            if (!searchKey.isEmpty()) throw new Network.Failure("请在 SearXNG 地址和 Tavily 密钥之间二选一。");
        } else if (searchKey.isEmpty()) searchKey = field(previous, "searchKey");
        if (!search.isEmpty()) config.put("searchUrl", endpoint(search));
        if (!searchKey.isEmpty() && (searchKey.equals(key) || searchKey.equals(field(previous, "apiKey"))))
            throw new Network.Failure("请使用独立的 Tavily 搜索密钥，不能填模型密钥。");
        for (String name : FIELDS) {
            String value = field(config, name);
            if ((!key.isEmpty() && value.contains(key)) || (!searchKey.isEmpty() && value.contains(searchKey)))
                throw new Network.Failure("请把密钥放在专用输入框，不要写入地址或模型名称。");
        }
        return config.put("apiKey", key).put("searchKey", searchKey);
    }

    private static String endpoint(String raw) throws Network.Failure {
        HttpUrl url = HttpUrl.parse(raw);
        if (url == null || !url.username().isEmpty() || !url.password().isEmpty()
                || url.query() != null || url.fragment() != null || raw.contains("\\"))
            throw new Network.Failure("请填写完整的服务地址，不要包含账号、密钥、查询参数或片段。");
        if (!url.isHttps() && !url.host().equals("localhost") && !url.host().equals("127.0.0.1"))
            throw new Network.Failure("服务地址须使用 HTTPS，只有本机回环地址可用 HTTP。");
        return url.toString().replaceFirst("/+$", "");
    }

    static final class Encrypted implements Store {
        private static final String ALIAS = "learnharness.network.v1";
        private static final String PROVIDER = "AndroidKeyStore";
        private final File file;
        private final File pending;

        Encrypted(Context context) {
            file = new File(context.getNoBackupFilesDir(), "network.v1");
            pending = new File(file.getParentFile(), "network.v1.tmp");
        }

        private KeyStore keys() throws Exception {
            KeyStore store = KeyStore.getInstance(PROVIDER);
            store.load(null);
            return store;
        }

        @Override public synchronized JSONObject read() throws Network.Failure {
            if (!file.exists()) return new JSONObject();
            try {
                byte[] bytes = Files.readAllBytes(file.toPath());
                Cipher aes = Cipher.getInstance("AES/GCM/NoPadding");
                aes.init(Cipher.DECRYPT_MODE, keys().getKey(ALIAS, null),
                        new GCMParameterSpec(128, Arrays.copyOf(bytes, 12)));
                return new JSONObject(new String(aes.doFinal(bytes, 12, bytes.length - 12), StandardCharsets.UTF_8));
            } catch (Exception e) {
                throw new Network.Failure("无法解密本机配置。请清除配置并重新连接模型。");
            }
        }

        @Override public synchronized void save(JSONObject config) throws Network.Failure {
            try {
                SecretKey key = (SecretKey) keys().getKey(ALIAS, null);
                if (key == null) {
                    KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, PROVIDER);
                    generator.init(new KeyGenParameterSpec.Builder(ALIAS,
                            KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                            .setKeySize(256).build());
                    key = generator.generateKey();
                }
                Cipher aes = Cipher.getInstance("AES/GCM/NoPadding");
                aes.init(Cipher.ENCRYPT_MODE, key);
                byte[] ciphertext = aes.doFinal(config.toString().getBytes(StandardCharsets.UTF_8));
                try (FileOutputStream out = new FileOutputStream(pending)) {
                    out.write(aes.getIV());
                    out.write(ciphertext);
                    out.getFD().sync();
                }
                Files.move(pending.toPath(), file.toPath(), StandardCopyOption.ATOMIC_MOVE,
                        StandardCopyOption.REPLACE_EXISTING);
            } catch (Exception e) {
                throw new Network.Failure("模型验证通过，但本机未能加密保存。请检查设备存储和安全设置。");
            }
        }

        @Override public synchronized void clear() throws Network.Failure {
            try {
                Files.deleteIfExists(file.toPath());
                Files.deleteIfExists(pending.toPath());
                keys().deleteEntry(ALIAS);
            } catch (Exception e) {
                throw new Network.Failure("本机配置未能完全清除，请再试一次。");
            }
        }
    }
}
