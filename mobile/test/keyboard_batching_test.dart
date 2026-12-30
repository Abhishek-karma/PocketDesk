import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:pocketdesk/core/client.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/features/keyboard/keyboard_screen.dart';

class _FakeKeyboardClient extends DeskClient {
  _FakeKeyboardClient()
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

  @override
  bool send(Map<String, dynamic> message) {
    sent.add(Map<String, dynamic>.from(message));
    return true;
  }
}

Widget _app(
  _FakeKeyboardClient client, {
  List<String> caps = const ['keyboard', 'key_batch'],
}) {
  return MaterialApp(
    home: Scaffold(
      body: KeyboardScreen(client: client, connected: true, caps: caps),
    ),
  );
}

void main() {
  testWidgets('deleting many characters sends one ordered key_batch', (
    tester,
  ) async {
    final client = _FakeKeyboardClient();
    await tester.pumpWidget(_app(client));
    await tester.enterText(find.byType(TextField), 'abcdefgh');
    await tester.pump();
    expect(client.sent, [
      {'t': 'text', 's': 'abcdefgh'},
    ]);

    client.sent.clear();
    await tester.enterText(find.byType(TextField), 'abc');
    await tester.pump();
    expect(client.sent, [
      {
        't': 'key_batch',
        'keys': ['backspace', 'backspace', 'backspace', 'backspace', 'backspace'],
      },
    ]);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('delete batch splits at 64 keys in order', (tester) async {
    final client = _FakeKeyboardClient();
    await tester.pumpWidget(_app(client));
    await tester.enterText(find.byType(TextField), 'a' * 70);
    await tester.pump();
    client.sent.clear();
    await tester.enterText(find.byType(TextField), '');
    await tester.pump();
    expect(client.sent.length, 2);
    final first = client.sent[0];
    final second = client.sent[1];
    expect(first['t'], 'key_batch');
    expect((first['keys'] as List).length, 64);
    expect(second['t'], 'key_batch');
    expect((second['keys'] as List).length, 6);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('rapid text stays under the server text rate limit', (
    tester,
  ) async {
    final client = _FakeKeyboardClient();
    await tester.pumpWidget(_app(client));
    var text = '';
    for (var i = 0; i < 40; i += 1) {
      text += 'a';
      await tester.enterText(find.byType(TextField), text);
    }
    await tester.pump();
    // Server starts with 20 text tokens and refills 20/s; the client uses a
    // slightly smaller bucket (18) so it never sends more than 18 upfront.
    expect(client.sent.length, lessThanOrEqualTo(18));
    final delivered = client.sent
        .where((m) => m['t'] == 'text')
        .map((m) => (m['s'] as String).length)
        .fold<int>(0, (sum, len) => sum + len);
    expect(delivered, lessThan(40));

    await tester.pump(const Duration(milliseconds: 100));
    final afterTick = client.sent
        .where((m) => m['t'] == 'text')
        .map((m) => (m['s'] as String).length)
        .fold<int>(0, (sum, len) => sum + len);
    expect(afterTick, greaterThan(delivered));
    await tester.pump(const Duration(milliseconds: 300));
    for (final message in client.sent) {
      expect(message['t'], 'text');
    }
    final total = client.sent
        .where((m) => m['t'] == 'text')
        .map((m) => (m['s'] as String).length)
        .fold<int>(0, (sum, len) => sum + len);
    expect(total, 40);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('old server without key_batch cap gets individual key messages', (
    tester,
  ) async {
    final client = _FakeKeyboardClient();
    await tester.pumpWidget(_app(client, caps: const ['keyboard']));
    await tester.enterText(find.byType(TextField), 'abc');
    await tester.pump();
    client.sent.clear();
    await tester.enterText(find.byType(TextField), '');
    await tester.pump();
    expect(client.sent, [
      {'t': 'key', 'k': 'backspace', 'a': 'press'},
      {'t': 'key', 'k': 'backspace', 'a': 'press'},
      {'t': 'key', 'k': 'backspace', 'a': 'press'},
    ]);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
