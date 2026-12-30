import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:pocketdesk/core/client.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/features/touchpad/touchpad_screen.dart';

class _FakeTouchClient extends DeskClient {
  _FakeTouchClient()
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

Future<void> _pumpTouchpad(WidgetTester tester, _FakeTouchClient client) async {
  await tester.pumpWidget(
    MaterialApp(
      home: Scaffold(
        body: TouchpadScreen(
          client: client,
          settings: const AppSettings(haptics: false),
        ),
      ),
    ),
  );
}

void main() {
  testWidgets('high-frequency touchpad moves are coalesced to ~100/s', (
    tester,
  ) async {
    final client = _FakeTouchClient();
    addTearDown(client.dispose);
    await _pumpTouchpad(tester, client);
    final box = tester.getRect(find.byType(TouchpadScreen));
    final start = Offset(box.center.dx, box.center.dy - 40);

    final gesture = await tester.startGesture(start);
    for (var i = 0; i < 30; i += 1) {
      await gesture.moveBy(const Offset(4, 0));
    }
    // No timer tick yet: all 30 pointer events are still coalesced.
    expect(client.sent.where((m) => m['t'] == 'move'), isEmpty);
    await tester.pump(const Duration(milliseconds: 10));
    final moves = client.sent.where((m) => m['t'] == 'move').toList();
    expect(moves.length, 1);
    expect(moves.single['dx'] as int, greaterThan(0));
    await gesture.up();
    await tester.pump(const Duration(milliseconds: 250));
    // One burst of 30 events produced at most one message, not 30.
    expect(
      client.sent.where((m) => m['t'] == 'move').length,
      lessThanOrEqualTo(2),
    );
  });

  testWidgets('pending move is flushed before the up release', (tester) async {
    final client = _FakeTouchClient();
    addTearDown(client.dispose);
    await _pumpTouchpad(tester, client);
    final box = tester.getRect(find.byType(TouchpadScreen));
    final start = Offset(box.center.dx, box.center.dy - 40);

    final gesture = await tester.startGesture(start);
    await tester.pump(const Duration(milliseconds: 360));
    expect(client.sent.last, {'t': 'down', 'b': 'left'});
    await gesture.moveBy(const Offset(30, 0));
    // Release immediately without waiting for the coalescing timer.
    await gesture.up();
    await tester.pump(const Duration(milliseconds: 20));

    final types = client.sent.map((m) => m['t']).toList();
    final moveIndex = types.lastIndexOf('move');
    final upIndex = types.lastIndexOf('up');
    expect(moveIndex, isNot(-1));
    expect(upIndex, greaterThan(moveIndex));
    expect(types.last, 'up');
  });
}
