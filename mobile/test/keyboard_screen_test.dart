import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:pocketdesk/core/client.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/features/keyboard/keyboard_screen.dart';

class FakeDeskClient extends DeskClient {
  FakeDeskClient()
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
  bool accept = true;

  @override
  bool send(Map<String, dynamic> message) {
    if (!accept) return false;
    sent.add(Map<String, dynamic>.from(message));
    return true;
  }
}

Widget keyboardApp(FakeDeskClient client, {bool connected = true}) {
  return MaterialApp(
    home: Scaffold(
      body: KeyboardScreen(client: client, connected: connected),
    ),
  );
}

void main() {
  testWidgets('special keys and shortcuts stay after queued text (QA-005)',
      (tester) async {
    final client = FakeDeskClient();
    await tester.pumpWidget(keyboardApp(client));
    await tester.enterText(find.byType(TextField), 'a' * 300);
    await tester.tap(find.text('Copy'));
    await tester.pump(const Duration(milliseconds: 60));
    await tester.pump(const Duration(milliseconds: 60));

    expect(client.sent.length, 3);
    expect(client.sent[0], {'t': 'text', 's': 'a' * 256});
    expect(client.sent[1], {'t': 'text', 's': 'a' * 44});
    expect(client.sent[2], {'t': 'hotkey', 'keys': ['ctrl', 'c']});
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('offline input is discarded and reset before reconnect (QA-004)',
      (tester) async {
    final client = FakeDeskClient();
    await tester.pumpWidget(keyboardApp(client));
    await tester.enterText(find.byType(TextField), 'hello');
    await tester.pump(const Duration(milliseconds: 60));
    expect(client.sent, [
      {'t': 'text', 's': 'hello'},
    ]);

    // Disconnect: the field is disabled and cleared, with no backspaces sent.
    client.sent.clear();
    await tester.pumpWidget(keyboardApp(client, connected: false));
    await tester.pump();
    final field = tester.widget<TextField>(find.byType(TextField));
    expect(field.enabled, isFalse);
    expect(field.controller?.text, isEmpty);
    expect(client.sent, isEmpty);

    // Reconnect and type fresh text: only the new text is sent.
    await tester.pumpWidget(keyboardApp(client, connected: true));
    await tester.pump();
    await tester.enterText(find.byType(TextField), 'hi');
    await tester.pump(const Duration(milliseconds: 60));
    expect(client.sent, [
      {'t': 'text', 's': 'hi'},
    ]);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('failed send clears local baseline instead of desyncing (QA-004)',
      (tester) async {
    final client = FakeDeskClient()..accept = false;
    await tester.pumpWidget(keyboardApp(client));
    await tester.enterText(find.byType(TextField), 'lost');
    await tester.pump(const Duration(milliseconds: 60));
    expect(client.sent, isEmpty);
    final field = tester.widget<TextField>(find.byType(TextField));
    expect(field.controller?.text, isEmpty);

    client.accept = true;
    await tester.enterText(find.byType(TextField), 'ok');
    await tester.pump(const Duration(milliseconds: 60));
    expect(client.sent, [
      {'t': 'text', 's': 'ok'},
    ]);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('pinned Bksp works on empty field and Clear resets locally',
      (tester) async {
    final client = FakeDeskClient();
    await tester.pumpWidget(keyboardApp(client));
    await tester.tap(find.text('Bksp').last);
    await tester.pump(const Duration(milliseconds: 60));
    expect(client.sent, [
      {'t': 'key', 'k': 'backspace', 'a': 'press'},
    ]);

    client.sent.clear();
    await tester.enterText(find.byType(TextField), 'hello');
    await tester.pump(const Duration(milliseconds: 60));
    expect(client.sent, [
      {'t': 'text', 's': 'hello'},
    ]);
    client.sent.clear();
    await tester.tap(find.byTooltip('Clear field'));
    await tester.pump(const Duration(milliseconds: 60));
    final field = tester.widget<TextField>(find.byType(TextField));
    expect(field.controller?.text, isEmpty);
    expect(client.sent, isEmpty);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('sticky modifier intercepts typed char and double-tap locks',
      (tester) async {
    final client = FakeDeskClient();
    await tester.pumpWidget(keyboardApp(client));
    // One tap: Ctrl is one-shot.
    await tester.tap(find.text('Ctrl').last);
    await tester.pump();
    await tester.enterText(find.byType(TextField), 'a');
    await tester.pump(const Duration(milliseconds: 60));
    expect(client.sent, [
      {
        't': 'hotkey',
        'keys': ['ctrl', 'a'],
      },
    ]);
    expect(find.text('Release all'), findsNothing);

    // Double tap: Ctrl is locked and stays active across multiple keys.
    client.sent.clear();
    await tester.tap(find.text('Ctrl').last);
    await tester.pump();
    await tester.tap(find.text('Ctrl').last);
    await tester.pump();
    expect(find.textContaining('CTRL (locked)'), findsOneWidget);
    await tester.enterText(find.byType(TextField), 'c');
    await tester.pump(const Duration(milliseconds: 60));
    await tester.enterText(find.byType(TextField), 'v');
    await tester.pump(const Duration(milliseconds: 60));
    expect(client.sent, [
      {
        't': 'hotkey',
        'keys': ['ctrl', 'c'],
      },
      {
        't': 'hotkey',
        'keys': ['ctrl', 'v'],
      },
    ]);
    await tester.tap(find.text('Release all'));
    await tester.pump();
    expect(find.text('Release all'), findsNothing);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('Switch app holds alt and releases on Done', (tester) async {
    final client = FakeDeskClient();
    await tester.pumpWidget(keyboardApp(client));
    await tester.tap(find.text('Switch app'));
    await tester.pump(const Duration(milliseconds: 60));
    await tester.pump(const Duration(milliseconds: 60));
    expect(find.text('Alt+Tab active'), findsOneWidget);
    await tester.tap(find.text('→').first);
    await tester.pump(const Duration(milliseconds: 60));
    await tester.tap(find.text('Done'));
    await tester.pump(const Duration(milliseconds: 60));

    expect(client.sent, [
      {'t': 'key', 'k': 'alt', 'a': 'down'},
      {'t': 'key', 'k': 'tab', 'a': 'press'},
      {'t': 'key', 'k': 'right', 'a': 'press'},
      {'t': 'key', 'k': 'alt', 'a': 'up'},
    ]);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('Private mode obscures text and disables IME learning',
      (tester) async {
    final client = FakeDeskClient();
    await tester.pumpWidget(keyboardApp(client));
    await tester.tap(find.text('Private'));
    await tester.pump();
    final field = tester.widget<TextField>(find.byType(TextField));
    expect(field.obscureText, isTrue);
    expect(field.autocorrect, isFalse);
    expect(field.enableSuggestions, isFalse);
    expect(field.enableIMEPersonalizedLearning, isFalse);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
