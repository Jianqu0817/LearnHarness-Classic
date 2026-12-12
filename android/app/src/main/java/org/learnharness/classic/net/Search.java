package org.learnharness.classic.net;

import org.json.JSONArray;
import org.json.JSONObject;
import org.jsoup.Jsoup;
import org.jsoup.nodes.Element;
import org.jsoup.parser.Parser;

import java.text.Normalizer;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.TreeMap;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import okhttp3.HttpUrl;
import okhttp3.Request;

/** Query provider indexes only. Never fetch arbitrary links returned by a search engine. */
final class Search {
    private static final Pattern TERMS = Pattern.compile("[\\p{L}\\p{N}_-]+");
    private static final Pattern HAN = Pattern.compile("[\\u3400-\\u9fff]");
    private static final Pattern ARXIV_ID = Pattern.compile(
            "(?i)^(?:arxiv\\s*[:：]\\s*|(?:https?://)?(?:www\\.|export\\.)?arxiv\\.org/(?:abs|pdf|html)/)?"
                    + "((?:[0-9]{4}\\.[0-9]{4,5}|[a-z][a-z.-]+/[0-9]{7})(?:v[0-9]+)?)(?:\\.pdf)?/?(?:[?#].*)?$");
    private static final String ARXIV_API = "https://export.arxiv.org/api/query";
    private static final Pattern PAPER_LABEL = Pattern.compile("^\\[[^\\]]+\\]\\s*");
    private static final String DDG = "https://html.duckduckgo.com/html/";
    private final Network.Job job;
    private final String query;

    private Search(Network.Job job, String query) {
        this.job = job;
        this.query = query;
    }

    static JSONObject lookup(Network.Job job, JSONObject config, String query) throws Exception {
        String modelKey = Settings.field(config, "apiKey");
        String key = Settings.field(config, "searchKey");
        if ((!modelKey.isEmpty() && query.contains(modelKey)) || (!key.isEmpty() && query.contains(key)))
            throw new Network.Failure("检索词中含有密钥，已停止外发。");
        query = query.replaceFirst("(?i)^(?:请|帮我|麻烦|\\s)*(?:联网|上网|搜索|检索|查一下|查找|search\\b|look up\\b|\\s)+[：:]?", "").trim();
        query = query.replaceFirst("^论文\\s*(?=[a-zA-Z《“\"])", "")
                .replaceFirst("^[《“\"](.+)[》”\"]$", "$1").trim();
        if (query.isEmpty() || query.length() > 400) throw new Network.Failure("请输入 1 至 400 字的检索词。");
        Search search = new Search(job, query);
        String id = arxivId(query);
        if (!id.isEmpty()) {
            // Never fetch the submitted link itself or send an identifier to paid search.
            List<JSONObject> paper = papers(search.get(ARXIV_API, "id_list", id), id);
            if (paper.isEmpty()) throw new Network.Failure("arXiv 没有返回对应编号和版本的摘要，请核对论文编号。");
            return new JSONObject().put("hits", new JSONArray().put(paper.get(0)));
        }
        String url = Settings.field(config, "searchUrl");
        List<Callable<List<JSONObject>>> sources = new ArrayList<>();
        if (url.isEmpty() && key.isEmpty()) {
            sources.add(search::duck);
            sources.add(search::wiki);
        } else {
            sources.add(() -> search.custom(url, key));
        }
        sources.add(search::arxiv);
        sources.add(search::openAlex);

        ExecutorService pool = Executors.newFixedThreadPool(sources.size());
        List<List<JSONObject>> batches = new ArrayList<>();
        String phrase = normalized(query);
        String warning = "";
        try {
            List<Future<List<JSONObject>>> results = pool.invokeAll(sources);
            job.check();
            for (int i = 0; i < results.size(); i++) {
                try {
                    List<JSONObject> batch = results.get(i).get();
                    batch.sort(Comparator.comparingInt(hit -> rank(hit, phrase)));
                    batches.add(batch);
                } catch (ExecutionException failure) {
                    if (i == 0 && (!url.isEmpty() || !key.isEmpty())) {
                        warning = (url.isEmpty() ? "Tavily" : "SearXNG") + " 检索失败。";
                        if (failure.getCause() instanceof Network.Failure) warning += failure.getCause().getMessage();
                    } else if (warning.isEmpty()) warning = "部分检索服务暂不可用。";
                }
            }
        } finally {
            pool.shutdownNow();
        }
        JSONArray hits = merge(query, batches);
        if (hits.length() == 0) {
            String hint = warning.isEmpty() ? "请换用更具体的关键词或英文术语。" : warning + "请检查网络与检索设置。";
            throw new Network.Failure("未找到可引用的资料。" + hint);
        }
        JSONObject result = new JSONObject().put("hits", hits);
        if (!warning.isEmpty()) result.put("warning", warning);
        return result;
    }

