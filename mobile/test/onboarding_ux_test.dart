import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:pocketdesk/core/client.dart';
import 'package:pocketdesk/core/friendly_errors.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/core/theme.dart';
import 'package:pocketdesk/features/settings/settings_screen.dart';
import 'package:pocketdesk/features/touchpad/gesture_guide_sheet.dart';
import 'package:pocketdesk/features/touchpad/touchpad_screen.dart';
import 'package:pocketdesk/state/providers.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _UxFakeClient extends DeskClient {
  _UxFakeClient()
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
  test('friendlyErrorFor maps technical errors to plain language with actions', () {
    final unreachable = friendlyErrorFor('SocketException: Connection refused');
    expect(unreachable.message, contains('same Wi-Fi'));
    expect(unreachable.message, isNot(contains('SocketException')));
    expect(unreachable.actionLabel, 'Retry');

    final cert = friendlyErrorFor('Certificate fingerprint mismatch');
    expect(cert.actionLabel, 'Pair again');

    final revoked = friendlyErrorFor('bad token', code: 'auth_failed');
    expect(revoked.message, contains('no longer paired'));
    expect(revoked.actionLabel, 'Pair again');

    final forbidden = friendlyErrorFor('permission denied', code: 'forbidden');
    expect(forbidden.message, contains('Devices'));

    final timeout = friendlyErrorFor('', code: 'timeout');
    expect(timeout.message, contains('too long'));
    expect(timeout.actionLabel, 'Retry');
  });

  testWidgets('TouchpadScreen shows labelled controls, quick actions, and scroll mode', (
    tester,
  ) async {
    final client = _UxFakeClient();
    addTearDown(client.dispose);

    await tester.pumpWidget(
      MaterialApp(
        theme: PocketDeskTheme.light(),
        home: Scaffold(
          body: TouchpadScreen(
            client: client,
            settings: const AppSettings(),
            onOpenKeys: () {},
          ),
        ),
      ),
    );

    for (final label in [
      'Left click',
      'Right click',
      'Keyboard',
      'Scroll',
      'Copy',
      'Paste',
      'Undo',
    ]) {
      expect(find.text(label), findsOneWidget);
    }

    await tester.tap(find.text('Copy'));
    await tester.tap(find.text('Left click'));
    await tester.tap(find.text('Right click'));
    await tester.tap(find.text('Scroll'));
    await tester.pump();
    expect(find.text('Scroll mode on'), findsOneWidget);

    expect(client.sent, [
      {'t': 'hotkey', 'keys': ['ctrl', 'c']},
      {'t': 'click', 'b': 'left', 'n': 1},
      {'t': 'click', 'b': 'right', 'n': 1},
    ]);
  });

  testWidgets('GestureGuideSheet steps through 3 steps and is reopenable from Settings', (
    tester,
  ) async {
    SharedPreferences.setMockInitialValues({});
    final prefs = await SharedPreferences.getInstance();

    await tester.pumpWidget(
      ProviderScope(
        overrides: [sharedPreferencesProvider.overrideWithValue(prefs)],
        child: MaterialApp(
          theme: PocketDeskTheme.dark(),
          home: const Scaffold(body: SettingsScreen()),
        ),
      ),
    );

    final guideTile = find.text('Gesture guide');
    await tester.scrollUntilVisible(guideTile, 200);
    await tester.tap(guideTile);
    await tester.pumpAndSettle();

    expect(find.text('Step 1 of 3'), findsOneWidget);
    expect(find.text('Move and click'), findsOneWidget);
    await tester.tap(find.text('Next'));
    await tester.pump();
    expect(find.text('Step 2 of 3'), findsOneWidget);
    await tester.tap(find.text('Next'));
    await tester.pump();
    expect(find.text('Step 3 of 3'), findsOneWidget);
    await tester.tap(find.text('Done'));
    await tester.pumpAndSettle();
    expect(find.byType(GestureGuideSheet), findsNothing);
  });
}
