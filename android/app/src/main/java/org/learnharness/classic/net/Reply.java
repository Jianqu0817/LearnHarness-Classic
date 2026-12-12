package org.learnharness.classic.net;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import org.json.JSONTokener;

import java.util.function.Consumer;

import okhttp3.ResponseBody;
import okio.BufferedSource;

/** One completion, one allowed tool. Only completed responses can return an action. */
final class Reply {
    private final boolean anthropic;
    private final String expected;
    private final Channel text;
    private final Channel arguments;
    private String toolName = "";
    private int toolIndex = -1;
    private boolean finished;
    private int blankRun;

    Reply(boolean anthropic, String expected, String key, Consumer<String> delta) {
        this.anthropic = anthropic;
        this.expected = expected;
        text = new Channel(key, expected == null ? delta : null);
        arguments = new Channel(key, expected == null ? null : delta);
    }

    JSONObject read(ResponseBody body) throws Exception {
        BufferedSource source = Network.bounded(body);
        String line;
        StringBuilder event = new StringBuilder();
        while ((line = source.readUtf8Line()) != null) {
            line = line.trim();
            if (line.startsWith("{")) {
                accept(new JSONObject(line + "\n" + source.readUtf8()));
                finished = true;
                break;
            }
            if (line.startsWith("data:")) {
                if (event.length() > 0) event.append('\n');
                event.append(line.substring(5).trim());
            } else if (line.isEmpty() && event.length() > 0) {
                if (dispatch(event)) break;
            }
        }
        if (event.length() > 0) dispatch(event);
        if (!finished) throw new Network.Failure("模型回复中断，未执行本轮操作。");
        String visible = text.finish();
        String input = arguments.finish();
        JSONObject result = new JSONObject().put("text", visible);
        if (toolIndex >= 0) {
            if (!toolName.equals(expected)) throw new Network.Failure("模型调用了本轮未提供的工具。");
            JSONObject args;
            try {
                JSONTokener json = new JSONTokener(input);
                Object value = json.nextValue();
                if (!(value instanceof JSONObject) || json.nextClean() != 0) throw new JSONException("invalid arguments");
                args = (JSONObject) value;
            } catch (JSONException e) {
                throw new Network.Failure("模型的工具参数不完整，未执行本轮操作。");
            }
            result.put("call", new JSONObject().put("name", expected).put("args", args));
        } else if (visible.trim().isEmpty()) {
            throw new Network.Failure("模型没有返回可用的正文或工具调用。");
        }
        return result;
    }

    private boolean dispatch(StringBuilder event) throws Exception {
        String data = event.toString();
        event.setLength(0);
        if (data.equals("[DONE]")) {
            finished = true;
            return true;
        }
        accept(new JSONObject(data));
        return anthropic && finished;
    }

    private void accept(JSONObject message) throws Exception {
        if (!message.isNull("error") || "error".equals(message.optString("type")))
            throw new Network.Failure("模型服务返回了错误，未执行本轮操作。");
        if (anthropic) claude(message);
        else openai(message);
    }

    private static void stopReason(String reason) throws Network.Failure {
        switch (reason) {
            case "length", "max_tokens", "model_context_window_exceeded" ->
                    throw new Network.Failure("模型回复超过长度限制，未执行本轮操作。");
            case "content_filter", "refusal" -> throw new Network.Failure("模型拒绝了本次请求。");
        }
    }

    private void startTool(int index, String name) throws Network.Failure {
        if (expected == null || index < 0 || (toolIndex >= 0 && toolIndex != index))
            throw new Network.Failure("模型未按本轮要求调用单个工具。");
        toolIndex = index;
        if (!name.isEmpty() && !name.equals(toolName)) toolName += name;
        if (!expected.startsWith(toolName)) throw new Network.Failure("模型调用了本轮未提供的工具。");
    }

