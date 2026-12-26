import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:pocketdesk/core/client.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/core/share_target.dart';
import 'package:pocketdesk/core/theme.dart';
import 'package:pocketdesk/features/files/files_screen.dart';
import 'package:pocketdesk/features/media/media_screen.dart';
import 'package:pocketdesk/features/settings/settings_screen.dart';
import 'package:pocketdesk/features/touchpad/touchpad_screen.dart';
import 'package:pocketdesk/state/providers.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _LayoutFakeClient extends DeskClient {
  _LayoutFakeClient()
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

  @override
  bool send(Map<String, dynamic> message) => true;
}

Future<void> _pumpSized(
  WidgetTester tester, {
  required Size size,
  required double textScale,
  required ThemeData theme,
  required Widget child,
}) async {
  SharedPreferences.setMockInitialValues({});
  final prefs = await SharedPreferences.getInstance();
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);

  await tester.pumpWidget(
    ProviderScope(
      overrides: [sharedPreferencesProvider.overrideWithValue(prefs)],
      child: MaterialApp(
        theme: theme,
        home: MediaQuery(
          data: MediaQueryData(
            size: size,
            textScaler: TextScaler.linear(textScale),
          ),
          child: Scaffold(body: child),
        ),
      ),
    ),
  );
  await tester.pump();
}

void main() {
  const cases = <(String, Size, double)>[
    ('360dp portrait @ 200% font', Size(360, 780), 2.0),
    ('800x360 landscape @ 100% font', Size(800, 360), 1.0),
  ];

  for (final (label, size, scale) in cases) {
    testWidgets('TouchpadScreen fits without overflow ($label)', (tester) async {
      final client = _LayoutFakeClient();
      addTearDown(client.dispose);
      await _pumpSized(
        tester,
        size: size,
        textScale: scale,
        theme: PocketDeskTheme.light(),
        child: TouchpadScreen(
          client: client,
          settings: const AppSettings(),
          onOpenKeys: () {},
        ),
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('MediaScreen fits without overflow ($label)', (tester) async {
      final client = _LayoutFakeClient();
      addTearDown(client.dispose);
      await _pumpSized(
        tester,
        size: size,
        textScale: scale,
        theme: PocketDeskTheme.dark(),
        child: MediaScreen(
          client: client,
          caps: const ['media', 'system'],
        ),
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('FilesScreen fits without overflow ($label)', (tester) async {
      final client = _LayoutFakeClient();
      addTearDown(client.dispose);
      await _pumpSized(
        tester,
        size: size,
        textScale: scale,
        theme: PocketDeskTheme.light(),
        child: FilesScreen(
          client: client,
          available: true,
          sharedFiles: const [
            SharedFileItem(
              path: '/tmp/very-long-report-filename-2026.pdf',
              name: 'very-long-report-filename-2026.pdf',
              size: 2048,
            ),
          ],
        ),
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('SettingsScreen fits without overflow ($label)', (tester) async {
      await _pumpSized(
        tester,
        size: size,
        textScale: scale,
        theme: PocketDeskTheme.dark(),
        child: const SettingsScreen(),
      );
      expect(tester.takeException(), isNull);
    });
  }
}
