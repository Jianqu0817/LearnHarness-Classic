package org.learnharness.classic.net;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.Base64;
import java.util.function.Consumer;

import okhttp3.HttpUrl;
import okhttp3.Request;

final class Model {
    static JSONObject complete(Network.Job job, JSONObject config, JSONObject args,
                               Network.ImageSource images, Consumer<String> onDelta) throws Exception {
        boolean anthropic = "anthropic".equals(config.getString("protocol"));
        String base = config.getString("baseUrl");
        String key = Settings.field(config, "apiKey");
        String slot = Settings.field(args, "slot");
        String model = switch (slot) {
            case "strong", "cheap", "vision" -> Settings.field(config, slot);
            case "", "main" -> "";
            default -> throw new Network.Failure("未知的模型用途。");
        };
        if (model.isEmpty()) model = config.getString("model");

        HttpUrl url = url(base, anthropic);
        Request.Builder request = new Request.Builder().url(url);
        if (anthropic) {
            request.header("anthropic-version", "2023-06-01");
            if (!key.isEmpty()) request.header("x-api-key", key);
        } else if (!key.isEmpty()) {
            request.header("Authorization", "Bearer " + key);
        }

        JSONObject payload = new JSONObject().put("model", model).put("stream", true);
        // Match ProviderRegistry.get_fast_provider(): GLM counts reasoning against max_tokens.
        if (anthropic && ("api.z.ai".equals(url.host()) || "open.bigmodel.cn".equals(url.host()))
                && url.encodedPath().endsWith("/anthropic/v1/messages")
                && model.matches("(?i)glm-5\\.(3(-flash)?|4)")) {
            payload.put("output_config", new JSONObject().put("effort", "low"));
        }
        String tokenField = !anthropic && url.host().equals("api.openai.com") ? "max_completion_tokens" : "max_tokens";
        payload.put(tokenField, args.optInt("maxTokens", 4096));
        JSONArray messages = new JSONArray();
        String system = Settings.field(args, "system");
        if (!system.isEmpty()) {
            if (anthropic) payload.put("system", system);
            else messages.put(new JSONObject().put("role", "system").put("content", system));
        }
        JSONArray input = args.getJSONArray("messages");
        if (input.length() == 0) throw new Network.Failure("请先输入对话内容。");
        for (int i = 0; i < input.length(); i++) {
            job.check();
            JSONObject message = input.getJSONObject(i);
            String role = message.getString("role");
            if (!role.equals("user") && !role.equals("assistant"))
                throw new Network.Failure("对话角色无效。");
            String text = message.optString("text", "");
            String image = Settings.field(message, "image");
            Object content = text;
            if (!image.isEmpty()) {
                JSONArray blocks = new JSONArray().put(imageBlock(images, image, anthropic));
                if (!text.isEmpty()) blocks.put(new JSONObject().put("type", "text").put("text", text));
                content = blocks;
            }
            messages.put(new JSONObject().put("role", role).put("content", content));
        }
        payload.put("messages", messages);

        JSONObject tool = args.optJSONObject("tool");
        String expected = null;
        if (tool != null) {
            expected = tool.getString("name");
            JSONObject definition = new JSONObject().put("name", expected)
                    .put("description", tool.getString("description"))
                    .put(anthropic ? "input_schema" : "parameters", tool.getJSONObject("schema"));
            if (!anthropic) definition = new JSONObject().put("type", "function").put("function", definition);
            payload.put("tools", new JSONArray().put(definition));
        }
        Reply reply = new Reply(anthropic, expected, key, onDelta);
        return job.send(request.post(Network.json(payload)), reply::read);
    }

    private static HttpUrl url(String base, boolean anthropic) {
        String path = HttpUrl.get(base).encodedPath();
        if (anthropic) {
            if (path.endsWith("/v1/messages")) return HttpUrl.get(base);
            return HttpUrl.get(base + (path.endsWith("/v1") ? "/messages" : "/v1/messages"));
        }
        if (path.endsWith("/chat/completions")) return HttpUrl.get(base);
        return HttpUrl.get(base + (path.equals("/") ? "/v1" : "") + "/chat/completions");
    }

    private static JSONObject imageBlock(Network.ImageSource images, String id, boolean anthropic) throws Exception {
        String data;
        try {
            byte[] jpeg = images.jpeg(id);
            if (jpeg == null || jpeg.length == 0) throw new Network.Failure("图片为空。");
            data = Base64.getEncoder().encodeToString(jpeg);
        } catch (Exception e) {
            throw new Network.Failure("无法读取本机图片，请重新导入。");
        }
        if (anthropic) {
            JSONObject source = new JSONObject().put("type", "base64").put("media_type", "image/jpeg").put("data", data);
            return new JSONObject().put("type", "image").put("source", source);
        }
        return new JSONObject().put("type", "image_url")
                .put("image_url", new JSONObject().put("url", "data:image/jpeg;base64," + data));
    }
}
