package app.elakku.android;

import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.widget.EditText;
import android.widget.TextView;

import androidx.activity.EdgeToEdge;
import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;

/**
 * The app's first screen: asks once for the address of your Elakku and saves it. With an address saved, opening the
 * app goes straight on to the site (TwaLauncherActivity).
 *
 * <p>Also opened by:
 * <ul>
 *   <li>the link elakku://open?url=&lt;address&gt; (Elakku's "Open in the app" button): the field is filled in and
 *       the app asks "Use … as your Elakku?". A link never changes the address without that yes.</li>
 *   <li>"Change address" (long press on the icon): the saved address, ready to edit.</li>
 * </ul>
 */
public class SetupActivity extends AppCompatActivity {

    static final String ACTION_CHANGE_ADDRESS = "app.elakku.android.CHANGE_ADDRESS";
    private static final String PREFS = "elakku";
    private static final String KEY_ADDRESS = "address";
    private static final String STATE_OFFERED = "offered";

    private EditText field;
    private TextView problem;
    private AlertDialog dialog;
    /** An address from a link, waiting for the person's answer. */
    private String offered;

    static String savedAddress(Context context) {
        return context.getSharedPreferences(PREFS, MODE_PRIVATE).getString(KEY_ADDRESS, null);
    }

    @Override
    protected void onCreate(Bundle state) {
        Intent intent = getIntent();
        boolean fromLink = Intent.ACTION_VIEW.equals(intent.getAction()) && intent.getData() != null
                && "elakku".equalsIgnoreCase(intent.getData().getScheme());
        boolean changing = ACTION_CHANGE_ADDRESS.equals(intent.getAction());
        if (state == null && !fromLink && !changing && savedAddress(this) != null) {
            super.onCreate(null);
            openSite();
            return;
        }
        EdgeToEdge.enable(this);
        super.onCreate(state);
        setContentView(R.layout.activity_setup);
        View root = findViewById(R.id.root);
        ViewCompat.setOnApplyWindowInsetsListener(root, (v, insets) -> {
            Insets bars = insets.getInsets(WindowInsetsCompat.Type.systemBars()
                    | WindowInsetsCompat.Type.displayCutout() | WindowInsetsCompat.Type.ime());
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            return WindowInsetsCompat.CONSUMED;
        });

        field = findViewById(R.id.address);
        problem = findViewById(R.id.problem);
        findViewById(R.id.open).setOnClickListener(v -> openTyped());
        field.setOnEditorActionListener((v, actionId, event) -> {
            if (actionId == EditorInfo.IME_ACTION_GO) {
                openTyped();
                return true;
            }
            return false;
        });

        if (state != null) {
            offered = state.getString(STATE_OFFERED);  // the field keeps its own text
        } else if (fromLink) {
            Uri link = intent.getData();
            String raw = "open".equalsIgnoreCase(link.getHost()) ? link.getQueryParameter("url") : null;
            if (raw == null || raw.trim().isEmpty()) {
                showSaved();
            } else {
                field.setText(raw.trim());
                try {
                    offered = Address.clean(raw);
                } catch (Address.Invalid e) {
                    show(e.problem);
                }
            }
        } else {
            showSaved();
        }
        if (offered != null) {
            ask(offered);
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        out.putString(STATE_OFFERED, offered);
    }

    @Override
    protected void onDestroy() {
        if (dialog != null) {
            dialog.setOnDismissListener(null);
            dialog.dismiss();
        }
        super.onDestroy();
    }

    private void showSaved() {
        String saved = savedAddress(this);
        field.setText(saved == null ? "" : saved);
        field.setSelection(field.length());
    }

    /** "Use … as your Elakku?" for an address from a link: Open saves and opens it, Cancel puts back the old one. */
    private void ask(String address) {
        dialog = new AlertDialog.Builder(this)
                .setMessage(getString(R.string.use_this, address))
                .setPositiveButton(R.string.open, (d, which) -> {
                    offered = null;
                    useAddress(address);
                })
                .setNegativeButton(R.string.cancel, (d, which) -> d.cancel())
                .setOnCancelListener(d -> {
                    offered = null;
                    showSaved();
                })
                .show();
    }

    private void openTyped() {
        try {
            String address = Address.clean(field.getText().toString());
            problem.setVisibility(View.GONE);
            useAddress(address);
        } catch (Address.Invalid e) {
            show(e.problem);
        }
    }

    private void show(Address.Problem which) {
        int text;
        switch (which) {
            case EMPTY:
                text = R.string.problem_empty;
                break;
            case HTTP_NOT_LOCAL:
                text = R.string.problem_http;
                break;
            default:
                text = R.string.problem_not_address;
        }
        problem.setText(text);
        problem.setVisibility(View.VISIBLE);
    }

    /**
     * Saves the address and starts the app's task afresh from this screen, which then goes straight on to the site.
     * So the old site isn't left behind it, and the icon afterwards brings back the site where you left it.
     */
    private void useAddress(String address) {
        getSharedPreferences(PREFS, MODE_PRIVATE).edit().putString(KEY_ADDRESS, address).apply();
        startActivity(new Intent(this, SetupActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK));
        finish();
    }

    private void openSite() {
        startActivity(new Intent(this, TwaLauncherActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        finish();
    }
}
