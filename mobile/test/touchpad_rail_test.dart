import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:pocketdesk/core/client.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/features/touchpad/touchpad_rail.dart';

class FakeRailClient extends DeskClient {
  FakeRailClient()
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
  testWidgets('scroll rail sends scroll steps and never sends move',
      (tester) async {
    final client = FakeRailClient();
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: Center(
            child: SizedBox(
              width: 44,
              height: 400,
              child: ScrollRail(
                client: client,
                settings: const AppSettings(haptics: false),
              ),
            ),
          ),
        ),
      ),
    );

    await tester.drag(find.byType(ScrollRail), const Offset(0, 100));
    await tester.pump(const Duration(milliseconds: 100));
    expect(client.sent, isNotEmpty);
    expect(client.sent.every((m) => m['t'] == 'scroll'), isTrue);
    expect(
      client.sent.where((m) => m['t'] == 'scroll').fold<int>(
            0,
            (sum, m) => sum + (m['dy'] as int),
          ),
      lessThan(0),
      reason: 'dragging down scrolls the page down (negative wheel dy)',
    );
    expect(client.sent.any((m) => m['t'] == 'move'), isFalse);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
