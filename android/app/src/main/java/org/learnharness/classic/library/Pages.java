package org.learnharness.classic.library;

import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.ImageDecoder;
import android.graphics.PixelFormat;
import android.graphics.PorterDuff;
import android.graphics.pdf.PdfRenderer;
import android.os.ParcelFileDescriptor;
import android.util.Size;

import com.tom_roush.pdfbox.io.MemoryUsageSetting;
import com.tom_roush.pdfbox.pdmodel.PDDocument;
import com.tom_roush.pdfbox.text.PDFTextStripper;
import com.tom_roush.pdfbox.text.TextPosition;

import java.io.ByteArrayOutputStream;
import java.io.Closeable;
import java.io.File;
import java.io.IOException;
import java.util.LinkedHashMap;
import java.util.List;

/** Keeps at most one open document, not the bitmaps or a copy of the entire PDF. */
final class Pages implements Closeable {
    private static final int LONG_EDGE = 1800;
    private final File cacheDir;
    private File selected;
    private PDDocument document;
    private List<String> text;
    private final LinkedHashMap<Integer, String> recent = new LinkedHashMap<>();

    Pages(File cacheDir) {
        this.cacheDir = cacheDir;
    }

    static int count(File file, String kind) throws Exception {
        switch (kind) {
            case "pdf":
                try (PdfRenderer renderer = open(file)) {
                    return renderer.getPageCount();
                } catch (SecurityException | IOException badPdf) {
                    throw new Shelf.Problem("无法打开 PDF，请检查文件是否损坏或需要密码。");
                }
            case "image":
                photo(file, 256).recycle();
                return 1;
            case "text":
                return TextPages.read(file).size();
            default:
                throw new Shelf.Problem("无法识别材料类型。");
        }
    }

    String read(File file, String kind, int page) throws Exception {
        if (!file.equals(selected)) {
            close();
            selected = file;
        }
        if (kind.equals("image")) return "";
        if (kind.equals("text")) {
            if (text == null) text = TextPages.read(file);
            return text.get(page - 1);
        }
        if (recent.containsKey(page)) return recent.get(page);
        if (document == null) {
            MemoryUsageSetting memory = MemoryUsageSetting.setupMixed(8L * Shelf.MIB, 192L * Shelf.MIB);
            document = PDDocument.load(file, memory.setTempDir(cacheDir));
        }
        PDFTextStripper stripper = new PDFTextStripper() {
            private int glyphs;

            @Override protected void processTextPosition(TextPosition position) {
                if (++glyphs > 50000) throw new IllegalArgumentException("页面文字过密");
                super.processTextPosition(position);
            }
        };
        stripper.setStartPage(page);
        stripper.setEndPage(page);
        stripper.setSortByPosition(true);
        String value = stripper.getText(document).trim();
        if (recent.size() == 4) recent.remove(recent.keySet().iterator().next());
        recent.put(page, value);
        return value;
    }

    private static PdfRenderer open(File file) throws IOException {
        ParcelFileDescriptor fd = ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY);
        try {
            return new PdfRenderer(fd); // PdfRenderer owns the descriptor on success.
        } catch (IOException | RuntimeException error) {
            fd.close();
            throw error;
        }
    }

    private static Bitmap photo(File file, int edge) throws IOException {
        // Android's decoder applies EXIF orientation. Flatten transparent diagrams onto paper.
        return ImageDecoder.decodeBitmap(ImageDecoder.createSource(file), (decoder, info, source) -> {
            String mime = info.getMimeType();
            if (!"image/jpeg".equals(mime) && !"image/png".equals(mime) && !"image/webp".equals(mime)) {
                throw new IllegalArgumentException("图片格式不支持");
            }
            Size size = info.getSize();
            int width = size.getWidth();
            int height = size.getHeight();
            double scale = Math.min(1.0, (double) edge / Math.max(width, height));
            decoder.setAllocator(ImageDecoder.ALLOCATOR_SOFTWARE);
            decoder.setTargetSize(Math.max(1, (int) (width * scale)), Math.max(1, (int) (height * scale)));
            decoder.setPostProcessor(canvas -> {
                canvas.drawColor(Color.WHITE, PorterDuff.Mode.DST_OVER);
                return PixelFormat.OPAQUE;
            });
        });
    }

    private static byte[] encode(Bitmap bitmap) throws IOException {
        try {
            ByteArrayOutputStream bytes = new ByteArrayOutputStream();
            if (!bitmap.compress(Bitmap.CompressFormat.JPEG, 87, bytes)) throw new IOException();
            return bytes.toByteArray();
        } finally {
            bitmap.recycle();
        }
    }

    static byte[] jpeg(File file, String kind, int number) throws IOException {
        if (kind.equals("image")) return encode(photo(file, LONG_EDGE));
        if (!kind.equals("pdf")) throw new Shelf.Problem("纯文本材料没有图片预览。");
        try (PdfRenderer renderer = open(file); PdfRenderer.Page page = renderer.openPage(number - 1)) {
            double scale = (double) LONG_EDGE / Math.max(page.getWidth(), page.getHeight());
            int width = Math.max(1, (int) Math.round(page.getWidth() * scale));
            int height = Math.max(1, (int) Math.round(page.getHeight() * scale));
            Bitmap bitmap = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888);
            bitmap.eraseColor(Color.WHITE);
            page.render(bitmap, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY);
            return encode(bitmap);
        }
    }

    @Override public void close() {
        if (document != null) {
            try {
                document.close();
            } catch (IOException ignored) {
                // Read-only document. No pending edits to commit.
            }
        }
        document = null;
        selected = null;
        text = null;
        recent.clear();
    }
}
