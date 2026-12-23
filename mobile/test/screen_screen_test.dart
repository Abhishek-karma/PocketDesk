import 'dart:async';
import 'dart:convert';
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

  void emitFrame(Uint8List frame) {
    _frames.add(frame);
  }
}

Widget screenApp(
  FakeScreenClient client, {
  bool connected = true,
  AppSettings settings = const AppSettings(),
  ValueChanged<AppSettings>? onSettingsChanged,
}) {
  return MaterialApp(
    home: Scaffold(
      body: ScreenScreen(
        client: client,
        available: true,
        connected: connected,
        settings: settings,
        onSettingsChanged: onSettingsChanged,
      ),
    ),
  );
}

const _tinyJpegBase64 =
    '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0a'
    'HBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIy'
    'MjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAACAAID'
    'ASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUF'
    'BAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0'
    'NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKj'
    'pKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QA'
    'HwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEE'
    'BSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZH'
    'SElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0'
    'tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDy'
    'Oiiiuw5D/9k=';

Uint8List fakeFrame({int width = 320, int height = 180}) {
  final jpeg = base64Decode(_tinyJpegBase64);
  final bytes = Uint8List(9 + jpeg.length);
  bytes[0] = 0x01;
  bytes[5] = width >> 8;
  bytes[6] = width & 0xff;
  bytes[7] = height >> 8;
  bytes[8] = height & 0xff;
  bytes.setRange(9, bytes.length, jpeg);
  return bytes;
}

void main() {
  testWidgets('reconnect auto-resumes an active stream (QA-002, F10)',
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
    final beforeTaps = client.sent.where((m) => m['t'] == 'tap_abs').length;
    await tester.tap(find.text('Press Share screen'));
    await tester.pump();
    expect(client.sent.where((m) => m['t'] == 'tap_abs').length, beforeTaps);

    await tester.pumpWidget(screenApp(client, connected: true));
    await tester.pump();
    expect(find.text('Stop'), findsOneWidget);
    expect(
      client.sent.where((m) => m['t'] == 'screen_start').length,
      2,
      reason: 'an active stream resumes after reconnect',
    );
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('manual stop does not auto-resume after reconnect',
      (tester) async {
    final client = FakeScreenClient();
    await tester.pumpWidget(screenApp(client));
    await tester.tap(find.text('Share screen'));
    await tester.pump();
    await tester.tap(find.text('Stop'));
    await tester.pump();
    await tester.pumpWidget(screenApp(client, connected: false));
    await tester.pump();
    await tester.pumpWidget(screenApp(client, connected: true));
    await tester.pump();
    expect(find.text('Share screen'), findsOneWidget);
    expect(client.sent.where((m) => m['t'] == 'screen_start').length, 1);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('background pauses and foreground resumes the stream',
      (tester) async {
    final client = FakeScreenClient();
    await tester.pumpWidget(screenApp(client));
    await tester.tap(find.text('Share screen'));
    await tester.pump();
    expect(client.sent.where((m) => m['t'] == 'screen_start').length, 1);

    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await tester.pump();
    expect(find.text('Share screen'), findsOneWidget);
    expect(client.sent.any((m) => m['t'] == 'screen_stop'), isTrue);

    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pump();
    expect(find.text('Stop'), findsOneWidget);
    expect(client.sent.where((m) => m['t'] == 'screen_start').length, 2);
    await tester.pumpWidget(const SizedBox.shrink());
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
  });

  testWidgets('preset selection sends screen_update and uses preset values',
      (tester) async {
    final client = FakeScreenClient();
    AppSettings settings = const AppSettings();
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: StatefulBuilder(
            builder: (context, setState) => ScreenScreen(
              client: client,
              available: true,
              settings: settings,
              onSettingsChanged: (next) {
                setState(() => settings = next);
              },
            ),
          ),
        ),
      ),
    );
    await tester.tap(find.text('Share screen'));
    await tester.pump();
    await tester.tap(find.text('Balanced'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Sharp').last);
    await tester.pumpAndSettle();
    expect(settings.screenPreset, 'sharp');
    final update = client.sent.lastWhere((m) => m['t'] == 'screen_update');
    expect(update['fps'], 20);
    expect(update['quality'], 80);
    expect(update['scale'], 0.75);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('stats overlay shows live frame information', (tester) async {
    final client = FakeScreenClient();
    await tester.pumpWidget(
      screenApp(client, settings: const AppSettings(screenShowStats: true)),
    );
    await tester.tap(find.text('Share screen'));
    await tester.pump();
    client.emitFrame(fakeFrame());
    await tester.pump(const Duration(milliseconds: 20));
    await tester.pump(const Duration(seconds: 1));
    expect(find.textContaining('fps'), findsOneWidget);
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

  testWidgets('precision loupe crosshair maps taps above the finger',
      (tester) async {
    Future<double> tapCenterY({required bool loupe}) async {
      final client = FakeScreenClient();
      await tester.pumpWidget(
        screenApp(
          client,
          settings: AppSettings(screenPrecisionLoupe: loupe),
        ),
      );
      await tester.tap(find.text('Share screen'));
      await tester.pump();
      final target = find.text('Press Share screen');
      await tester.tap(target);
      await tester.pump();
      final tap = client.sent.lastWhere((m) => m['t'] == 'tap_abs');
      await tester.pumpWidget(const SizedBox.shrink());
      return (tap['y'] as num).toDouble();
    }

    final plainY = await tapCenterY(loupe: false);
    final loupeY = await tapCenterY(loupe: true);
    expect(loupeY, isNonNegative);
    expect(loupeY, lessThan(plainY));
  });
}

