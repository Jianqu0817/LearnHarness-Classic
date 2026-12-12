package org.learnharness.classic.net;

import static org.junit.Assert.*;

import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;

import java.net.InetAddress;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;

import okhttp3.MediaType;
import okhttp3.ResponseBody;
import okhttp3.mockwebserver.MockResponse;
import okhttp3.mockwebserver.MockWebServer;
import okhttp3.mockwebserver.RecordedRequest;
import okhttp3.mockwebserver.SocketPolicy;

public class NetworkTest {
    private MockWebServer server;
    private JSONObject saved;
    private Network client;

    @Before public void start() throws Exception {
        server = new MockWebServer();
        server.start(InetAddress.getByName("127.0.0.1"), 0);
        saved = new JSONObject();
        client = new Network(new Settings.Store() {
            @Override public JSONObject read() { return saved; }
            @Override public void save(JSONObject config) { saved = config; }
            @Override public void clear() { saved = new JSONObject(); }
        }, id -> {
            assertEquals("figure", id);
            return new byte[] {1, 2, 3};
        });
    }

    @After public void stop() throws Exception { server.shutdown(); }

    private JSONObject form(String protocol) throws Exception {
        return new JSONObject().put("baseUrl", "http://127.0.0.1:" + server.getPort() + "/v1/").put("model", "main-model")
                .put("protocol", protocol).put("vision", "image-model");
    }

    private JSONObject prompt() throws Exception {
        return new JSONObject().put("system", "teach").put("messages", new JSONArray()
                .put(new JSONObject().put("role", "user").put("text", "question")));
    }

    @Test public void probeOnlyCommitsAfterTextAndActualTool() throws Exception {
        String text = "{\"choices\":[{\"message\":{\"content\":\"OK\"}}]}";
        server.enqueue(new MockResponse().setBody(text));
        server.enqueue(new MockResponse().setBody("""
            data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"name":"whiteboard_patch","arguments":"{\\"text\\":"}}]}}]}

            data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"\\"OK\\"}"}}]},"finish_reason":"tool_calls"}]}

            data: [DONE]

            """));
        JSONObject response = client.execute("config.test", form("openai"), null);
        assertTrue(response.getBoolean("ready"));
        assertTrue(response.has("latencyMs"));
        RecordedRequest first = server.takeRequest();
        assertEquals("/v1/chat/completions", first.getPath());
        assertNull(first.getHeader("Authorization"));
        assertFalse(new JSONObject(first.getBody().readUtf8()).has("tools"));
        JSONObject second = new JSONObject(server.takeRequest().getBody().readUtf8());
        assertEquals("whiteboard_patch", second.getJSONArray("tools").getJSONObject(0)
                .getJSONObject("function").getString("name"));
        server.enqueue(new MockResponse().setBody(text));
        server.enqueue(new MockResponse().setBody(text));
        Network.Failure fail = assertThrows(Network.Failure.class, () -> client.execute(
                "config.test", form("openai").put("model", "text-only"), null));
        assertTrue(fail.getMessage().contains("板书"));
        assertEquals("main-model", client.execute("config.get", new JSONObject(), null).getString("model"));
        assertFalse(client.execute("config.clear", new JSONObject(), null).getBoolean("ready"));
    }