    private static String normalized(String title) {
        return Normalizer.normalize(title, Normalizer.Form.NFKC).toLowerCase(Locale.ROOT)
                .replaceAll("[^\\p{L}\\p{N}]", "");
    }

    private static int rank(JSONObject hit, String phrase) {
        String title = normalized(PAPER_LABEL.matcher(hit.optString("title")).replaceFirst(""));
        if (title.equals(phrase)) return 0;
        if (title.contains(phrase)) return 1;
        return 2;
    }

    static JSONArray merge(String query, List<List<JSONObject>> batches) throws Exception {
        String phrase = normalized(query);
        List<JSONObject> exact = new ArrayList<>();
        List<JSONObject> ordered = new ArrayList<>();
        boolean namedPaper = false;
        for (List<JSONObject> batch : batches) {
            for (JSONObject hit : batch) {
                if (rank(hit, phrase) != 0) continue;
                boolean abstractHit = "abstract".equals(hit.optString("kind"));
                if (abstractHit) exact.add(hit);
                // A matching arXiv link is still useful when its API is rate-limited.
                if (!arxivId(hit.getString("url")).isEmpty() || (abstractHit && query.split("\\s+").length >= 3))
                    namedPaper = true;
            }
        }
        // Prefer the earliest dated primary abstract, before deduplicating wiki or HTML hits.
        exact.sort(Comparator.comparing(hit -> hit.optString("date", "9999")));
        ordered.addAll(exact);
        // Keep source diversity within the four slots used by the classroom.
        for (int i = 0; i < 4; i++) {
            for (List<JSONObject> batch : batches) {
                if (i >= batch.size()) continue;
                JSONObject hit = batch.get(i);
                if (namedPaper && (rank(hit, phrase) == 2 || "abstract".equals(hit.getString("kind")))) continue;
                ordered.add(hit);
            }
        }
        JSONArray hits = new JSONArray();
        Set<String> seenUrls = new HashSet<>();
        Set<String> seenTitles = new HashSet<>();
        for (JSONObject hit : ordered) {
            String url = hit.getString("url");
            String id = arxivId(url);
            String location = id.isEmpty() ? url : "arxiv:" + id.replaceFirst("v[0-9]+$", "");
            String title = hit.getString("kind") + ":" + normalized(hit.getString("title"));
            if (seenUrls.add(location) && seenTitles.add(title)) hits.put(hit);
        }
        return hits;
    }

    private String fetch(Request.Builder request) throws Exception {
        request.header("User-Agent", "LearnHarness-Classic/0.4.0 (Android; academic search)");
        return job.send(request, body -> Network.bounded(body).readUtf8());
    }

    private String get(String base, String... params) throws Exception {
        HttpUrl.Builder url = HttpUrl.get(base).newBuilder();
        for (int i = 0; i < params.length; i += 2) url.addQueryParameter(params[i], params[i + 1]);
        return fetch(new Request.Builder().url(url.build()));
    }

    private List<JSONObject> custom(String url, String key) throws Exception {
        String data;
        if (url.isEmpty()) {
            JSONObject payload = new JSONObject().put("query", query).put("max_results", 4)
                    .put("include_published_date", true).put("search_depth", "basic");
            data = fetch(new Request.Builder().url("https://api.tavily.com/search")
                    .header("Authorization", "Bearer " + key).post(Network.json(payload)));
            if (data.contains(key)) throw new Network.Failure("服务回复包含密钥，已拦截。");
        } else {
            data = get(url.endsWith("/search") ? url : url + "/search", "q", query, "format", "json");
        }
        JSONArray rows = new JSONObject(data).getJSONArray("results");
        List<JSONObject> hits = new ArrayList<>();
        for (int i = 0; i < rows.length() && hits.size() < 4; i++) {
            JSONObject row = rows.getJSONObject(i);
            String date = Settings.field(row, url.isEmpty() ? "published_date" : "publishedDate");
            add(hits, Settings.field(row, "title"), Settings.field(row, "url"),
                    Settings.field(row, "content"), date, "snippet");
        }
        return hits;
    }

    private List<JSONObject> duck() throws Exception {
        return duckHits(get(DDG, "q", query));
    }

    static List<JSONObject> duckHits(String html) throws Exception {
        List<JSONObject> hits = new ArrayList<>();
        for (Element row : Jsoup.parse(html, DDG).select(".result:not(.result--ad)")) {
            Element link = row.selectFirst(".result__a");
            Element excerpt = row.selectFirst(".result__snippet");
            if (link == null || excerpt == null) continue;
            HttpUrl target = HttpUrl.parse(link.absUrl("href"));
            if (target == null) continue;
            String url = target.host().endsWith("duckduckgo.com") ? target.queryParameter("uddg") : target.toString();
            if (url != null) add(hits, link.text(), url, excerpt.text(), "", "snippet");
            if (hits.size() == 4) break;
        }
        return hits;
    }

