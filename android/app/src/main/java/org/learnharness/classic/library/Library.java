package org.learnharness.classic.library;

import android.content.ContentResolver;
import android.content.Context;
import android.database.Cursor;
import android.net.Uri;
import android.provider.OpenableColumns;

import com.tom_roush.pdfbox.android.PDFBoxResourceLoader;

import org.json.JSONObject;

import java.io.Closeable;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.Locale;

/** One instance per application. Calls may run on different worker threads. */
public final class Library implements Closeable {
    private final ContentResolver resolver;
    private final Shelf shelf;
    private final Pages pages;

    public Library(Context context) {
        Context app = context.getApplicationContext();
        PDFBoxResourceLoader.init(app);
        resolver = app.getContentResolver();
        pages = new Pages(app.getCacheDir());
        shelf = new Shelf(new File(app.getNoBackupFilesDir(), "library"), Pages::count);
    }

    private interface Work<T> {
        T run() throws Exception;
    }

    // Never pass provider errors, private paths or document fragments to the WebView.
    private <T> T safely(String message, Work<T> work) throws IOException {
        try {
            return work.run();
        } catch (Shelf.Problem problem) {
            throw problem;
        } catch (Exception | StackOverflowError error) {
            throw new IOException(message);
        } catch (OutOfMemoryError error) {
            pages.close();
            throw new IOException("手机内存不足，请选择较小的文件或拆分材料。");
        }
    }

    public synchronized JSONObject load() throws IOException {
        return safely("读取学习记录失败，请检查本机存储。", shelf::load);
    }

    public synchronized void save(JSONObject data) throws IOException {
        safely("保存失败，请检查手机剩余空间。", () -> {
            shelf.save(data);
            return null;
        });
    }

    private String title(Uri uri) {
        String name = uri.getLastPathSegment();
        if (ContentResolver.SCHEME_CONTENT.equals(uri.getScheme())) {
            String[] projection = { OpenableColumns.DISPLAY_NAME };
            try (Cursor cursor = resolver.query(uri, projection, null, null, null)) {
                if (cursor != null && cursor.moveToFirst()) name = cursor.getString(0);
            }
        }
        if (name == null || name.trim().isEmpty()) return "学习材料";
        name = name.replaceAll("[\\p{Cntrl}/\\\\]", " ").trim();
        if (name.isEmpty()) return "学习材料";
        return name.length() > 256 ? name.substring(name.length() - 256) : name;
    }

    private static String kind(String name, String mime) throws Shelf.Problem {
        String lower = name.toLowerCase(Locale.ROOT);
        if ("application/pdf".equals(mime) || lower.endsWith(".pdf")) return "pdf";
        if ("image/jpeg".equals(mime) || "image/png".equals(mime) || "image/webp".equals(mime)
                || lower.matches(".*\\.(jpe?g|png|webp)")) return "image";
        if ("text/plain".equals(mime) || "text/markdown".equals(mime)
                || lower.matches(".*\\.(txt|md|markdown)")) return "text";
        throw new Shelf.Problem("支持 PDF、JPG、PNG、WebP、TXT 和 Markdown。");
    }

    private InputStream input(Uri uri) throws IOException {
        InputStream source = resolver.openInputStream(uri);
        if (source == null) throw new Shelf.Problem("无法打开所选文件，请重新选择。");
        return source;
    }

    public synchronized JSONObject importFile(Uri uri) throws IOException {
        return safely("导入失败，请检查文件格式、读取权限和手机剩余空间。", () -> {
            String name = title(uri);
            String kind = kind(name, resolver.getType(uri));
            try (InputStream source = input(uri)) {
                return shelf.add(source, name, kind);
            }
        });
    }

    public synchronized JSONObject read(String id, int page) throws IOException {
        return safely("无法提取这一页的文字，请使用图片预览。", () -> {
            String kind = shelf.kind(id, page);
            return new JSONObject().put("text", pages.read(shelf.file(id), kind, page));
        });
    }

    public synchronized byte[] jpeg(String id, int page) throws IOException {
        return safely("无法生成这一页的图片，请检查材料。", () -> {
            String kind = shelf.kind(id, page);
            return Pages.jpeg(shelf.file(id), kind, page);
        });
    }

    public synchronized void remove(String id) throws IOException {
        safely("删除材料失败，请检查本机存储。", () -> {
            pages.close();
            shelf.remove(id);
            return null;
        });
    }

    public synchronized void exportTo(Uri target) throws IOException {
        safely("导出失败，请检查目标位置的写入权限和剩余空间。", () -> {
            try (OutputStream output = resolver.openOutputStream(target, "wt")) {
                if (output == null) throw new Shelf.Problem("无法写入所选位置。");
                shelf.exportTo(output);
            }
            return null;
        });
    }

    public synchronized JSONObject inspect(Uri uri) throws IOException {
        return safely("无法检查备份，请检查 ZIP 文件是否完整以及本机剩余空间。", () -> {
            shelf.discard();
            try (InputStream source = input(uri)) {
                return shelf.inspect(uri.toString(), source);
            }
        });
    }

    public synchronized JSONObject restore(Uri uri) throws IOException {
        return safely("恢复失败，本机学习库未替换。", () -> {
            pages.close();
            return shelf.restore(uri.toString());
        });
    }

    public synchronized void cancelRestore() {
        shelf.discard();
    }

    @Override public synchronized void close() {
        pages.close();
        shelf.discard();
    }
}
