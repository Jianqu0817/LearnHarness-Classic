package org.learnharness.classic.net;

import static org.junit.Assert.*;

import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Test;

import java.util.List;

public class SearchTest {
    private static final String TITLE = "Attention Is All You Need";
    private static final String URL = "https://arxiv.org/abs/1706.03762";

    private static JSONObject hit(String title, String url, String kind, String date) throws Exception {
        return new JSONObject().put("title", title).put("url", url).put("kind", kind)
                .put("date", date).put("excerpt", "Passage");
    }

    @Test public void bareIdPrefixAndOfficialLinksResolveToTheRequestedVersion() {
        for (String input : List.of("1706.03762", "arXiv:1706.03762", URL, "https://arxiv.org/pdf/1706.03762.pdf")) {
            assertEquals("1706.03762", Search.arxivId(input));
        }
        assertEquals("1706.03762v2", Search.arxivId("https://arxiv.org/html/1706.03762v2#S1"));
        assertEquals("hep-th/9901001", Search.arxivId("arXiv: hep-th/9901001"));
        assertEquals("", Search.arxivId("https://arxiv.org.invalid/abs/1706.03762"));
        assertEquals("", Search.arxivId("2026.12"));
    }

    @Test public void idLookupsRejectNearbyPapersAndMismatchedVersions() throws Exception {
        String atom = """
                <feed xmlns="http://www.w3.org/2005/Atom">
                <entry><id>http://arxiv.org/abs/1706.03761v1</id><title>Other</title><summary>Other</summary></entry>
                <entry><id>http://arxiv.org/abs/1706.03762v7</id><title>Attention Is All You Need</title>
                <published>2017-06-12T17:57:34Z</published><updated>2023-08-02T00:00:00Z</updated>
                <summary>Original abstract.</summary></entry>
                </feed>
                """;
        List<JSONObject> result = Search.papers(atom, "1706.03762");
        assertEquals(1, result.size());
        assertEquals(URL + "v7", result.get(0).getString("url"));
        assertEquals("2017-06-12", result.get(0).getString("date"));
        assertEquals(1, Search.papers(atom, "1706.03762v7").size());
        assertTrue(Search.papers(atom, "1706.03762v1").isEmpty());
    }

    @Test public void originalAbstractOutranksSameTitleWikiAndNewerDerivativeWorks() throws Exception {
        JSONObject primary = hit(TITLE, URL + "v7", "abstract", "2017-06-12");
        JSONArray result = Search.merge("attention is all you need", List.of(
                List.of(hit("[1706.03762] " + TITLE, URL, "snippet", null)),
                List.of(hit(TITLE, "https://en.wikipedia.org/wiki/Attention_Is_All_You_Need", "snippet", null),
                        hit("All You Need Is Kill", "https://en.wikipedia.org/wiki/All_You_Need_Is_Kill", "snippet", null)),
                List.of(hit("Tool " + TITLE, "https://arxiv.org/abs/2604.21816", "abstract", "2026-04-23"), primary),
                List.of(hit(TITLE, "https://example.org/later-copy", "abstract", "2023-08-02"))));
        assertSame(primary, result.getJSONObject(0));
        assertEquals(2, result.length());
        assertEquals("snippet", result.getJSONObject(1).getString("kind"));
    }

    @Test public void ordinaryTopicKeepsBothWebAndAcademicSourcesNearTheTop() throws Exception {
        JSONObject web = hit("Dynamic programming examples", "https://example.org/tutorial", "snippet", null);
        JSONObject article = hit("Online Dynamic Programming", "https://arxiv.org/abs/1706.00834", "abstract", "2017-06-02");
        JSONArray result = Search.merge("dynamic programming", List.of(List.of(web), List.of(article)));
        assertSame(web, result.getJSONObject(0));
        assertSame(article, result.getJSONObject(1));
    }

    @Test public void exactArxivWebLinkDoesNotPromoteUnrelatedResultsDuringApiOutage() throws Exception {
        JSONObject link = hit("[1706.03762] " + TITLE, URL, "snippet", null);
        JSONArray result = Search.merge(TITLE, List.of(List.of(link),
                List.of(hit("All You Need Is Kill", "https://example.org/film", "snippet", null)),
                List.of(hit("Tool " + TITLE, "https://arxiv.org/abs/2604.21816", "abstract", "2026-04-23"))));
        assertEquals(1, result.length());
        assertSame(link, result.getJSONObject(0));
    }
}
