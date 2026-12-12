package org.learnharness.classic.library;

import org.json.JSONArray;
import org.json.JSONObject;
import org.json.JSONTokener;

import java.io.BufferedOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.util.HashSet;
import java.util.Set;
import java.util.UUID;
import java.util.regex.Pattern;
import java.util.zip.CheckedInputStream;
import java.util.zip.CRC32;
import java.util.zip.Deflater;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;
import java.util.zip.ZipOutputStream;

/** Private, flat directories. Only an atomic pointer change publishes a restored library. */
final class Shelf {
    static final int MIB = 1024 * 1024;
    private static final int MAX_DATA = 16 * MIB;
    private static final int MAX_MANIFEST = 2 * MIB;
    private static final int MAX_TOTAL = 1024 * MIB;
    private static final int MAX_ITEMS = 1000;
    private static final Pattern ID = Pattern.compile("[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}");
    private static final String MANIFEST = "manifest.json";
    private static final String DATA = "data.json";

    static final class Problem extends IOException {
        Problem(String message) { super(message); }
    }

    interface PageCounter {
        int count(File file, String kind) throws Exception;
    }

    private final File root;
    private final File pointer;
    private final PageCounter pages;
    private File current;
    private String inspectedUri;

    Shelf(File root, PageCounter pages) {
        this.root = root;
        this.pointer = new File(root, "active");
        this.pages = pages;
    }

    private File active() throws Exception {
        if (current == null) {
            String slot = pointer.exists() ? new String(Files.readAllBytes(pointer.toPath()), StandardCharsets.UTF_8) : "a";
            if (!slot.equals("a") && !slot.equals("b")) throw new Problem("无法读取本机学习库。");
            File dir = new File(root, slot);
            Files.createDirectories(dir.toPath());
            current = dir;
            // Reclaim an interrupted inspection or a previous slot left after a commit.
            clear(inactive());
            new File(root, "inspect.zip").delete();
        }
        return current;
    }

    private File inactive() {
        return new File(root, current.getName().equals("a") ? "b" : "a");
    }

    private static void clear(File dir) {
        File[] entries = dir.listFiles();
        if (entries != null) {
            for (File file : entries) file.delete();
        }
        dir.delete();
    }

    private static void atomicWrite(File file, byte[] bytes) throws IOException {
        File temp = new File(file.getParentFile(), "write.tmp");
        try {
            try (FileOutputStream out = new FileOutputStream(temp)) {
                out.write(bytes);
                out.getFD().sync();
            }
            Files.move(temp.toPath(), file.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
        } finally {
            temp.delete();
        }
    }

    private static long copy(InputStream input, File file, long limit) throws IOException {
        byte[] buffer = new byte[65536];
        long total = 0;
        try (FileOutputStream out = new FileOutputStream(file)) {
            int n;
            while ((n = input.read(buffer)) != -1) {
                total += n;
                if (total > limit) throw new Problem("文件过大，当前上限为 " + limit / MIB + " MiB。");
                out.write(buffer, 0, n);
            }
            out.getFD().sync();
        }
        if (total == 0) throw new Problem("文件为空，请重新选择。");
        return total;
    }

    private static int fileLimit(String kind) throws Problem {
        switch (kind) {
            case "pdf": return 128 * MIB;
            case "image": return 32 * MIB;
            case "text": return 4 * MIB;
            default: throw new Problem("支持 PDF、JPG、PNG、WebP、TXT 和 Markdown。");
        }
    }

    private static JSONObject json(File file, int limit) throws Exception {
        if (file.length() > limit) throw new Problem("学习数据超过容量上限。");
        ByteBuffer bytes = ByteBuffer.wrap(Files.readAllBytes(file.toPath()));
        JSONTokener tokens = new JSONTokener(StandardCharsets.UTF_8.newDecoder().decode(bytes).toString());
        JSONObject result = new JSONObject(tokens);
        if (tokens.nextClean() != 0) throw new Problem("学习数据格式错误。");
        return result;
    }

    private static void validateData(JSONObject data) throws Problem {
        if (!Integer.valueOf(1).equals(data.opt("version")) || data.optJSONArray("courses") == null
                || data.optJSONObject("profile") == null || data.optJSONObject("prefs") == null) {
            throw new Problem("学习数据版本不兼容或内容不完整。");
        }
    }

    void save(JSONObject data) throws Exception {
        validateData(data);
        byte[] bytes = data.toString().getBytes(StandardCharsets.UTF_8);
        if (bytes.length > MAX_DATA) throw new Problem("学习记录已超过 16 MiB，未保存。");
        atomicWrite(new File(active(), DATA), bytes);
    }

    private static JSONArray inventory(File dir) throws Exception {
        File file = new File(dir, MANIFEST);
        if (!file.exists()) return new JSONArray();
        JSONObject manifest = json(file, MAX_MANIFEST);
        if (!Integer.valueOf(1).equals(manifest.opt("version"))) throw new Problem("不支持此备份版本。");
        JSONArray items = manifest.getJSONArray("materials");
        if (items.length() > MAX_ITEMS) throw new Problem("材料数量超过 1000 份。");
        Set<String> ids = new HashSet<>();
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.getJSONObject(i);
            String id = item.getString("id");
            String title = item.getString("title");
            if (!ID.matcher(id).matches() || !ids.add(id) || !(item.get("title") instanceof String)
                    || title.trim().isEmpty() || title.length() > 256 || item.length() != 5
                    || !(item.get("pages") instanceof Integer) || item.getInt("pages") < 1
                    || !(item.get("size") instanceof Integer) || item.getInt("size") < 1
                    || item.getInt("size") > fileLimit(item.getString("kind"))) {
                throw new Problem("材料清单错误，无法读取。");
            }
        }
        totalBytes(items);
        return items;
    }

