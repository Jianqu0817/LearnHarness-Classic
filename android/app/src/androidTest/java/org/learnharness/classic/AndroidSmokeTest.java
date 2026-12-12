package org.learnharness.classic;

import static org.junit.Assert.*;

import android.os.SystemClock;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.WebView;

import androidx.test.core.app.ActivityScenario;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.lifecycle.Lifecycle;

import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;

import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;

/** Runs against the packaged app and the system WebView, without any model calls. */
@RunWith(AndroidJUnit4.class)
public final class AndroidSmokeTest {
    private static WebView find(View node) {
        if (node instanceof WebView) return (WebView) node;
        if (node instanceof ViewGroup group) {
            for (int i = 0; i < group.getChildCount(); i++) {
                WebView child = find(group.getChildAt(i));
                if (child != null) return child;
            }
        }
        return null;
    }

    private static boolean checkPage(ActivityScenario<MainActivity> scenario) throws Exception {
        String script = """
                (() => {
                    const app = document.querySelector('.phone')
                    if (!app) return null
                    const avatar = app.querySelector('.xiaoz')
                    const live = !!app.querySelector('.xiaoz > canvas[data-ready]')
                    if (avatar && avatar.dataset.motion !== 'static' && !live) return null
                    return {
                        live,
                        screen: app.dataset.screen,
                        secure: window.isSecureContext && typeof LearnHarness.postMessage === 'function',
                        overflow: document.documentElement.scrollWidth > window.innerWidth,
                        controls: document.querySelectorAll('button').length,
                        setup: [...document.querySelectorAll('button')].map(b => b.textContent.trim())
                             .filter(s => s === '测试并启用' || s === '从备份恢复课库').length
                    }
                })()
                """;
        long deadline = SystemClock.elapsedRealtime() + 20000;
        while (SystemClock.elapsedRealtime() < deadline) {
            CompletableFuture<String> result = new CompletableFuture<>();
            scenario.onActivity(activity -> {
                WebView web = find(activity.findViewById(android.R.id.content));
                assertNotNull("A supported version of Android WebView is required", web);
                web.evaluateJavascript(script, result::complete);
            });
            String value = result.get(5, TimeUnit.SECONDS);
            if (!"null".equals(value)) {
                JSONObject page = new JSONObject(value);
                assertTrue(page.getBoolean("secure"));
                assertFalse(page.getBoolean("overflow"));
                assertTrue(page.getInt("controls") > 0);
                if ("model".equals(page.getString("screen"))) assertEquals(2, page.getInt("setup"));
                return page.getBoolean("live");
            }
            SystemClock.sleep(175);
        }
        throw new AssertionError("The app did not render its library and selected avatar mode");
    }

    @Test public void offlineBootAndRecreate() throws Exception {
        try (ActivityScenario<MainActivity> scenario = ActivityScenario.launch(MainActivity.class)) {
            boolean animated = checkPage(scenario);
            scenario.moveToState(Lifecycle.State.CREATED);
            scenario.moveToState(Lifecycle.State.RESUMED);
            assertEquals("avatar after backgrounding", animated, checkPage(scenario));
            scenario.recreate();
            assertEquals("avatar after recreation", animated, checkPage(scenario));
        }
    }
}