    @Test public void credentialsAreEndpointScopedAndNeverPublic() throws Exception {
        JSONObject form = form("openai").put("baseUrl", "https://one.invalid/v1/");
        JSONObject initial = Settings.candidate(form.put("apiKey", "model-secret").put("searchKey", "web-secret"), saved);
        String view = Settings.view(initial).toString();
        assertFalse(view.contains("secret"));
        form.put("apiKey", "").put("searchKey", "");
        assertEquals("model-secret", Settings.candidate(form, initial).getString("apiKey"));
        assertEquals("", Settings.candidate(form.put("protocol", "anthropic"), initial).getString("apiKey"));
        form.put("protocol", "openai").put("baseUrl", "https://two.invalid/v1");
        assertEquals("", Settings.candidate(form, initial).getString("apiKey"));
        assertEquals("", Settings.candidate(form.put("searchUrl", "https://search.invalid"), initial).getString("searchKey"));
        assertThrows(Network.Failure.class, () -> Settings.candidate(form("openai").put("apiKey", "secret"), saved));
        assertThrows(Network.Failure.class, () -> Settings.candidate(form("openai").put("baseUrl", "http://not-local.invalid"), saved));
        assertThrows(Network.Failure.class, () -> Settings.candidate(form("openai").put("searchKey", "model-secret"), initial));
        assertEquals(0, server.getRequestCount());
    }

    @Test public void openAiFiltersSplitThoughtsAndSendsImageFromId() throws Exception {
        saved = Settings.candidate(form("openai"), saved);
        server.enqueue(new MockResponse().setBody("""
            data: {"choices":[{"delta":{"reasoning_content":"private","content":"A<th"}}]}

            data: {"choices":[{"delta":{"content":"ink>hidden</thi"}}]}

            data: {"choices":[{"delta":{"content":"nk>B"},"finish_reason":"stop"}]}

            data: [DONE]

            """));
        JSONObject request = prompt().put("slot", "vision");
        request.getJSONArray("messages").getJSONObject(0).put("image", "figure");
        StringBuilder stream = new StringBuilder();
        JSONObject reply = client.execute("model.complete", request, stream::append);
        assertEquals("AB", stream.toString());
        assertEquals("AB", reply.getString("text"));
        JSONObject body = new JSONObject(server.takeRequest().getBody().readUtf8());
        assertEquals("image-model", body.getString("model"));
        assertEquals("data:image/jpeg;base64,AQID", body.getJSONArray("messages").getJSONObject(1)
                .getJSONArray("content").getJSONObject(0).getJSONObject("image_url").getString("url"));
    }

    @Test public void blocksCredentialEchoAcrossEventsAndBeforeSearching() throws Exception {
        saved = Settings.candidate(form("openai").put("baseUrl", "https://one.invalid/v1")
                .put("apiKey", "model-secret"), saved);
        StringBuilder stream = new StringBuilder();
        Reply reply = new Reply(false, null, "model-secret", stream::append);
        try (ResponseBody body = ResponseBody.create("""
                data: {"choices":[{"delta":{"content":"visible model-"}}]}

                data: {"choices":[{"delta":{"content":"secret"}}]}

                data: [DONE]

                """, MediaType.get("text/event-stream"))) {
            assertThrows(Network.Failure.class, () -> reply.read(body));
        }
        assertEquals("visible ", stream.toString());
        JSONObject query = new JSONObject().put("query", "model-secret");
        assertTrue(assertThrows(Network.Failure.class, () -> client.execute("search", query, null))
                .getMessage().contains("停止外发"));
    }

    @Test public void claudeStreamsToolInputOnly() throws Exception {
        saved = Settings.candidate(form("anthropic"), saved);
        server.enqueue(new MockResponse().setBody("""
            event: content_block_delta
            data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":"private"}}

            data: {"type":"content_block_start","index":1,"content_block":{"type":"text","text":"hello"}}

            data: {"type":"content_block_start","index":2,"content_block":{"type":"tool_use","name":"write","input":{}}}

            data: {"type":"content_block_delta","index":2,"delta":{"type":"input_json_delta","partial_json":"{\\"value\\":3}"}}

            data: {"type":"message_stop"}

            """));
        JSONObject tool = new JSONObject().put("name", "write").put("schema", new JSONObject()).put("description", "write");
        StringBuilder stream = new StringBuilder();
        JSONObject result = client.execute("model.complete", prompt().put("tool", tool).put("slot", "cheap"), stream::append);
        assertEquals("hello", result.getString("text"));
        assertEquals("{\"value\":3}", stream.toString());
        assertEquals(3, result.getJSONObject("call").getJSONObject("args").getInt("value"));
        RecordedRequest request = server.takeRequest();
        assertEquals("/v1/messages", request.getPath());
        assertEquals("2023-06-01", request.getHeader("anthropic-version"));
        JSONObject body = new JSONObject(request.getBody().readUtf8());
        assertEquals("main-model", body.getString("model"));
        assertEquals("teach", body.getString("system"));
        assertTrue(body.getJSONArray("tools").getJSONObject(0).has("input_schema"));
    }