    private List<JSONObject> wiki() throws Exception {
        String origin = HAN.matcher(query).find() ? "https://zh.wikipedia.org" : "https://en.wikipedia.org";
        String data = get(origin + "/w/rest.php/v1/search/page", "q", query, "limit", "3");
        JSONArray rows = new JSONObject(data).getJSONArray("pages");
        List<JSONObject> hits = new ArrayList<>();
        for (int i = 0; i < rows.length(); i++) {
            JSONObject row = rows.getJSONObject(i);
            String url = HttpUrl.get(origin + "/wiki/").newBuilder().addPathSegment(row.getString("key")).build().toString();
            add(hits, row.getString("title"), url, Jsoup.parse(Settings.field(row, "excerpt")).text(), "", "snippet");
        }
        return hits;
    }

    private List<JSONObject> arxiv() throws Exception {
        List<String> terms = new ArrayList<>();
        Matcher matcher = TERMS.matcher(query);
        while (matcher.find()) terms.add(matcher.group());
        if (terms.isEmpty()) return new ArrayList<>();
        String expression;
        if (!HAN.matcher(query).find() && terms.size() > 1) {
            // ANDing title words independently can bury the original paper beneath spin-offs.
            expression = "ti:\"" + String.join(" ", terms) + "\"";
        } else {
            List<String> broad = new ArrayList<>();
            for (String term : terms) {
                if (!HAN.matcher(term).find()) broad.add("all:\"" + term + "\"");
                if (broad.size() == 8) break;
            }
            if (broad.isEmpty()) return new ArrayList<>();
            expression = String.join(" AND ", broad);
        }
        return papers(get(ARXIV_API, "search_query", expression, "max_results", "5", "sortBy", "relevance"), "");
    }

    static String arxivId(String query) {
        Matcher match = ARXIV_ID.matcher(query);
        return match.matches() ? match.group(1).toLowerCase(Locale.ROOT) : "";
    }

    static List<JSONObject> papers(String atom, String requested) throws Exception {
        List<JSONObject> hits = new ArrayList<>();
        for (Element entry : Jsoup.parse(atom, "", Parser.xmlParser()).select("entry")) {
            String url = entry.select("id").text().replaceFirst("^http://", "https://");
            String id = arxivId(url);
            if (!url.startsWith("https://arxiv.org/abs/") || id.isEmpty()) continue;
            if (!requested.isEmpty() && !requested.equals(id)
                    && !requested.equals(id.replaceFirst("v[0-9]+$", ""))) continue;
            add(hits, entry.select("title").text(), url, entry.select("summary").text(),
                    entry.select("published").text(), "abstract");
        }
        return hits;
    }

    private List<JSONObject> openAlex() throws Exception {
        String data = get("https://api.openalex.org/works", "search", query, "per_page", "3",
                "select", "title,doi,id,publication_date,abstract_inverted_index", "filter", "is_retracted:false,has_abstract:true");
        JSONArray rows = new JSONObject(data).getJSONArray("results");
        List<JSONObject> hits = new ArrayList<>();
        for (int i = 0; i < rows.length(); i++) {
            JSONObject row = rows.getJSONObject(i);
            JSONObject index = row.optJSONObject("abstract_inverted_index");
            if (index == null) continue;
            TreeMap<Integer, String> words = new TreeMap<>();
            for (var keys = index.keys(); keys.hasNext();) {
                String word = keys.next();
                JSONArray positions = index.getJSONArray(word);
                for (int j = 0; j < positions.length(); j++) words.put(positions.getInt(j), word);
            }
            String doi = Settings.field(row, "doi");
            add(hits, Settings.field(row, "title"), doi.isEmpty() ? Settings.field(row, "id") : doi,
                    String.join(" ", words.values()), Settings.field(row, "publication_date"), "abstract");
        }
        return hits;
    }

    private static void add(List<JSONObject> hits, String title, String rawUrl, String excerpt, String date,
                            String kind) throws Exception {
        HttpUrl url = HttpUrl.parse(rawUrl);
        if (title.isEmpty() || excerpt.isEmpty() || url == null || !url.username().isEmpty() || !url.password().isEmpty()
                || url.port() != HttpUrl.defaultPort(url.scheme()) || !url.host().contains(".")
                || url.host().matches("[0-9.]+|.*\\.(local|localhost|internal)")) return;
        JSONObject hit = new JSONObject().put("title", title.substring(0, Math.min(240, title.length())))
                .put("url", url.toString()).put("kind", kind)
                .put("excerpt", excerpt.substring(0, Math.min(2400, excerpt.length())));
        if (date.matches("\\d{4}-\\d{2}-\\d{2}.*")) hit.put("date", date.substring(0, 10));
        hits.add(hit);
    }
}
