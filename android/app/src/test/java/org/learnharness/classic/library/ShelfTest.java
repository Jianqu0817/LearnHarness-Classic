package org.learnharness.classic.library;

import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.IOException;
import java.nio.charset.Charset;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.Arrays;
import java.util.List;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;
import java.util.zip.ZipOutputStream;

import static org.junit.Assert.*;

public class ShelfTest {
    @Rule public TemporaryFolder temp = new TemporaryFolder();

    private Shelf open() {
        return new Shelf(temp.getRoot(), (file, kind) -> TextPages.read(file).size());
    }

    private JSONObject state(String name) throws Exception {
        return new JSONObject().put("version", 1).put("courses", new JSONArray().put(name))
                .put("profile", new JSONObject()).put("prefs", new JSONObject())
                .put("extra", new JSONObject().put("timestamp", 1797000000000L));
    }

    private byte[] backup(Shelf shelf) throws Exception {
        ByteArrayOutputStream target = new ByteArrayOutputStream();
        shelf.exportTo(target);
        return target.toByteArray();
    }

    private JSONObject add(Shelf shelf, String text) throws Exception {
        return shelf.add(new ByteArrayInputStream(text.getBytes(StandardCharsets.UTF_8)), "讲义.md", "text");
    }

    @Test public void inspectAndRestoreUseOnePrivateCopyAndReplaceEverything() throws Exception {
        Shelf shelf = open();
        assertTrue(shelf.load().isNull("data"));
        shelf.save(state("微积分"));
        String material = "洛必达法则：先确认适用条件。";
        String id = add(shelf, material).getString("id");
        byte[] archive = backup(shelf);
        shelf.remove(id);
        shelf.save(state("英语"));
        String newer = add(shelf, "语法笔记").getString("id");

        JSONObject report = shelf.inspect("uri1", new ByteArrayInputStream(archive));
        assertEquals(1, report.getInt("count"));
        assertEquals(material.getBytes(StandardCharsets.UTF_8).length, report.getLong("bytes"));
        assertEquals("英语", shelf.load().getJSONObject("data").getJSONArray("courses").getString(0));
        assertThrows(IOException.class, () -> shelf.restore("another-uri"));
        Arrays.fill(archive, (byte) 0);
        report.getJSONObject("data").put("courses", new JSONArray());
        JSONObject restored = shelf.restore("uri1");
        assertEquals("微积分", restored.getJSONObject("data").getJSONArray("courses").getString(0));
        assertEquals(1797000000000L, restored.getJSONObject("data").getJSONObject("extra").getLong("timestamp"));
        assertThrows(IOException.class, () -> shelf.restore("uri1"));
        Shelf reopened = open();
        assertEquals(id, reopened.load().getJSONArray("materials").getJSONObject(0).getString("id"));
        assertArrayEquals(material.getBytes(StandardCharsets.UTF_8), Files.readAllBytes(reopened.file(id).toPath()));
        assertThrows(IOException.class, () -> reopened.kind(newer, 1));
    }

    @Test public void interruptedWritesLeavePreviousStateUsable() throws Exception {
        Shelf shelf = open();
        shelf.save(state("已保存"));
        byte[] archive = backup(shelf);
        File obstacle = temp.newFolder("a", "write.tmp");
        assertThrows(IOException.class, () -> shelf.save(state("部分写入")));
        assertEquals("已保存", shelf.load().getJSONObject("data").getJSONArray("courses").getString(0));
        Files.deleteIfExists(obstacle.toPath());
        shelf.save(state("本机课程"));
        shelf.inspect("uri", new ByteArrayInputStream(archive));
        File blockedPointer = temp.newFolder("active");
        assertThrows(IOException.class, () -> shelf.restore("uri"));
        Files.delete(blockedPointer.toPath());
        assertEquals("本机课程", open().load().getJSONObject("data").getJSONArray("courses").getString(0));
    }

    @Test public void rejectsTruncatedZipAndUnsafeManifestBeforeActivation() throws Exception {
        Shelf shelf = open();
        shelf.save(state("保留"));
        String id = add(shelf, "课程讲义").getString("id");
        byte[] zip = backup(shelf);
        shelf.inspect("ok", new ByteArrayInputStream(zip));
        byte[] truncated = Arrays.copyOf(zip, zip.length - 10);
        assertThrows(IOException.class, () -> shelf.inspect("bad", new ByteArrayInputStream(truncated)));
        assertThrows(IOException.class, () -> shelf.restore("ok"));
        ByteArrayOutputStream malicious = new ByteArrayOutputStream();
        try (ZipInputStream source = new ZipInputStream(new ByteArrayInputStream(zip));
             ZipOutputStream out = new ZipOutputStream(malicious)) {
            ZipEntry entry;
            while ((entry = source.getNextEntry()) != null) {
                out.putNextEntry(new ZipEntry(entry.getName().replace(id, "../escape")));
                String value = new String(source.readAllBytes(), StandardCharsets.UTF_8).replace(id, "../escape");
                out.write(value.getBytes(StandardCharsets.UTF_8));
            }
        }
        assertThrows(IOException.class, () -> shelf.inspect("bad", new ByteArrayInputStream(malicious.toByteArray())));
        assertThrows(IOException.class, () -> shelf.file("../escape"));
        assertFalse(new File(temp.getRoot(), "escape").exists());
        assertEquals("text", shelf.kind(id, 1));
        assertThrows(IOException.class, () -> shelf.kind(id, 2));
        assertThrows(IOException.class, () -> shelf.kind(id, 0));
    }

    @Test public void missingStagedFileCannotReplaceLiveLibrary() throws Exception {
        Shelf shelf = open();
        shelf.save(state("本机"));
        String id = add(shelf, "不能丢失").getString("id");
        shelf.inspect("uri", new ByteArrayInputStream(backup(shelf)));
        Files.delete(new File(temp.getRoot(), "b/" + id).toPath());
        assertThrows(IOException.class, () -> shelf.restore("uri"));
        assertArrayEquals("不能丢失".getBytes(StandardCharsets.UTF_8), Files.readAllBytes(shelf.file(id).toPath()));
    }

    @Test public void chineseTextPreservesOriginalLinesAndSurrogatePairs() throws Exception {
        Shelf shelf = open();
        String content = "算".repeat(5999) + "😀" + "法".repeat(6100);
        JSONObject item = add(shelf, "\ufeff" + content);
        assertEquals(3, item.getInt("pages"));
        List<String> pages = TextPages.read(shelf.file(item.getString("id")));
        assertEquals(content, String.join("", pages));
        assertTrue(pages.get(1).startsWith("😀"));
        String legacy = "函数的连续性\r\n条件与证明";
        byte[] gbk = legacy.getBytes(Charset.forName("GB18030"));
        String id = shelf.add(new ByteArrayInputStream(gbk), "讲义.txt", "text").getString("id");
        assertEquals(legacy, TextPages.read(shelf.file(id)).get(0));
        assertThrows(IOException.class, () -> add(shelf, " \t\n"));
        assertEquals(2, shelf.load().getJSONArray("materials").length());
    }
}