    private static long totalBytes(JSONArray items) throws Exception {
        long bytes = 0;
        for (int i = 0; i < items.length(); i++) bytes += items.getJSONObject(i).getLong("size");
        if (bytes > MAX_TOTAL) throw new Problem("学习材料总量超过 1 GiB。");
        return bytes;
    }

    private static byte[] manifest(JSONArray items) throws Exception {
        return new JSONObject().put("version", 1).put("materials", items).toString().getBytes(StandardCharsets.UTF_8);
    }

    private static JSONObject snapshot(File dir) throws Exception {
        File file = new File(dir, DATA);
        JSONObject result = new JSONObject().put("materials", inventory(dir));
        if (!file.exists()) return result.put("data", JSONObject.NULL);
        JSONObject data = json(file, MAX_DATA);
        validateData(data);
        return result.put("data", data);
    }

    JSONObject load() throws Exception {
        return snapshot(active());
    }

    JSONObject add(InputStream source, String title, String kind) throws Exception {
        File dir = active();
        JSONArray items = inventory(dir);
        if (items.length() >= MAX_ITEMS) throw new Problem("材料已达 1000 份，请先整理。");
        String id = UUID.randomUUID().toString();
        File file = new File(dir, id);
        boolean committed = false;
        try {
            long size = copy(source, file, fileLimit(kind));
            if (size + totalBytes(items) > MAX_TOTAL) throw new Problem("学习材料总量将超过 1 GiB。");
            int count = pages.count(file, kind);
            if (count < 1) throw new Problem("材料没有可读页面。");
            JSONObject item = new JSONObject().put("id", id).put("kind", kind).put("title", title)
                    .put("size", size).put("pages", count);
            items.put(item);
            atomicWrite(new File(dir, MANIFEST), manifest(items));
            committed = true;
            return item;
        } finally {
            if (!committed) file.delete();
        }
    }

    private static int find(JSONArray items, String id) throws Exception {
        for (int i = 0; i < items.length(); i++) {
            if (items.getJSONObject(i).getString("id").equals(id)) return i;
        }
        throw new Problem("找不到这份材料，请重新导入。");
    }

    String kind(String id, int page) throws Exception {
        JSONArray items = inventory(active());
        JSONObject item = items.getJSONObject(find(items, id));
        if (page < 1 || page > item.getInt("pages")) throw new Problem("页码超出材料范围。");
        return item.getString("kind");
    }

    File file(String id) throws Exception {
        if (!ID.matcher(id).matches()) throw new Problem("无效的材料编号。");
        return new File(active(), id);
    }

