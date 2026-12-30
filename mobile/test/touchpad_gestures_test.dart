import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:pocketdesk/core/client.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/features/touchpad/touchpad_math.dart';
import 'package:pocketdesk/features/touchpad/touchpad_rail.dart';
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

void main() {
  test('applyPointerAcceleration keeps slow moves crisp and boosts fast swipes', () {
    final (sx, sy) = applyPointerAcceleration(
      1.0,
      0.0,
      sensitivity: 1.0,
      enabled: true,
    );
    expect(sx, closeTo(1.0, 0.001));
    expect(sy, 0.0);

    final (fx, _) = applyPointerAcceleration(
      15.0,
      0.0,
      sensitivity: 1.0,
      enabled: true,
    );
    expect(fx, greaterThan(15.0));

    final (lx, _) = applyPointerAcceleration(
      15.0,
      0.0,
      sensitivity: 1.0,
      enabled: false,
    );
    expect(lx, closeTo(15.0, 0.001));
  });

  test('ScrollStepAccumulator accumulates fractions and inverts both axes naturally', () {
    final acc = ScrollStepAccumulator(pixelsPerStep: 14.0);
    expect(acc.addDelta(7, 7, speed: 1.0, natural: true), (0, 0));
    expect(acc.addDelta(7, 7, speed: 1.0, natural: true), (-1, -1));
    expect(acc.addDelta(14, -14, speed: 1.0, natural: false), (1, -1));

    acc.startFling(0, 600);
    expect(acc.flinging, isTrue);
    var total = 0;
    for (var i = 0; i < 40; i++) {
      final (_, sy) = acc.flingStep(speed: 1.0, natural: true);
      total += sy;
    }
    expect(total, lessThan(0));
  });

  test('classifyThreeFingerSwipe maps all four directions cleanly', () {
    expect(classifyThreeFingerSwipe(const Offset(0, -60)), ['win', 'tab']);
    expect(classifyThreeFingerSwipe(const Offset(0, 60)), ['win', 'd']);
    expect(classifyThreeFingerSwipe(const Offset(-60, 0)), ['alt', 'tab']);
    expect(
      classifyThreeFingerSwipe(const Offset(60, 0)),
      ['alt', 'shift', 'tab'],
    );
    expect(classifyThreeFingerSwipe(const Offset(10, 10)), isNull);
  });

  testWidgets('double tap sends explicit click n=2 and drag lock ignores palm', (
    tester,
  ) async {
    final client = _FakeTouchClient();
    addTearDown(client.dispose);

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
    final center = tester.getCenter(find.textContaining('Touchpad'));
    final tapPos = Offset(center.dx, center.dy - 120);

    // Double tap within window -> single click(n: 2).
    final g1 = await tester.startGesture(tapPos);
    await g1.up();
    await tester.pump(const Duration(milliseconds: 50));
    final g2 = await tester.startGesture(tapPos);
    await g2.up();
    await tester.pump(const Duration(milliseconds: 250));
    expect(client.sent, [
      {'t': 'click', 'b': 'left', 'n': 2},
    ]);

    // Drag lock holds left button, ignores extra finger, releases on tap.
    client.sent.clear();
    await tester.tap(find.text('Drag lock'));
    await tester.pump();
    expect(client.sent, [
      {'t': 'down', 'b': 'left'},
    ]);
    final palm1 = await tester.startGesture(tapPos, pointer: 10);
    final palm2 = await tester.startGesture(
      tapPos + const Offset(20, 0),
      pointer: 11,
    );
    await palm2.up();
    await palm1.up();
    await tester.pump(const Duration(milliseconds: 250));
    // Short single tap releases drag lock.
    expect(client.sent.last, {'t': 'up', 'b': 'left'});
  });

  testWidgets('scrollRailOnLeft places ScrollRail on left edge and 3-finger tap middle clicks', (
    tester,
  ) async {
    final client = _FakeTouchClient();
    addTearDown(client.dispose);

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: TouchpadScreen(
            client: client,
            settings: const AppSettings(
              haptics: false,
              scrollRailOnLeft: true,
            ),
          ),
        ),
      ),
    );

    final railX = tester.getTopLeft(find.byType(ScrollRail)).dx;
    final padX = tester.getTopLeft(find.text('Drag lock')).dx;
    expect(railX, lessThan(padX));

    final p1 = await tester.startGesture(const Offset(250, 200), pointer: 1);
    final p2 = await tester.startGesture(const Offset(280, 200), pointer: 2);
    final p3 = await tester.startGesture(const Offset(310, 200), pointer: 3);
    await p1.up();
    await p2.up();
    await p3.up();
    await tester.pump(const Duration(milliseconds: 50));
    expect(client.sent, [
      {'t': 'click', 'b': 'middle', 'n': 1},
    ]);
  });

  testWidgets('horizontal two-finger scroll does not trigger pinch zoom', (
    tester,
  ) async {
    final client = _FakeTouchClient();
    addTearDown(client.dispose);

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: TouchpadScreen(
            client: client,
            settings: const AppSettings(haptics: false, naturalScrolling: false),
          ),
        ),
      ),
    );

    final p1 = await tester.startGesture(const Offset(220, 200), pointer: 1);
    final p2 = await tester.startGesture(const Offset(280, 200), pointer: 2);
    for (var i = 0; i < 6; i++) {
      await p1.moveBy(const Offset(10, 0));
      await p2.moveBy(const Offset(10, 0));
    }
    await p1.up();
    await p2.up();
    await tester.pump();
    expect(client.sent.any((m) => m['t'] == 'zoom'), isFalse);
    expect(client.sent.any((m) => m['t'] == 'scroll'), isTrue);
  });
}
