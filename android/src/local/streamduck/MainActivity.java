package local.streamduck;

import android.app.Activity;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;

/** Shows the panel served by the computer in full screen. Has no logic of its own. */
public final class MainActivity extends Activity {
    private static final String PANEL = "http://localhost:8420/";
    private static final long RETRY_MS = 3000;
    private static final String WAITING =
            "<meta name=viewport content='width=device-width'>"
                    + "<body style='background:#f4f4f1;color:#0a0a0b;font:20px sans-serif;padding:32px'>"
                    + "<h1>Cannot reach the computer</h1>"
                    + "<p>Check the USB cable and the streamduck service. Retrying.</p>";

    private final Handler handler = new Handler(Looper.getMainLooper());
    private WebView web;

    /** Lets the screen turn off when the computer cuts the power, to save the battery. */
    private final BroadcastReceiver power =
            new BroadcastReceiver() {
                @Override
                public void onReceive(Context context, Intent intent) {
                    keepScreenOn(Intent.ACTION_POWER_CONNECTED.equals(intent.getAction()));
                }
            };

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        keepScreenOn(true);
        IntentFilter changes = new IntentFilter(Intent.ACTION_POWER_CONNECTED);
        changes.addAction(Intent.ACTION_POWER_DISCONNECTED);
        registerReceiver(power, changes);
        web = new WebView(this);
        web.setBackgroundColor(0xFF0B0B10);
        web.setOverScrollMode(View.OVER_SCROLL_NEVER);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true); // Remembers the chosen clock face.
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(false);
        web.getSettings().setTextZoom(100);
        web.setWebViewClient(new PanelClient());
        setContentView(web);
        web.loadUrl(PANEL);
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) hideSystemBars();
    }

    @Override
    protected void onResume() {
        super.onResume();
        web.onResume();
    }

    @Override
    protected void onPause() {
        web.onPause();
        CookieManager.getInstance().flush();
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        unregisterReceiver(power);
        handler.removeCallbacksAndMessages(null);
        web.destroy();
        super.onDestroy();
    }

    private void keepScreenOn(boolean isOn) {
        int flag = WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON;
        getWindow().setFlags(isOn ? flag : 0, flag);
    }

    @SuppressWarnings("deprecation") // The only way to go full screen on Android 10.
    private void hideSystemBars() {
        getWindow()
                .getDecorView()
                .setSystemUiVisibility(
                        View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                                | View.SYSTEM_UI_FLAG_FULLSCREEN
                                | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                                | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                                | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                                | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
    }

    private final class PanelClient extends WebViewClient {
        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            return !request.getUrl().toString().startsWith(PANEL);
        }

        @Override
        public void onPageFinished(WebView view, String url) {
            CookieManager.getInstance().flush(); // Keeps the pairing if the app is killed.
        }

        @Override
        public void onReceivedError(
                WebView view, WebResourceRequest request, WebResourceError error) {
            if (!request.isForMainFrame()) return;
            view.loadDataWithBaseURL(null, WAITING, "text/html", "utf-8", null);
            handler.postDelayed(() -> view.loadUrl(PANEL), RETRY_MS);
        }
    }
}