    void remove(String id) throws Exception {
        JSONArray items = inventory(active());
        items.remove(find(items, id));
        atomicWrite(new File(current, MANIFEST), manifest(items));
        file(id).delete();
    }

    void exportTo(OutputStream output) throws Exception {
        File dir = active();
        if (!new File(dir, DATA).isFile()) throw new Problem("请先保存学习记录，再导出备份。");
        JSONArray items = snapshot(dir).getJSONArray("materials");
        try (ZipOutputStream zip = new ZipOutputStream(new BufferedOutputStream(output))) {
            zip.setLevel(Deflater.BEST_SPEED);
            zip.putNextEntry(new ZipEntry(MANIFEST));
            zip.write(manifest(items));
            zip.putNextEntry(new ZipEntry(DATA));
            Files.copy(new File(dir, DATA).toPath(), zip);
            for (int i = 0; i < items.length(); i++) {
                JSONObject item = items.getJSONObject(i);
                String id = item.getString("id");
                zip.putNextEntry(new ZipEntry("materials/" + id));
                if (Files.copy(file(id).toPath(), zip) != item.getLong("size")) {
                    throw new Problem("材料文件不完整，备份未完成。");
                }
            }
        }
    }

    private static void extract(ZipFile zip, String name, File target, long limit) throws Exception {
        // Names are built here from validated IDs; never resolve a path supplied by the ZIP.
        ZipEntry entry = zip.getEntry(name);
        if (entry == null || !entry.getName().equals(name) || entry.getSize() > limit) {
            throw new Problem("备份缺少文件或大小不符。");
        }
        try (CheckedInputStream input = new CheckedInputStream(zip.getInputStream(entry), new CRC32())) {
            long length = copy(input, target, limit);
            if (length != entry.getSize() || input.getChecksum().getValue() != entry.getCrc()) {
                throw new Problem("备份校验失败，文件可能已损坏。");
            }
        }
    }

    JSONObject inspect(String uri, InputStream source) throws Exception {
        active();
        discard();
        File archive = new File(root, "inspect.zip");
        File stage = inactive();
        try {
            copy(source, archive, (long) MAX_TOTAL + MAX_DATA + MAX_MANIFEST + 4 * MIB);
            Files.createDirectory(stage.toPath());
            JSONObject summary;
            try (ZipFile zip = new ZipFile(archive)) {
                extract(zip, MANIFEST, new File(stage, MANIFEST), MAX_MANIFEST);
                extract(zip, DATA, new File(stage, DATA), MAX_DATA);
                summary = snapshot(stage);
                JSONArray items = summary.getJSONArray("materials");
                if (zip.size() != items.length() + 2) throw new Problem("备份文件与清单不符。");
                for (int i = 0; i < items.length(); i++) {
                    JSONObject item = items.getJSONObject(i);
                    String id = item.getString("id");
                    File file = new File(stage, id);
                    extract(zip, "materials/" + id, file, item.getLong("size"));
                    if (file.length() != item.getLong("size")
                            || pages.count(file, item.getString("kind")) != item.getInt("pages")) {
                        throw new Problem("备份中的材料与清单不符。");
                    }
                }
                summary.put("version", 1).put("count", items.length()).put("bytes", totalBytes(items));
            }
            inspectedUri = uri;
            return summary;
        } finally {
            archive.delete();
            if (inspectedUri == null) clear(stage);
        }
    }

    JSONObject restore(String uri) throws Exception {
        if (inspectedUri == null || !inspectedUri.equals(uri)) throw new Problem("请先重新选择并检查备份。");
        File stage = inactive();
        JSONObject result = snapshot(stage);
        if (result.isNull("data") || !new File(stage, MANIFEST).isFile()) {
            throw new Problem("暂存的备份已失效，请重新选择。");
        }
        JSONArray items = result.getJSONArray("materials");
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.getJSONObject(i);
            if (new File(stage, item.getString("id")).length() != item.getLong("size")) {
                throw new Problem("暂存的备份不完整，请重新选择。");
            }
        }
        File old = current;
        atomicWrite(pointer, stage.getName().getBytes(StandardCharsets.UTF_8));
        current = stage;
        inspectedUri = null;
        clear(old);
        return result;
    }

    void discard() {
        if (inspectedUri != null) clear(inactive());
        inspectedUri = null;
    }
}
