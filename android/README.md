# Elakku for Android

A small app that opens **your own Elakku** on an Android phone (Android 7.0 or newer). It is not a second Elakku:
it asks once for your Elakku's address, then shows that site in Chrome, like the website, with its own icon. Sign-in,
uploads and downloads work as they do on the website. The same app works for everyone, because the address is
yours to type.

## Install it

1. On the phone, download **Elakku-Android.apk** from the newest release:
   <https://github.com/Yusufi8/elakku-app/releases/latest/download/Elakku-Android.apk>
2. Open the downloaded file. Android asks whether your browser may install apps: allow it (you can turn it off
   again afterwards).
3. Open **Elakku** and type your Elakku's address, then tap **Open**. Examples:
   - your online copy: `https://your-elakku.onrender.com`
   - the private link, while your computer shares Elakku: `https://….trycloudflare.com`
   - your computer on the same Wi-Fi: `http://192.168.1.20:8000`

   Elakku shows its address on the last step of its welcome guide, and under **Connections → Other devices**.
   Addresses that start with `http://` are accepted only for your own Wi-Fi, this phone and Tailscale.

On a phone, Elakku's **Open in the app** button opens a link like `elakku://open?url=https%3A%2F%2F…`. The app fills
in the address and asks "Use … as your Elakku?" first, so a link from someone else can't quietly change it.

To change the address later, press and hold the app's icon and choose **Change address**. (Chrome may add a
**Site settings** shortcut there too, for the site's permissions and stored data.)

## Full screen, and why there can be a thin address bar

Chrome shows the site full screen only when the site vouches for the app. Elakku does this at
`/.well-known/assetlinks.json`: it lists the app (`app.elakku.android`) and the SHA-256 fingerprint of the key the
APK was signed with.

The official releases (`Elakku-Android.apk` on the Releases page) are all signed with one key, and every Elakku
already lists its fingerprint (`app/android.py`):

    90:25:A9:2E:87:F9:96:23:98:7E:3A:2D:C2:7D:B1:3E:FC:D0:CF:72:38:BF:24:9B:F9:2B:85:51:B1:2F:EB:C5

So the official app opens full screen on any Elakku with an `https://` address, and each new version installs over
the old one. (Chrome checks over `https://` only: on a `http://` home-network address the thin bar stays.)

If you build the app with your own key, add its fingerprint with the server setting `ELAKKU_ANDROID_FINGERPRINTS`
(several are separated by commas), for example:

    ELAKKU_ANDROID_FINGERPRINTS=AB:CD:…:EF

Each build shows its fingerprint in the summary of its GitHub Actions run ("Android app"). Until Elakku lists it,
the app still works, with a thin bar showing the address on top.

Phones without Chrome (or another browser that supports this) get a simple built-in browser view instead, for
`https://` addresses. A `http://` address opens in a browser tab there.

## Signing: for whoever builds their own copy

GitHub builds and tests the app (`.github/workflows/android.yml`); each release carries it as
`Elakku-Android.apk`. The official repositories sign it with the official key, kept as repository secrets. In a
copy of the repository without those secrets, each build is signed with a throwaway key made for that run. That APK
works, but the next one can't be installed over it (uninstall the old one first), and its fingerprint changes every
time.

For a stable key, make one once and keep it safe (if it's lost, everyone has to uninstall to update):

    keytool -genkeypair -keystore elakku-release.keystore -storetype PKCS12 -alias elakku \
      -keyalg RSA -keysize 3072 -validity 10000 -dname "CN=Elakku"
    base64 -w0 elakku-release.keystore > elakku-release.keystore.b64    # macOS: base64 -i elakku-release.keystore

Then add four repository secrets (Settings → Secrets and variables → Actions):

| Secret | Value |
|---|---|
| `ANDROID_KEYSTORE_B64` | the text in `elakku-release.keystore.b64` |
| `ANDROID_KEYSTORE_PASSWORD` | the password keytool asked for |
| `ANDROID_KEY_ALIAS` | `elakku` |
| `ANDROID_KEY_PASSWORD` | the same password (a PKCS12 keystore has one) |

The next run signs with this key and shows its fingerprint for `ELAKKU_ANDROID_FINGERPRINTS`.

## Building it on your computer

Install [Android Studio](https://developer.android.com/studio), choose **Open**, and pick this `android` folder.
Android Studio fetches the right Gradle by itself (from `gradle/wrapper/gradle-wrapper.properties`; the repository
keeps no wrapper jar). Then **Run ▷** puts the app on a phone or an emulator, and **Build → Generate Signed App
Bundle or APK** makes a signed APK.

On the command line, with Gradle 9.9 and the Android SDK installed: `gradle assembleRelease` in this folder (or run
`gradle wrapper` once to get `./gradlew`).

## How it is made

One Java package (`app.elakku.android`) and Google's
[androidbrowserhelper](https://github.com/GoogleChrome/android-browser-helper):

- `SetupActivity`: the first screen, the `elakku://open` link and "Change address".
- `TwaLauncherActivity`: opens the saved address with `?source=android` added, as a Trusted Web Activity.
- `Address`: which addresses are accepted (tested by `AddressTest`).

The workflow's emulator test (`ci/emulator-test.sh`) starts a fresh Elakku, installs the APK on an Android emulator,
opens the `elakku://open` link, taps **Open**, and passes only when Elakku's log shows the app's visit.
