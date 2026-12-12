package org.learnharness.classic.net;

import static org.junit.Assert.*;

import android.content.Context;
import android.content.ContextWrapper;

import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;

import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.UUID;

/** Test strings only. Never open the real configuration file or delete the app's key. */
@RunWith(AndroidJUnit4.class)
public final class DeviceSecretsTest {
    @Test public void storesCiphertextAndReturnsOnlyPublicFields() throws Exception {
        Context app = InstrumentationRegistry.getInstrumentation().getTargetContext();
        File folder = Files.createTempDirectory(app.getCacheDir().toPath(), "probe").toFile();
        Context isolated = new ContextWrapper(app) {
            @Override public File getNoBackupFilesDir() { return folder; }
        };
        String modelProbe = UUID.randomUUID().toString();
        String searchProbe = UUID.randomUUID().toString();
        JSONObject form = new JSONObject().put("model", "no-calls").put("protocol", "openai")
                .put("baseUrl", "https://test.invalid/v1").put("apiKey", modelProbe).put("searchKey", searchProbe);
        File encrypted = new File(folder, "network.v1");
        try {
            new Settings.Encrypted(isolated).save(Settings.candidate(form, new JSONObject()));
            String encoded = new String(Files.readAllBytes(encrypted.toPath()), StandardCharsets.ISO_8859_1);
            assertFalse(encoded.contains(modelProbe));
            assertFalse(encoded.contains(searchProbe));
            JSONObject decoded = new Settings.Encrypted(isolated).read();
            assertEquals(modelProbe, decoded.getString("apiKey"));
            assertEquals(searchProbe, decoded.getString("searchKey"));
            JSONObject view = Settings.view(decoded);
            assertTrue(view.getBoolean("hasKey") && view.getBoolean("hasSearchKey"));
            assertFalse(view.has("apiKey") || view.has("searchKey"));
        } finally {
            Files.deleteIfExists(encrypted.toPath());
            Files.deleteIfExists(folder.toPath());
        }
    }
}
