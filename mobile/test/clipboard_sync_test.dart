import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:pocketdesk/core/clipboard_sync.dart';
import 'package:pocketdesk/core/client.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/features/keyboard/clipboard_bar.dart';

class _SyncFakeClient extends DeskClient {
  _SyncFakeClient()
    : super(
        credentials: const DeviceCredentials(
          host: '127.0.0.1',
          port: 1,
          fingerprint: '00',
          token: 'token',
          deviceName: 'test',
        ),
        onStatus: (_) {},
        onHello: (_, _) {},
        onCaps: (_) {},
        onRtt: (_) {},
        onError: (_) {},
        onAuthFailed: (_) {},
        onFatal: (_) {},
      );

  final List<Map<String, dynamic>> sent = [];
  final StreamController<Map<String, dynamic>> clipController =
      StreamController<Map<String, dynamic>>.broadcast();
  final StreamController<Map<String, dynamic>> errController =
      StreamController<Map<String, dynamic>>.broadcast();

  @override
  Stream<Map<String, dynamic>> get clipboardEvents => clipController.stream;

  @override
  Stream<Map<String, dynamic>> get serverErrors => errController.stream;

  @override
  bool send(Map<String, dynamic> message) {
    sent.add(Map<String, dynamic>.from(message));
    return true;
  }

  @override
  Future<void> dispose() async {
    await clipController.close();
    await errController.close();
    await super.dispose();
  }
}

void main() {
  test('ClipboardSyncController prevents echo loops and skips sensitive/large/Unicode edge cases', () async {
    var phone = const ClipboardReadResult(text: 'Hello ñ 😀 日本語');
    final written = <String>[];
    final sent = <Map<String, dynamic>>[];
    final sync = ClipboardSyncController(
      reader: () async => phone,
      writer: (text) async {
        written.add(text);
        phone = ClipboardReadResult(text: text);
      },
    );

    bool send(Map<String, dynamic> m) {
      sent.add(m);
      return true;
    }

    // Opted out: does nothing.
    expect(
      await sync.checkPhoneOnResume(
        foreground: true,
        enabled: false,
        connected: true,
        allowed: true,
        send: send,
      ),
      ClipboardSyncOutcome.skippedDisabled,
    );
    expect(sent, isEmpty);

    // Foreground watch enabled.
    sync.updateWatch(
      foreground: true,
      enabled: true,
      connected: true,
      allowed: true,
      send: send,
    );
    expect(sync.isWatching, isTrue);
    expect(sent.last, {'t': 'clipboard_watch', 'enabled': true});

    // Resume sends Unicode text once; repeating resume suppresses duplicate.
    expect(
      await sync.checkPhoneOnResume(
        foreground: true,
        enabled: true,
        connected: true,
        allowed: true,
        send: send,
      ),
      ClipboardSyncOutcome.sent,
    );
    expect(sent.last, {'t': 'clipboard_set', 's': 'Hello ñ 😀 日本語'});
    expect(
      await sync.checkPhoneOnResume(
        foreground: true,
        enabled: true,
        connected: true,
        allowed: true,
        send: send,
      ),
      ClipboardSyncOutcome.skippedDuplicate,
    );

    // Echo of same text from PC is suppressed (no phone rewrite).
    expect(
      await sync.handleRemoteChanged(
        'Hello ñ 😀 日本語',
        foreground: true,
        enabled: true,
        allowed: true,
      ),
      ClipboardSyncOutcome.skippedDuplicate,
    );
    expect(written, isEmpty);

    // Genuine remote change writes locally, then resume does NOT echo back.
    expect(
      await sync.handleRemoteChanged(
        'From PC 🚀',
        foreground: true,
        enabled: true,
        allowed: true,
      ),
      ClipboardSyncOutcome.appliedRemote,
    );
    expect(written, ['From PC 🚀']);
    expect(
      await sync.checkPhoneOnResume(
        foreground: true,
        enabled: true,
        connected: true,
        allowed: true,
        send: send,
      ),
      ClipboardSyncOutcome.skippedDuplicate,
    );

    // Sensitive content is skipped without sending.
    phone = const ClipboardReadResult(sensitive: true);
    expect(
      await sync.checkPhoneOnResume(
        foreground: true,
        enabled: true,
        connected: true,
        allowed: true,
        send: send,
      ),
      ClipboardSyncOutcome.skippedSensitive,
    );

    // Oversized text and lone surrogates are skipped safely.
    phone = ClipboardReadResult(text: 'a' * (maxClipboardChars + 1));
    expect(
      await sync.checkPhoneOnResume(
        foreground: true,
        enabled: true,
        connected: true,
        allowed: true,
        send: send,
      ),
      ClipboardSyncOutcome.skippedInvalid,
    );
    phone = ClipboardReadResult(text: String.fromCharCode(0xD800));
    expect(
      await sync.checkPhoneOnResume(
        foreground: true,
        enabled: true,
        connected: true,
        allowed: true,
        send: send,
      ),
      ClipboardSyncOutcome.skippedInvalid,
    );

    // Backgrounding disables watching immediately.
    sync.updateWatch(
      foreground: false,
      enabled: true,
      connected: true,
      allowed: true,
      send: send,
    );
    expect(sync.isWatching, isFalse);
    expect(sent.last, {'t': 'clipboard_watch', 'enabled': false});

    // Revoked permission stops watching and skips remote pushes.
    sync.updateWatch(
      foreground: true,
      enabled: true,
      connected: true,
      allowed: false,
      send: send,
    );
    expect(sync.isWatching, isFalse);
    expect(
      await sync.handleRemoteChanged(
        'Blocked',
        foreground: true,
        enabled: true,
        allowed: false,
      ),
      ClipboardSyncOutcome.skippedDisabled,
    );
  });

  testWidgets('Paste on PC refuses Ctrl+V on error, disconnect, and revoked permission', (
    tester,
  ) async {
    final client = _SyncFakeClient();
    addTearDown(client.dispose);

    Future<void> pump({
      required bool connected,
      required bool allowed,
    }) async {
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: ClipboardBar(
              client: client,
              connected: connected,
              available: true,
              allowed: allowed,
              readClipboard: () async => 'secret text',
              writeClipboard: (_) async {},
            ),
          ),
        ),
      );
    }

    // Server replies forbidden -> NO Ctrl+V sent.
    await pump(connected: true, allowed: true);
    await tester.tap(find.text('Paste on PC'));
    await tester.pump();
    expect(client.sent.length, 1);
    client.errController.add({
      't': 'error',
      'code': 'forbidden',
      'msg': 'permission denied',
    });
    await tester.pump();
    expect(client.sent.any((m) => m['t'] == 'hotkey'), isFalse);

    // Disconnect while awaiting clipboard_ok -> NO Ctrl+V sent.
    client.sent.clear();
    await tester.tap(find.text('Paste on PC'));
    await tester.pump();
    await pump(connected: false, allowed: true);
    await tester.pump();
    expect(client.sent.any((m) => m['t'] == 'hotkey'), isFalse);

    // Revoked permission disables button and shows clear reason.
    await pump(connected: true, allowed: false);
    expect(find.textContaining('clipboard.text'), findsOneWidget);
  });
}
