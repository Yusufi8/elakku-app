package app.elakku.android;

import android.content.Intent;
import android.net.Uri;

import com.google.androidbrowserhelper.trusted.LauncherActivity;
import com.google.androidbrowserhelper.trusted.TwaLauncher;

/**
 * Opens the saved address in Chrome (or another browser that can) as a Trusted Web Activity: the site full screen,
 * once the site vouches for this app (/.well-known/assetlinks.json); otherwise with a thin address bar on top.
 * Phones without such a browser get androidbrowserhelper's WebView instead (FALLBACK_STRATEGY in the manifest).
 */
public class TwaLauncherActivity extends LauncherActivity {

    @Override
    protected boolean shouldLaunchImmediately() {
        if (SetupActivity.savedAddress(this) != null) {
            return true;
        }
        // No address (the app's data was cleared): back to the first screen.
        startActivity(new Intent(this, SetupActivity.class));
        finish();
        return false;
    }

    @Override
    protected Uri getLaunchingUrl() {
        // ?source=android tells Elakku the visit came from the app (its log shows it; the emulator test looks for it).
        return Uri.parse(SetupActivity.savedAddress(this) + "/?source=android");
    }

    @Override
    protected TwaLauncher.FallbackStrategy getFallbackStrategy() {
        // The library's WebView opens only https:// addresses. An http:// one (an Elakku on your own Wi-Fi) opens in
        // a browser tab instead.
        if ("http".equals(getLaunchingUrl().getScheme())) {
            return TwaLauncher.CCT_FALLBACK_STRATEGY;
        }
        return super.getFallbackStrategy();
    }
}
