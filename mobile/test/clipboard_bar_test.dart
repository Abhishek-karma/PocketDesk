import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:pocketdesk/core/client.dart';
import 'package:pocketdesk/core/custom_shortcuts.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/features/keyboard/clipboard_bar.dart';
import 'package:pocketdesk/features/keyboard/keyboard_screen.dart';

class _ClipFakeClient extends DeskClient {
  _ClipFakeClient()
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
  test('validateOutgoingClipboardText enforces limits and Unicode safety', () {
    expect(validateOutgoingClipboardText('Hello ñ 😀 日本語\r\n\t'), isNull);
    expect(validateOutgoingClipboardText(''), isNull);
    expect(
      validateOutgoingClipboardText('a' * (maxClipboardChars + 1)),
      isNotNull,
    );
    expect(
      validateOutgoingClipboardText('😀' * (maxClipboardUtf8Bytes ~/ 4 + 1)),
      isNotNull,
    );
    expect(validateOutgoingClipboardText('bad\x00nul'), isNotNull);
    expect(validateOutgoingClipboardText('bad\x07bell'), isNotNull);
    expect(
      validateOutgoingClipboardText(String.fromCharCode(0xD800)),
      isNotNull,
    );
  });

  testWidgets('clipboard buttons send and fetch Unicode only on tap', (
    tester,
  ) async {
    final client = _ClipFakeClient();
    addTearDown(client.dispose);
    var localClipboard = 'Phone ñ 😀 日本語';

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ClipboardBar(
            client: client,
            connected: true,
            available: true,
            readClipboard: () async => localClipboard,
            writeClipboard: (text) async => localClipboard = text,
          ),
        ),
      ),
    );

    // Never auto-syncs on mount.
    expect(client.sent, isEmpty);

    await tester.tap(find.text('Paste on PC'));
    await tester.pump();
    expect(client.sent, [
      {'t': 'clipboard_set', 's': 'Phone ñ 😀 日本語'},
    ]);
    // Ctrl+V MUST NOT be sent before clipboard_ok arrives.
    client.clipController.add({'t': 'clipboard_ok'});
    await tester.pump();
    expect(client.sent, [
      {'t': 'clipboard_set', 's': 'Phone ñ 😀 日本語'},
      {'t': 'hotkey', 'keys': ['ctrl', 'v']},
    ]);
    expect(find.textContaining('Pasted 13 chars'), findsOneWidget);

    await tester.tap(find.text('Copy from PC'));
    await tester.pump();
    expect(client.sent.last, {'t': 'clipboard_get'});
    client.clipController.add({
      't': 'clipboard_data',
      's': 'PC 🚀 text',
      'truncated': true,
    });
    await tester.pump();
    expect(localClipboard, 'PC 🚀 text');
    expect(find.textContaining('(truncated)'), findsOneWidget);
  });

  testWidgets('custom shortcut button sends hotkey and opens add dialog', (
    tester,
  ) async {
    final client = _ClipFakeClient();
    addTearDown(client.dispose);
    var shortcuts = const [
      CustomShortcut(id: 'sc1', label: 'Save', keys: ['ctrl', 's']),
    ];

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: StatefulBuilder(
            builder: (context, setState) => KeyboardScreen(
              client: client,
              connected: true,
              caps: const ['clipboard'],
              customShortcuts: shortcuts,
              onCustomShortcutsChanged: (next) =>
                  setState(() => shortcuts = next),
            ),
          ),
        ),
      ),
    );

    await tester.tap(find.text('Save'));
    await tester.pump(const Duration(milliseconds: 60));
    expect(client.sent, [
      {'t': 'hotkey', 'keys': ['ctrl', 's']},
    ]);

    await tester.tap(find.text('Add shortcut'));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.widgetWithText(TextField, 'Button label'),
      'Save As',
    );
    await tester.tap(find.widgetWithText(FilledButton, 'Save'));
    await tester.pumpAndSettle();

    expect(shortcuts.length, 2);
    expect(shortcuts.last.label, 'Save As');
    expect(shortcuts.last.keys, ['ctrl', 's']);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
