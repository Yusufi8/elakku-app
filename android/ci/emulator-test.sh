#!/usr/bin/env bash
# The emulator test of .github/workflows/android.yml. reactivecircus/android-emulator-runner runs it once the
# emulator is up; a fresh Elakku already answers on this machine's port 8000, its log in $ELAKKU_LOG.
#
#  1. Install the APK and open the link elakku://open?url=http://127.0.0.1:8000. `adb reverse` makes the phone's
#     127.0.0.1:8000 this machine's, which Elakku accepts as "this computer".
#  2. The app must ask "Use http://127.0.0.1:8000 as your Elakku?" and open nothing before the answer. Tap Open
#     (found with `uiautomator dump`, tapped with `input tap`).
#  3. Pass only when Elakku's log shows the app's visit: a request with source=android.
#  4. Close everything and start the app again from its icon (no link): it must go straight to the site, a second
#     visit, without the address screen.
#  5. A link to another address, answered Cancel, changes nothing: the next start still opens this Elakku.
#  6. "Change address" (the long-press shortcut's intent), in dark mode, shows the saved address ready to edit.
# Screenshots of each step go to $SHOTS.
set -euo pipefail

APK=${APK:-Elakku.apk}
SHOTS=${SHOTS:-shots}
LOG=${ELAKKU_LOG:?the log of the Elakku started for this test}
PKG=app.elakku.android
mkdir -p "$SHOTS"

visits() { grep -c "source=android" "$LOG" || true; }
shot() { adb exec-out screencap -p > "$SHOTS/$1.png" || true; }

dump() {  # the views on screen, as XML in ui.xml
  local _
  for _ in 1 2 3 4 5; do
    if adb shell uiautomator dump /sdcard/ui.xml >/dev/null 2>&1 \
        && adb shell cat /sdcard/ui.xml > ui.xml 2>/dev/null && grep -q "<hierarchy" ui.xml; then
      return 0
    fi
    sleep 2
  done
  return 1
}