    private void openai(JSONObject message) throws Exception {
        JSONArray choices = message.getJSONArray("choices");
        if (choices.length() == 0) return; // usage-only event
        JSONObject choice = choices.getJSONObject(0);
        String reason = Settings.field(choice, "finish_reason");
        stopReason(reason);
        if (!reason.isEmpty()) finished = true;
        JSONObject block = choice.optJSONObject("delta");
        if (block == null) block = choice.optJSONObject("message");
        if (block == null) return;
        if (block.opt("content") instanceof String) text.add(block.getString("content"));
        JSONArray tools = block.optJSONArray("tool_calls");
        if (tools == null) return;
        for (int i = 0; i < tools.length(); i++) {
            JSONObject call = tools.getJSONObject(i);
            JSONObject function = call.getJSONObject("function");
            startTool(call.optInt("index", i), Settings.field(function, "name"));
            if (!function.isNull("arguments")) appendArguments(function.get("arguments").toString());
        }
    }

    private void claude(JSONObject event) throws Exception {
        switch (event.optString("type")) {
            case "message" -> {
                stopReason(Settings.field(event, "stop_reason"));
                JSONArray blocks = event.getJSONArray("content");
                for (int i = 0; i < blocks.length(); i++) claudeBlock(blocks.getJSONObject(i), i, true);
            }
            case "content_block_start" -> claudeBlock(event.getJSONObject("content_block"), event.getInt("index"), false);
            case "content_block_delta" -> {
                JSONObject delta = event.getJSONObject("delta");
                switch (delta.getString("type")) {
                    case "text_delta" -> text.add(delta.getString("text"));
                    case "input_json_delta" -> {
                        if (toolIndex != event.getInt("index"))
                            throw new Network.Failure("工具参数与调用不匹配。");
                        appendArguments(delta.getString("partial_json"));
                    }
                }
            }
            case "message_delta" -> stopReason(Settings.field(event.getJSONObject("delta"), "stop_reason"));
            case "message_stop" -> finished = true;
        }
    }

    private void claudeBlock(JSONObject block, int index, boolean whole) throws Exception {
        switch (block.getString("type")) {
            case "text" -> text.add(block.getString("text"));
            case "tool_use" -> {
                startTool(index, block.getString("name"));
                JSONObject input = block.optJSONObject("input");
                if (input != null && (whole || input.length() > 0)) appendArguments(input.toString());
            }
        }
    }

    // A stalled tool stream can produce nothing but spaces and tabs until the token limit.
    private void appendArguments(String part) throws Network.Failure {
        for (int i = 0; i < part.length(); i++) {
            blankRun = Character.isWhitespace(part.charAt(i)) ? blankRun + 1 : 0;
            if (blankRun > 256) throw new Network.Failure("模型反复输出空白，已停止接收。本次结果未采用。");
        }
        arguments.add(part);
    }

    // Hold possible partial markers and credential echoes across event boundaries.
    private static final class Channel {
        private static final String[] TAGS = {"<think>", "</think>", "<internal>", "</internal>", "<thinking>", "</thinking>"};
        private final String key;
        private final Consumer<String> delta;
        private final StringBuilder visible = new StringBuilder();
        private String pending = "";
        private int depth;

        Channel(String key, Consumer<String> delta) {
            this.key = key;
            this.delta = delta;
        }

        void add(String chunk) throws Network.Failure {
            String data = pending + chunk;
            pending = "";
            int before = visible.length();
            outer: for (int i = 0; i < data.length();) {
                if (data.charAt(i) == '<') {
                    for (String tag : TAGS) {
                        int count = Math.min(tag.length(), data.length() - i);
                        if (!data.regionMatches(true, i, tag, 0, count)) continue;
                        if (count < tag.length()) {
                            pending = data.substring(i);
                            break outer;
                        }
                        depth = tag.charAt(1) == '/' ? Math.max(0, depth - 1) : depth + 1;
                        i += count;
                        continue outer;
                    }
                }
                if (depth == 0) {
                    if (!key.isEmpty() && data.regionMatches(i, key, 0, Math.min(key.length(), data.length() - i))) {
                        if (data.length() - i >= key.length()) throw new Network.Failure("服务回复包含密钥，已拦截。");
                        pending = data.substring(i);
                        break;
                    }
                    visible.append(data.charAt(i));
                }
                i++;
            }
            if (delta != null && visible.length() > before) delta.accept(visible.substring(before));
        }

        String finish() {
            if (depth == 0 && !pending.isEmpty()) {
                visible.append(pending);
                if (delta != null) delta.accept(pending);
            }
            return visible.toString();
        }
    }
}
