import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:pocketdesk/core/client.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/core/theme.dart';
import 'package:pocketdesk/features/media/media_screen.dart';

class _FakeMediaClient extends DeskClient {
  _FakeMediaClient()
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
  testWidgets('MediaScreen sends playback, volume, and slide actions', (
    tester,
  ) async {
    final client = _FakeMediaClient();
    addTearDown(client.dispose);

    await tester.pumpWidget(
      MaterialApp(
        theme: PocketDeskTheme.light(),
        home: Scaffold(
          body: MediaScreen(
            client: client,
            caps: const ['media', 'system'],
          ),
        ),
      ),
    );

    await tester.tap(find.text('Play / Pause'));
    await tester.tap(find.text('Volume −'));
    await tester.tap(find.text('Mute'));
    await tester.tap(find.text('Volume +'));
    await tester.tap(find.text('Start'));
    await tester.pump();
    expect(find.text('Presenting'), findsOneWidget);
    await tester.tap(find.text('End'));
    await tester.pump();
    expect(find.text('Presenting'), findsNothing);

    expect(client.sent, [
      {'t': 'media', 'a': 'playpause'},
      {'t': 'media', 'a': 'voldown'},
      {'t': 'media', 'a': 'mute'},
      {'t': 'media', 'a': 'volup'},
      {'t': 'present', 'a': 'start'},
      {'t': 'present', 'a': 'end'},
    ]);
  });

  testWidgets('MediaScreen shows unavailable message without caps', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: PocketDeskTheme.dark(),
        home: const Scaffold(
          body: MediaScreen(client: null, caps: []),
        ),
      ),
    );
    expect(
      find.text('Media controls are unavailable on this PC.'),
      findsOneWidget,
    );
  });
}
