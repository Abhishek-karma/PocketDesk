# PocketDesk mobile

Flutter client for PocketDesk (Android + iOS). It implements the same v1
protocol as the web client, with strict certificate pinning and secure token
storage.

## Requirements

- Flutter 3.x / Dart 3.x
- Android SDK for `flutter run` on Android; Xcode on macOS for iOS
- A PocketDesk server on the same Wi-Fi network

## Run

```bash
cd mobile
flutter pub get
flutter run
```

```bash
flutter analyze
flutter test
```

## Pairing

1. Start the PC server (`python -m pocketdesk`). It prints a QR and a 6-digit
   code.
2. **Scan**: open the Scan tab and point the camera at the QR. The QR contains
   the PC address, one-time code, and certificate fingerprint. The app pins the
   fingerprint and pairs programmatically.
3. **Manual fallback**: if the camera cannot scan, open Manual and enter:
   - PC address and port (default `8765`),
   - the 6-digit code,
   - the full 64-hex certificate fingerprint from the PC pairing URL/console.

The fingerprint is pinned before the token is requested. A changed or spoofed
certificate is rejected before `hello`; re-scan the PC QR if it changes.

mDNS discovery (`_pocketdesk._tcp`) lists nearby servers and fills the address,
but a code and fingerprint are still required to pair. Discovery never grants
trust by itself.

## Features

- Touchpad gestures: move, tap, hold-drag, two-finger scroll/tap, pinch.
- Native-keyboard text input, special keys, sticky modifiers, shortcuts.
- Screen view with monitor selection, tap/long-press, and local pinch zoom.
- Media, presentation, opt-in system controls, and optional **System audio** streaming (Start/Stop + local mute; requires the `audio` cap and v2 `audio.listen` permission; never captures the microphone).
- Phone → PC file upload with progress and incremental SHA-256.
- Settings: sensitivity, scroll speed, natural scrolling, haptics, theme.
- Connection status, RTT, automatic reconnect with jittered backoff.

## Platform notes

- Android permissions: Internet, camera, network state, Wi-Fi multicast, and
  nearby Wi-Fi devices (Android 13+).
- iOS: camera usage, local-network usage, and `_pocketdesk._tcp` Bonjour service
  declarations are in `Info.plist`.
- The server advertises only private-LAN interfaces. Use a VPN such as Tailscale
  only if the server's allowed peer ranges are configured for it.

## Verification status

`flutter analyze`, `flutter test`, and an Android debug APK build pass. The core
Dart client has been exercised against a live server for certificate pinning,
pairing, hello/caps, RTT, touchpad input, screen frames/acks, media actions,
and a checksum-verified file upload.
Real-device acceptance on physical Android/iOS hardware remains a manual release
check.