where() {  # "x y": the centre of the first view showing one of the words (any case), a dialog's main button first
  python3 - "$@" <<'EOF'
import re, sys, xml.etree.ElementTree as ET
words = [w.lower() for w in sys.argv[1:]]
nodes = [n for n in ET.parse("ui.xml").iter("node")
         if ((n.get("text") or "").strip().lower() in words or (n.get("content-desc") or "").strip().lower() in words)
         and n.get("enabled") != "false"]
nodes.sort(key=lambda n: n.get("resource-id") != "android:id/button1")
if nodes:
    x1, y1, x2, y2 = map(int, re.findall(r"\d+", nodes[0].get("bounds")))
    print((x1 + x2) // 2, (y1 + y2) // 2)
EOF
}

tap() {  # tap the view showing one of the words; false when none is on screen
  local xy
  dump || return 1
  xy=$(where "$@")
  [ -n "$xy" ] || return 1
  echo "Tapping a view showing one of: $* (at $xy)"
  # shellcheck disable=SC2086
  adb shell input tap $xy
}

wait_for_visits() {  # until Elakku's log has $1 visits from the app; Chrome's first-run screens are tapped away
  local i again=yes
  for i in $(seq 1 60); do
    if [ "$(visits)" -ge "$1" ]; then
      return 0
    fi
    if [ $((i % 5)) -eq 0 ]; then
      dump && not_responding
      if [ "$again" = yes ] && [ "$i" -ge 15 ] && on_home_screen; then
        # 28 Dec: on a slow emulator Chrome opened and closed before loading the page, back to the home screen.
        # Once, the app is opened again from its icon: a lost address would show the address screen, not this.
        echo "Back on the home screen before Elakku loaded (Chrome closed): opening the app again from its icon"
        again=no
        open_from_icon
        continue
      fi
      tap "Accept & continue" "Accept and continue" "Use without an account" "No thanks" "No, thanks" \
          "Continue" "Got it" "Not now" || true
    fi
    sleep 2
  done
  return 1
}

on_home_screen() {  # the last dump shows only the launcher: neither the app nor Chrome is in front
  grep -q 'package="com.google.android.apps.nexuslauncher"' ui.xml 2>/dev/null \
    && ! grep -q -e 'package="app.elakku.android"' -e 'package="com.android.chrome"' ui.xml
}

fail() {
  echo "FAILED: $*"
  shot failed
  if dump; then head -c 8000 ui.xml; echo; fi
  adb logcat -d > logcat.txt || true
  echo "--- crashes"
  adb logcat -d -b crash || true
  echo "--- the app's own log lines"
  for pid in $(grep -o "Start proc [0-9]*:$PKG" logcat.txt | grep -o "[0-9][0-9]*" | sort -u); do
    awk -v p="$pid" '$3 == p' logcat.txt | tail -60
  done
  echo "--- the system about the app"
  grep -E "ActivityManager|ActivityTaskManager" logcat.txt | grep -i "elakku" | tail -30 || true
  exit 1
}

echo "Browsers on this emulator:"
adb shell pm list packages | grep -i -E "chrome|browser|webview" || true

# Chrome without its first-run screens: it reads this file on emulator images, and when it is the "debug app".
adb shell "echo '_ --disable-fre --no-default-browser-check --no-first-run' > /data/local/tmp/chrome-command-line"
adb shell am set-debug-app --persistent com.android.chrome || true

# No "… isn't responding" boxes for the emulator's own apps: a slow emulator's Pixel Launcher froze on 26 and 28 Dec
# and its box covered Elakku's question for the whole step (45 taps on Wait didn't clear it).
adb shell settings put global hide_error_dialogs 1 || true

adb reverse tcp:8000 tcp:8000
adb install -r "$APK"

not_responding() {  # a slow emulator's own "… isn't responding" box (the Pixel Launcher's) covers the app: close
  # that app (Android starts it again); Wait alone kept it frozen on 26 and 28 Dec. Elakku's own box is a failure.
  if grep -q "isn't responding\|isn&apos;t responding" ui.xml 2>/dev/null; then
    local xy
    if grep -q -i 'text="Elakku[^"]*responding' ui.xml; then
      fail "Elakku itself isn't responding"
    fi
    xy=$(where "Close app")
    [ -n "$xy" ] || xy=$(where "Wait")
    if [ -n "$xy" ]; then
      echo "The emulator showed \"isn't responding\" for one of its own apps: closing it (Android starts it again)"
      # shellcheck disable=SC2086
      adb shell input tap $xy
      sleep 3
    fi
  fi
}

wait_for_text() {  # until a view on screen shows exactly this text
  local _
  for _ in $(seq 1 45); do
    if dump; then
      if grep -q -F "text=\"$1\"" ui.xml; then
        return 0
      fi
      not_responding
    fi
    sleep 2
  done
  return 1
}

open_from_icon() {  # everything closed, then the app started as its icon does
  adb shell input keyevent KEYCODE_HOME
  adb shell am force-stop "$PKG"
  adb shell am force-stop com.android.chrome || true
  sleep 2
  adb shell am start -W -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -n "$PKG/.SetupActivity"
}

echo "== 1. The link fills in the address, and the app asks before it uses it"
before=$(visits)
adb shell am start -W -a android.intent.action.VIEW -d "'elakku://open?url=http%3A%2F%2F127.0.0.1%3A8000'" "$PKG"
wait_for_text "Use http://127.0.0.1:8000 as your Elakku?" \
  || fail "the app didn't ask \"Use http://127.0.0.1:8000 as your Elakku?\""
shot 1-setup-asks
sleep 3
[ "$(visits)" -eq "$before" ] || fail "the app opened the link's address before anyone said yes"

echo "== 2. Open"
xy=$(where Open)
[ -n "$xy" ] || fail "no Open button on screen"
echo "Tapping Open at $xy"
# shellcheck disable=SC2086
adb shell input tap $xy
wait_for_visits $((before + 1)) || fail "Elakku's log shows no visit from the app (source=android) after Open"
echo "Elakku's log:"
grep "source=android" "$LOG" | tail -1
sleep 8
shot 2-site-opened

echo "== 3. Closed and opened again from its icon, the app goes straight to the site"
before=$(visits)
open_from_icon
wait_for_visits $((before + 1)) || fail "no second visit from the app (source=android) when opened from its icon"
echo "Elakku's log:"
grep "source=android" "$LOG" | tail -1
sleep 8
shot 3-opened-again
if dump && grep -q 'resource-id="app.elakku.android:id/address"' ui.xml; then
  fail "the address screen showed again instead of the site"
fi

echo "== 4. A link to another address, answered Cancel, changes nothing"
adb shell am start -W -a android.intent.action.VIEW -d "'elakku://open?url=https%3A%2F%2Fsomeone-else.example'" "$PKG"
wait_for_text "Use https://someone-else.example as your Elakku?" || fail "the app didn't ask about the second link"
shot 4-other-link-asks
tap Cancel || fail "no Cancel button"
wait_for_text "http://127.0.0.1:8000" || fail "after Cancel the field doesn't show the saved address again"
before=$(visits)
open_from_icon
wait_for_visits $((before + 1)) || fail "after Cancel the app no longer opens this Elakku"
echo "Elakku's log:"
grep "source=android" "$LOG" | tail -1

echo "== 5. Change address (the long-press shortcut), in dark mode"
adb shell dumpsys shortcut | grep -o "id=change_address[^,]*" | head -1 || true
adb shell cmd uimode night yes
adb shell am start -W -a app.elakku.android.CHANGE_ADDRESS -n "$PKG/.SetupActivity"
wait_for_text "http://127.0.0.1:8000" || fail "Change address doesn't show the saved address"
sleep 2
shot 5-change-address-dark
adb shell cmd uimode night no

echo "OK: the app asked before using a link's address, opened Elakku, opened it again from its icon, ignored a"
echo "cancelled link, and showed the saved address under Change address"
