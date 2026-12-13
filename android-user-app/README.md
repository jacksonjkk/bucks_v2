# Buckshots Signals — Android user app

Independent native Android project for signal consumers. All Android sources,
resources, build outputs and tests stay in this folder. The admin dashboard and
Python engine remain in the parent project. The backend Docker image excludes
this folder.

## What works in this version

- Signal cards for all pairs returned by the server: direction, entry, TP, SL,
  setup, grade, reward/risk and the original trade time.
- All / Active / Closed filters, plus a live-price watchlist.
- Local search on Signals (pair, BUY/SELL or LONG/SHORT, setup, grade and
  status) and Watchlist (pair/currency). Search accepts `EURUSD`, `EUR/USD`
  and multiple words such as `buy eur`. It combines with the status tabs.
- Clear-search buttons, result counts and no-match states. Signals and
  Watchlist keep separate queries; automatic refresh keeps the search field
  and keyboard attached. Search covers the currently fetched feed.
- Read-only backend refresh every 15 seconds while the app is open.
- Independent Deriv public tick stream for market prices. Quotes older than
  30 seconds, missing quotes and disconnected streams are not labelled live.
- Backend candle freshness check; delayed data shows a warning.
- Backend trade outcomes are authoritative. A phone quote crossing TP/SL does
  not independently close a simulated trade.
- Share/copy signal levels, saved server address and filter.
- Explicit optional preview mode with sample cards and prices. Preview data
  never mixes with a connected server's feed.
- No charts, replay/sync buttons, admin functions or account-trading commands.
- Portrait orientation on phones; saved screen/filter state on recreation.

The current backend runs in **shadow mode**. The user interface calls its
outputs **signals**; this wording does not change the backend's bar-based
execution model or place broker orders. Closed trades retain their dates and
are not presented as new entries. The separate visual CHoCH 1:2 positions from
the admin chart are not included as user signals. Optional sample preview data
remains explicitly labelled.

## Install the APK

The generated development build is:

```text
app/build/outputs/apk/debug/buckshots-signals-debug.apk
```

Copy it to an Android phone and open it to install. Android 8.0 / API 26 or
later is required. This is a debug-signed development APK, not a Play Store
release.

Open the app and choose **Connect server** (or **Settings → Change server**):

- Android emulator: `http://10.0.2.2:8001`
- Physical phone on the same Wi-Fi as the Docker host:
  `http://YOUR_COMPUTER_LAN_IP:8001`, for example `http://192.168.1.10:8001`.
- Hosted service: `https://YOUR_SIGNAL_SERVER`.

`localhost` on a phone means the phone itself, not the computer. The computer's
Docker app must be running and its port 8001 reachable from the phone. Test the
same address with `/api/status` in the phone browser if connection fails.

No Deriv API key belongs in the user app. Its price connection follows Deriv's
[public market-data workflow](https://developers.deriv.com/docs/workflows/)
using the [public WebSocket endpoint](https://developers.deriv.com/docs/options/ws-public/).

The debug build permits HTTP for local development. Release builds reject
HTTP and require HTTPS. Preview mode is available without a server; its sample
status is displayed throughout the app.

### Debug on a USB-connected phone

With USB debugging enabled and the computer authorized on the phone, run in a
normal PC terminal:

```bash
python3 tools/debug_phone.py
```

The helper selects one authorized device, installs this APK and preserves its
saved server address. It restarts only this development app. With multiple
devices, add `--serial YOUR_SERIAL`.

To explicitly use the hosted AWS service:

```bash
python3 tools/debug_phone.py --server https://serialbucks.duckdns.org
```

For local development over USB, opt into forwarding:

```bash
python3 tools/debug_phone.py --usb
```

The USB option forwards PC port 8001 and configures `http://127.0.0.1:8001`.
The backend must then be running on the PC; use `--port OTHER_PORT` if needed.

It saves an app screenshot under `app/build/device/phone-screen.png` when it
can verify the app is foregrounded. Only the explicit `--usb` connection needs
the cable to keep working. The hosted server does not.

### Collect an app crash

After reproducing a crash, run before reinstalling:

```bash
python3 tools/collect_crash.py
```

It saves `app/build/device/buckshots-crash-report.txt`, including this app's
Java crash blocks and its exit history when available. Version 0.1.1 also keeps
its latest Java exception in private app storage for this helper to retrieve.
The helper does not restart the phone/app or clear log buffers. An absent Java
stack may mean an OS/native exit or ANR rather than a Java exception.

## Build in Android Studio

Open **this folder**, not the parent Python project. Install SDK platform 35
and Android build-tools 35.0.0. Use JDK 17 or 21, then:

```bash
./gradlew assembleDebug
```

Windows:

```bat
gradlew.bat assembleDebug
```

Gradle uses Android Gradle Plugin 8.9.1 and Gradle 8.14. First-time dependency
resolution may require internet access. There are no third-party runtime
dependencies: the UI uses native Android views and the quote client uses TLS
and WebSocket framing with Java's platform APIs.

### Offline build using an installed SDK

The included builder produces a signed debug APK without downloading Gradle
dependencies:

```bash
python3 tools/build_debug.py
```

It discovers `ANDROID_HOME` / `ANDROID_SDK_ROOT`, then `~/Android/Sdk`. Specify
paths if needed:

```bash
python3 tools/build_debug.py --sdk /path/to/Android/Sdk --java-home /path/to/jdk
```

The script writes only under `app/build/`. Its generated debug keystore is for
local testing only. Rebuilding with a different signing key may require
uninstalling the previously installed debug app.

## Tests and validation

```bash
python3 tools/test_client.py
```

These JDK tests cover fresh/stale/future quotes, last-closed candle age, trade
status separation, WebSocket payload limits and truncation, ping handling and
mandatory client masking. APK creation additionally compiles every Android
source, links resources and verifies signature/alignment.

The first APK was built and signature/alignment checks passed. Interactive
device/emulator testing was blocked in the coding environment because ADB
cannot bind its local socket. Real-network feed connectivity and visual/device
behavior still need testing on the user's phone or emulator.

## Backend contract

The app calls only:

| Endpoint | Purpose |
|---|---|
| `GET /api/status` | Symbol list, candle timestamps, engine mode |
| `GET /api/signals?limit=200` | Latest 200 signal records across pairs |
| Deriv public WebSocket `ticks` subscriptions | Current market prices |

There is no need to change or rebuild the backend to try this client. The
signal stream comes from the existing engine and may contain historical trades.
Stable backend IDs deduplicate records. A refreshed historical trade is never
turned into a “new signal” notification.

## Next production work

This first build updates while open; it does **not** include background push
notifications, sign-in, subscriptions or Play Store distribution. User
authentication, protected/admin-separated API routes and durable signal
lifecycle delivery must be implemented before publishing it to customers.
The current admin backend does not enforce user authentication.

## Project map

```text
android-user-app/
  app/src/main/java/com/buckshots/signals/
    MainActivity.java        Native screens and lifecycle
    Signal.java              Signal model
    SignalRepository.java    Read-only backend adapter
    FeedPolicy.java          Freshness and status rules
    LiveQuoteClient.java     Public Deriv TLS quote stream
    WebSocketFrames.java     WebSocket framing
  app/src/main/res/          Theme and app icon
  app/src/debug/             Local-development HTTP configuration
  gradle/wrapper/            Gradle wrapper
  tools/                    Offline APK build and test commands
  tests/                    Client policy/protocol checks
```
