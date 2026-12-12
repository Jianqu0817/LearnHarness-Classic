package org.learnharness.classic.library;

import java.io.File;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.Charset;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.List;

final class TextPages {
    private static final int PAGE_LENGTH = 6000;

    static List<String> read(File file) throws IOException {
        ByteBuffer bytes = ByteBuffer.wrap(Files.readAllBytes(file.toPath()));
        String text;
        try {
            boolean utf16 = bytes.remaining() >= 2 &&
                    (bytes.getShort(0) == (short) 0xfeff || bytes.getShort(0) == (short) 0xfffe);
            Charset charset = utf16 ? StandardCharsets.UTF_16 : StandardCharsets.UTF_8;
            text = charset.newDecoder().decode(bytes).toString();
        } catch (CharacterCodingException notUnicode) {
            try {
                bytes.rewind();
                text = Charset.forName("GB18030").newDecoder().decode(bytes).toString();
            } catch (CharacterCodingException invalid) {
                throw new Shelf.Problem("无法识别文本编码，请转为 UTF-8 后再导入。");
            }
        }
        if (text.startsWith("\ufeff")) text = text.substring(1);
        if (text.indexOf('\0') >= 0 || text.trim().isEmpty()) throw new Shelf.Problem("文件中没有可读的纯文本。");
        List<String> pages = new ArrayList<>();
        int start = 0;
        while (start < text.length()) {
            int end = Math.min(start + PAGE_LENGTH, text.length());
            if (end < text.length()) {
                for (int i = end - 1; i >= end - 1000; i--) {
                    if (text.charAt(i) == '\n') {
                        end = i + 1;
                        break;
                    }
                }
                if (Character.isHighSurrogate(text.charAt(end - 1))) end--;
            }
            pages.add(text.substring(start, end));
            start = end;
        }
        return pages;
    }
}
