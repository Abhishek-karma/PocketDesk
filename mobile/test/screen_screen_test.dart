import 'dart:async';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:pocketdesk/core/client.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/features/screen/screen_screen.dart';

class FakeScreenClient extends DeskClient {
  FakeScreenClient()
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

  final StreamController<Uint8List> _frames =
      StreamController<Uint8List>.broadcast();
  final StreamController<ScreenInfo> _infos =
      StreamController<ScreenInfo>.broadcast();
  final StreamController<Map<String, dynamic>> _errors =
      StreamController<Map<String, dynamic>>.broadcast();
  final List<Map<String, dynamic>> sent = [];

  @override
  Stream<Uint8List> get screenFrames => _frames.stream;

  @override
  Stream<ScreenInfo> get screenInfos => _infos.stream;

  @override
  Stream<Map<String, dynamic>> get serverErrors => _errors.stream;

  @override
  bool send(Map<String, dynamic> message) {
    sent.add(Map<String, dynamic>.from(message));
    return true;
  }

  void emitError(String code, String msg) {
    _errors.add({'t': 'error', 'code': code, 'msg': msg});
  }
}

Widget screenApp(FakeScreenClient client, {bool connected = true}) {
  return MaterialApp(
    home: Scaffold(
      body: ScreenScreen(
        client: client,
        available: true,
        connected: connected,
      ),
    ),
  );
}

void main() {
  testWidgets('reconnect resets screen view and stops stale taps (QA-002)',
      (tester) async {
    final client = FakeScreenClient();
    await tester.pumpWidget(screenApp(client));
    await tester.tap(find.text('Share screen'));
    await tester.pump();
    expect(client.sent.last['t'], 'screen_start');
    expect(find.text('Stop'), findsOneWidget);

    // Connection drops and reconnects on the same client instance.
    await tester.pumpWidget(screenApp(client, connected: false));
    await tester.pump();
    expect(find.text('Share screen'), findsOneWidget);
    await tester.pumpWidget(screenApp(client, connected: true));
    await tester.pump();
    expect(find.text('Share screen'), findsOneWidget);

    final beforeTaps = client.sent.where((m) => m['t'] == 'tap_abs').length;
    await tester.tap(find.text('Press Share screen'));
    await tester.pump();
    expect(client.sent.where((m) => m['t'] == 'tap_abs').length, beforeTaps);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('manual stop clears active state and blocks taps (QA-002)',
      (tester) async {
    final client = FakeScreenClient();
    await tester.pumpWidget(screenApp(client));
    await tester.tap(find.text('Share screen'));
    await tester.pump();
    await tester.tap(find.text('Stop'));
    await tester.pump();
    expect(find.text('Share screen'), findsOneWidget);
    final beforeTaps = client.sent.where((m) => m['t'] == 'tap_abs').length;
    await tester.tap(find.text('Press Share screen'));
    await tester.pump();
    expect(client.sent.where((m) => m['t'] == 'tap_abs').length, beforeTaps);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('stream error returns view to inactive (QA-002)', (tester) async {
    final client = FakeScreenClient();
    await tester.pumpWidget(screenApp(client));
    await tester.tap(find.text('Share screen'));
    await tester.pump();
    expect(find.text('Stop'), findsOneWidget);

    client.emitError('internal', 'screen stream failed');
    await tester.pump();
    expect(find.text('Share screen'), findsOneWidget);
    expect(find.text('screen stream failed'), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('keys row sends phone text and quick keys in paced order',
      (tester) async {
    final client = FakeScreenClient();
    await tester.pumpWidget(screenApp(client));
    await tester.tap(find.text('Share screen'));
    await tester.pump();
    await tester.tap(find.text('Keys'));
    await tester.pump();

    expect(find.text('Tap to open phone keyboard'), findsOneWidget);
    await tester.enterText(find.byType(TextField), 'ab');
    await tester.pump();
    await tester.tap(find.widgetWithText(OutlinedButton, 'esc'));
    await tester.pump();

    final textIndex =
        client.sent.indexWhere((m) => m['t'] == 'text' && m['s'] == 'ab');
    expect(textIndex, greaterThanOrEqualTo(0));
    expect(client.sent.where((m) => m['t'] == 'key'), isEmpty);

    await tester.pump(const Duration(milliseconds: 60));
    final keyIndex =
        client.sent.indexWhere((m) => m['t'] == 'key' && m['k'] == 'esc');
    expect(keyIndex, greaterThan(textIndex));
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('sticky keys clear when the connection drops', (tester) async {
    final client = FakeScreenClient();
    await tester.pumpWidget(screenApp(client));
    await tester.tap(find.text('Share screen'));
    await tester.pump();
    await tester.tap(find.text('Keys'));
    await tester.pump();
    await tester.tap(find.widgetWithText(FilterChip, 'ctrl'));
    await tester.pump();
    expect(
      tester.widget<FilterChip>(find.widgetWithText(FilterChip, 'ctrl')).selected,
      isTrue,
    );

    await tester.pumpWidget(screenApp(client, connected: false));
    await tester.pump();
    expect(
      tester.widget<FilterChip>(find.widgetWithText(FilterChip, 'ctrl')).selected,
      isFalse,
    );
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('rotate toggles landscape and notifies fullscreen',
      (tester) async {
    final client = FakeScreenClient();
    final states = <bool>[];
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ScreenScreen(
            client: client,
            available: true,
            onFullscreenChanged: states.add,
          ),
        ),
      ),
    );
    await tester.tap(find.text('Share screen'));
    await tester.pump();
    await tester.tap(find.byIcon(Icons.screen_rotation));
    await tester.pump();
    expect(states, [true]);
    await tester.tap(find.byIcon(Icons.screen_lock_portrait));
    await tester.pump();
    expect(states, [true, false]);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