    @Test public void stopsDegenerateToolOutputBeforeTheTokenLimit() throws Exception {
        StringBuilder response = new StringBuilder("data: {\"type\":\"content_block_start\",\"index\":0,"
                + "\"content_block\":{\"type\":\"tool_use\",\"name\":\"assess_lesson\",\"input\":{}}}\n\n");
        for (int i = 0; i < 130; i++) {
            response.append("data: {\"type\":\"content_block_delta\",\"index\":0,"
                    + "\"delta\":{\"type\":\"input_json_delta\",\"partial_json\":\" \\t\"}}\n\n");
        }
        Reply reply = new Reply(true, "assess_lesson", "", null);
        try (ResponseBody body = ResponseBody.create(response.toString(), MediaType.get("text/event-stream"))) {
            assertTrue(assertThrows(Network.Failure.class, () -> reply.read(body)).getMessage().contains("空白"));
        }
    }

    @Test public void rejectsTruncationRedirectAndReplayWithoutLeakingServerErrors() throws Exception {
        saved = Settings.candidate(form("openai"), saved);
        server.enqueue(new MockResponse().setBody("data: {\"choices\":[{\"delta\":{\"content\":\"partial\"}}]}\n\n"));
        server.enqueue(new MockResponse().setResponseCode(307).setHeader("Location", server.url("/redirect")));
        server.enqueue(new MockResponse().setResponseCode(503).setHeader("Retry-After", "0").setBody("private"));
        server.enqueue(new MockResponse().setBody("{\"error\":{\"message\":\"private\"}}"));
        for (int count = 1; count <= 4; count++) {
            Network.Failure error = assertThrows(Network.Failure.class, () -> client.execute("model.complete", prompt(), null));
            assertFalse(error.getMessage().contains("private"));
            assertEquals(count, server.getRequestCount());
        }
    }

    @Test public void cancellationClosesAnInFlightCall() throws Exception {
        saved = Settings.candidate(form("openai"), saved);
        server.enqueue(new MockResponse().setSocketPolicy(SocketPolicy.NO_RESPONSE));
        CompletableFuture<String> error = CompletableFuture.supplyAsync(() -> {
            try {
                client.execute("model.complete", prompt(), null);
                return "completed";
            } catch (Exception e) {
                return e.getMessage();
            }
        });
        assertNotNull(server.takeRequest(3, TimeUnit.SECONDS));
        client.cancel();
        assertEquals("已取消。", error.get(3, TimeUnit.SECONDS));
    }

    @Test public void parsesDuckLinksAndRejectsAdsAndLocalPages() throws Exception {
        List<JSONObject> hits = Search.duckHits("""
            <div class='result'><a class='result__a' href='//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Fabc'>Title</a>
              <a class='result__snippet'>A <b>nice</b> result</a></div>
            <div class='result result--ad'><a class='result__a' href='https://example.org/ad'>AD</a><p class='result__snippet'>paid</p></div>
            <div class='result'><a class='result__a' href='http://127.0.0.1'>local</a><p class='result__snippet'>private</p></div>
            """);
        assertEquals(1, hits.size());
        assertEquals("https://example.org/abc", hits.get(0).getString("url"));
        assertEquals("A nice result", hits.get(0).getString("excerpt"));
        assertEquals("snippet", hits.get(0).getString("kind"));
    }
}
