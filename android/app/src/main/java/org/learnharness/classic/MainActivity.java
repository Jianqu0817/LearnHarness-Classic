package org.learnharness.classic;

import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.res.Configuration;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.HapticFeedbackConstants;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebMessage;
import android.webkit.WebMessagePort;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;

import androidx.activity.ComponentActivity;
import androidx.activity.OnBackPressedCallback;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowCompat;
import androidx.core.view.WindowInsetsCompat;
import androidx.webkit.WebViewAssetLoader;
import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;

import java.io.ByteArrayInputStream;
import java.util.Collections;

/** Only the packaged application may talk to the native bridge. No web server. */
public final class MainActivity extends ComponentActivity {
    private static final String ORIGIN = "https://" + WebViewAssetLoader.DEFAULT_DOMAIN;
    private static final String ENTRY = ORIGIN + "/app/index.html";
    private PhoneBridge bridge;
    private WebView web;
    private FrameLayout frame;
    private Insets safeArea = Insets.NONE;
    private boolean buttonBar;
    private boolean darkTheme;
    private boolean keyboard;
    private boolean paused;
    private WebMessagePort port;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        WindowCompat.setDecorFitsSystemWindows(getWindow(), false);
        frame = new FrameLayout(this);
        web = new WebView(this);
        frame.addView(web, new FrameLayout.LayoutParams(-1, -1));
        setContentView(frame);
        theme(systemDark());
        ViewCompat.setOnApplyWindowInsetsListener(frame, (view, insets) -> {
            Insets bars = insets.getInsets(WindowInsetsCompat.Type.systemBars()
                    | WindowInsetsCompat.Type.displayCutout());
            int imeBottom = Math.max(0, insets.getInsets(WindowInsetsCompat.Type.ime()).bottom);
            // Resize only for the IME. The canvas paints behind both transparent bars.
            view.setPadding(0, 0, 0, imeBottom);
            boolean showing = imeBottom > 0;
            safeArea = Insets.of(bars.left, bars.top, bars.right, showing ? 0 : bars.bottom);
            // Some Android 15 three-button bars keep the *system* icon color even
            // after the app requests the opposite. Gesture bars need no protection.
            buttonBar = Build.VERSION.SDK_INT == 35 && !showing
                    && insets.getInsets(WindowInsetsCompat.Type.tappableElement()).bottom > 0;
            injectSafeArea();
            if (keyboard != showing) {
                keyboard = showing;
                notifyVisibility();
            }
            return WindowInsetsCompat.CONSUMED;
        });
        bridge = new PhoneBridge(this);
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setBlockNetworkLoads(true);
        settings.setCacheMode(WebSettings.LOAD_NO_CACHE);
        web.setSaveEnabled(false);
        web.setImportantForAutofill(WebView.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        web.setOverScrollMode(WebView.OVER_SCROLL_NEVER);
        WebViewAssetLoader loader = new WebViewAssetLoader.Builder()
                .addPathHandler("/app/", new WebViewAssetLoader.AssetsPathHandler(this))
                .addPathHandler("/media/", bridge::image).build();
        final boolean needsPort;
        if (WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) {
            needsPort = false;
            WebViewCompat.addWebMessageListener(web, "LearnHarness", Collections.singleton(ORIGIN),
                    (view, message, origin, main, reply) -> {
                        if (main && message.getType() == androidx.webkit.WebMessageCompat.TYPE_STRING)
                            bridge.receive(message.getData(), reply::postMessage);
                    });
        } else {
            needsPort = true;
            // Original Android 10 WebView may drop whole text tiles on CJK fonts.
            web.setLayerType(WebView.LAYER_TYPE_SOFTWARE, null);
        }
        web.setWebViewClient(new WebViewClient() {
            @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                WebResourceResponse local = loader.shouldInterceptRequest(request.getUrl());
                if (local != null) return local;
                return new WebResourceResponse("text/plain", "utf-8", 404, "Not found",
                        Collections.emptyMap(), new ByteArrayInputStream(new byte[0]));
            }

            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                if (request.hasGesture() && request.isForMainFrame()) openExternal(request.getUrl());
                return true;
            }

            @Override public void onPageFinished(WebView view, String url) {
                if (!ENTRY.equals(url)) return;
                injectSafeArea();
                notifySystemTheme();
                if (needsPort && port == null) connectPort(view);
                notifyVisibility();
            }
        });
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override public void handleOnBackPressed() {
                web.evaluateJavascript("Boolean(window.onPhoneBack && window.onPhoneBack())", value -> {
                    if (!"true".equals(value) && !isDestroyed()) moveTaskToBack(true);
                });
            }
        });
        web.loadUrl(ENTRY);
    }

    // Stock Android 10 ships a WebView predating WEB_MESSAGE_LISTENER.
    // Transfer a single port to our own main document, never a wildcard origin.
    private void connectPort(WebView view) {
        WebMessagePort[] pair = view.createWebMessageChannel();
        port = pair[0];
        port.setWebMessageCallback(new WebMessagePort.WebMessageCallback() {
            @Override public void onMessage(WebMessagePort from, WebMessage message) {
                bridge.receive(message.getData(), data -> from.postMessage(new WebMessage(data)));
            }
        });
        view.postWebMessage(new WebMessage("LearnHarness:ready", new WebMessagePort[]{pair[1]}), Uri.parse(ORIGIN));
    }

    private void injectSafeArea() {
        if (web == null) return;
        float density = getResources().getDisplayMetrics().density;
        boolean protectKeys = buttonBar && darkTheme != systemDark();
        web.evaluateJavascript("if(document.documentElement){const s=document.documentElement.style;"
                + "s.setProperty('--safe-top','" + safeArea.top / density + "px');"
                + "s.setProperty('--safe-right','" + safeArea.right / density + "px');"
                + "s.setProperty('--safe-bottom','" + safeArea.bottom / density + "px');"
                + "s.setProperty('--safe-left','" + safeArea.left / density + "px');"
                + "s.setProperty('--protect-keys','" + (protectKeys ? 1 : 0) + "');}", null);
    }

    private boolean systemDark() {
        return (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK)
                == Configuration.UI_MODE_NIGHT_YES;
    }

    private void notifySystemTheme() {
        // The host uses a light base style, so WebView's media query alone can be stale.
        if (web != null) web.evaluateJavascript("window.phoneSystemDark=" + systemDark()
                + ";window.onPhoneSystemTheme && window.onPhoneSystemTheme()", null);
    }

    @Override public void onConfigurationChanged(Configuration config) {
        super.onConfigurationChanged(config);
        notifySystemTheme();
        injectSafeArea();
    }

    void theme(boolean dark) {
        if (web == null) return;
        int canvas = Color.parseColor(dark ? "#0B0F17" : "#F4F7FC");
        frame.setBackgroundColor(canvas);
        web.setBackgroundColor(canvas);
        getWindow().setStatusBarColor(Color.TRANSPARENT);
        getWindow().setNavigationBarColor(Color.TRANSPARENT);
        getWindow().setStatusBarContrastEnforced(false);
        getWindow().setNavigationBarContrastEnforced(false);
        var bars = WindowCompat.getInsetsController(getWindow(), getWindow().getDecorView());
        bars.setAppearanceLightStatusBars(!dark);
        bars.setAppearanceLightNavigationBars(!dark);
        darkTheme = dark;
        injectSafeArea();
    }

    void haptic(String style) {
        if (web == null || paused) return;
        int code = switch (style) {
            case "medium" -> HapticFeedbackConstants.CONTEXT_CLICK;
            case "success" -> Build.VERSION.SDK_INT >= 30
                    ? HapticFeedbackConstants.CONFIRM : HapticFeedbackConstants.VIRTUAL_KEY;
            case "warning" -> Build.VERSION.SDK_INT >= 30
                    ? HapticFeedbackConstants.REJECT : HapticFeedbackConstants.LONG_PRESS;
            default -> HapticFeedbackConstants.CLOCK_TICK;
        };
        web.performHapticFeedback(code);
    }

    boolean openExternal(Uri uri) {
        if (!"https".equals(uri.getScheme()) && !"http".equals(uri.getScheme())) return false;
        if (uri.getHost() == null || WebViewAssetLoader.DEFAULT_DOMAIN.equals(uri.getHost())) return false;
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, uri).addCategory(Intent.CATEGORY_BROWSABLE));
            return true;
        } catch (ActivityNotFoundException | SecurityException unavailable) { return false; }
    }

    private void notifyVisibility() {
        if (web != null) web.evaluateJavascript("window.onPhoneVisibility && window.onPhoneVisibility(" + paused + "," + keyboard + ")", null);
    }

    @Override protected void onPause() {
        paused = true;
        if (web != null) {
            notifyVisibility();
            web.onPause();
            bridge.quiet();
        }
        super.onPause();
    }

    @Override protected void onResume() {
        super.onResume();
        paused = false;
        if (web != null) {
            web.onResume();
            notifyVisibility();
        }
    }

    @Override protected void onDestroy() {
        if (web != null) {
            bridge.close();
            if (port != null) port.close();
            frame.removeView(web);
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }
}
