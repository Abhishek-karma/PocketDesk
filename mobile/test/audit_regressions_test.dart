import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:pocketdesk/core/client.dart';
import 'package:pocketdesk/core/clipboard_sync.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/core/theme.dart';
import 'package:pocketdesk/features/keyboard/clipboard_bar.dart';
import 'package:pocketdesk/features/media/media_screen.dart';

class _FakeClient extends DeskClient {
  _FakeClient()
    : super(
        credentials: const DeviceCredentials(
          host: '127.0.0.1',
          port: 8765,
          fingerprint:
              '0000000000000000000000000000000000000000000000000000000000000000',
          token: 'tok',
          deviceName: 'Phone',
        ),
        onStatus: (_) {},
        onHello: (_, _) {},
        onCaps: (_) {},
        onRtt: (_) {},
        onError: (_) {},
        onAuthFailed: (_) {},
        onFatal: (_) {},
      );

  final StreamController<Map<String, dynamic>> _clipCtrl =
      StreamController<Map<String, dynamic>>.broadcast();
  final StreamController<Map<String, dynamic>> _errCtrl =
      StreamController<Map<String, dynamic>>.broadcast();
  final List<Map<String, dynamic>> sent = [];

  @override
  Stream<Map<String, dynamic>> get clipboardEvents => _clipCtrl.stream;

  @override
  Stream<Map<String, dynamic>> get serverErrors => _errCtrl.stream;

  @override
  bool send(Map<String, dynamic> message) {
    sent.add(message);
    return true;
  }

  void emitClipboardEvent(Map<String, dynamic> event) => _clipCtrl.add(event);

  void emitError(Map<String, dynamic> error) => _errCtrl.add(error);

  @override
  Future<void> dispose() async {
    await _clipCtrl.close();
    await _errCtrl.close();
  }
}

void main() {
  testWidgets('MediaScreen disables controls when disconnected', (tester) async {
    final client = _FakeClient();
    addTearDown(client.dispose);

    await tester.pumpWidget(
      MaterialApp(
        theme: PocketDeskTheme.light(),
        home: Scaffold(
          body: MediaScreen(
            client: client,
            caps: const ['media'],
            connected: true,
          ),
        ),
      ),
    );
    await tester.pump();
    await tester.tap(find.text('Start'));
    await tester.pump();
    expect(find.text('Presenting'), findsOneWidget);
    client.sent.clear();

    await tester.pumpWidget(
      MaterialApp(
        theme: PocketDeskTheme.light(),
        home: Scaffold(
          body: MediaScreen(
            client: client,
            caps: const ['media'],
            connected: false,
          ),
        ),
      ),
    );
    await tester.pump();
    expect(find.text('Presenting'), findsNothing);
    await tester.tap(find.text('Play / Pause'));
    await tester.pump();
    expect(client.sent, isEmpty);
  });

  testWidgets(
    'ClipboardBar ignores unrelated bad_key errors and notes sync only after clipboard_ok',
    (tester) async {
      final client = _FakeClient();
      addTearDown(client.dispose);
      final synced = <String>[];

      await tester.pumpWidget(
        MaterialApp(
          theme: PocketDeskTheme.light(),
          home: Scaffold(
            body: ClipboardBar(
              client: client,
              connected: true,
              available: true,
              readClipboard: () async => 'hello world',
              onSyncedText: synced.add,
            ),
          ),
        ),
      );

      await tester.tap(find.text('Paste on PC'));
      await tester.pump();
      expect(synced, isEmpty);
      expect(client.sent.last['t'], 'clipboard_set');

      client.emitError({'t': 'error', 'code': 'bad_key', 'msg': 'bad key'});
      await tester.pump();
      expect(synced, isEmpty);

      client.emitClipboardEvent({'t': 'clipboard_ok'});
      await tester.pumpAndSettle();
      expect(synced, ['hello world']);
      expect(client.sent.last['t'], 'hotkey');
    },
  );

  test(
    'ClipboardSyncController rejects invalid text and preserves hash on writer error',
    () async {
      var shouldThrow = true;
      final controller = ClipboardSyncController(
        writer: (_) async {
          if (shouldThrow) throw Exception('platform error');
        },
      );
      final invalid = await controller.handleRemoteChanged(
        'bad\x00text',
        foreground: true,
        enabled: true,
        allowed: true,
      );
      expect(invalid, ClipboardSyncOutcome.skippedInvalid);

      final failed = await controller.handleRemoteChanged(
        'valid text',
        foreground: true,
        enabled: true,
        allowed: true,
      );
      expect(failed, ClipboardSyncOutcome.sendFailed);

      shouldThrow = false;
      final retried = await controller.handleRemoteChanged(
        'valid text',
        foreground: true,
        enabled: true,
        allowed: true,
      );
      expect(retried, ClipboardSyncOutcome.appliedRemote);
    },
  );
}
