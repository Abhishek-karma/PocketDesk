import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:pocketdesk/core/client.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/core/share_target.dart';
import 'package:pocketdesk/core/storage.dart';
import 'package:pocketdesk/core/theme.dart';
import 'package:pocketdesk/features/connect/connect_screen.dart';
import 'package:pocketdesk/features/files/files_screen.dart';
import 'package:pocketdesk/features/keyboard/custom_shortcut_dialog.dart';
import 'package:pocketdesk/features/keyboard/keyboard_screen.dart';
import 'package:pocketdesk/features/media/media_screen.dart';
import 'package:pocketdesk/features/screen/screen_screen.dart';
import 'package:pocketdesk/features/settings/settings_screen.dart';
import 'package:pocketdesk/features/touchpad/gesture_guide_sheet.dart';
import 'package:pocketdesk/features/touchpad/touchpad_screen.dart';
import 'package:pocketdesk/state/providers.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _EmptyStore extends SecureStore {
  @override
  Future<DeviceCredentials?> loadCredentials() async => null;

  @override
  Future<void> saveCredentials(DeviceCredentials credentials) async {}

  @override
  Future<void> clearCredentials() async {}
}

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
  SecureStore? secureStore,
}) async {
  SharedPreferences.setMockInitialValues({});
  final prefs = await SharedPreferences.getInstance();
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);

  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        sharedPreferencesProvider.overrideWithValue(prefs),
        if (secureStore != null)
          secureStoreProvider.overrideWithValue(secureStore),
      ],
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

Future<void> _scrollToEnd(WidgetTester tester, Finder scrollView) async {
  final scrollable = find
      .descendant(of: scrollView, matching: find.byType(Scrollable))
      .first;
  for (var i = 0; i < 30; i += 1) {
    final position = tester.state<ScrollableState>(scrollable).position;
    if (position.pixels >= position.maxScrollExtent - 1) break;
    final step = (position.viewportDimension * 0.8).clamp(120.0, 600.0);
    await tester.drag(scrollView, Offset(0, -step));
    await tester.pump();
    expect(tester.takeException(), isNull);
  }
}

void main() {
  const cases = <(String, Size, double)>[
    ('320x568 portrait @ 200% font', Size(320, 568), 2.0),
    ('360x780 portrait @ 200% font', Size(360, 780), 2.0),
    ('568x320 landscape @ 200% font', Size(568, 320), 2.0),
    ('640x360 landscape @ 150% font', Size(640, 360), 1.5),
  ];

  for (final (label, size, scale) in cases) {
    testWidgets('TouchpadScreen fits ($label)', (tester) async {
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

    testWidgets('MediaScreen fits ($label)', (tester) async {
      final client = _LayoutFakeClient();
      addTearDown(client.dispose);
      await _pumpSized(
        tester,
        size: size,
        textScale: scale,
        theme: PocketDeskTheme.dark(),
        child: MediaScreen(
          client: client,
          caps: const ['media', 'system', 'audio'],
          permissions: const ['audio.listen'],
        ),
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('FilesScreen fits ($label)', (tester) async {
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

    testWidgets('SettingsScreen fits ($label)', (tester) async {
      await _pumpSized(
        tester,
        size: size,
        textScale: scale,
        theme: PocketDeskTheme.dark(),
        child: const SettingsScreen(),
      );
      expect(tester.takeException(), isNull);
      await _scrollToEnd(tester, find.byType(ListView).first);
    });

    testWidgets('KeyboardScreen fits ($label)', (tester) async {
      final client = _LayoutFakeClient();
      addTearDown(client.dispose);
      await _pumpSized(
        tester,
        size: size,
        textScale: scale,
        theme: PocketDeskTheme.light(),
        child: KeyboardScreen(
          client: client,
          connected: true,
          caps: const ['keyboard', 'key_batch', 'clipboard'],
        ),
      );
      expect(tester.takeException(), isNull);
      await _scrollToEnd(tester, find.byType(ListView).first);
      if (find.text('More keys').evaluate().isNotEmpty) {        await tester.tap(find.text('More keys'));
        await tester.pump();
        expect(tester.takeException(), isNull);
      }
      await tester.pumpWidget(const SizedBox.shrink());
    });

    testWidgets('ScreenScreen fits ($label)', (tester) async {
      final client = _LayoutFakeClient();
      addTearDown(client.dispose);
      await _pumpSized(
        tester,
        size: size,
        textScale: scale,
        theme: PocketDeskTheme.light(),
        child: ScreenScreen(
          client: client,
          available: true,
          connected: true,
          settings: const AppSettings(screenShowStats: true),
        ),
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('GestureGuideSheet fits ($label)', (tester) async {
      await _pumpSized(
        tester,
        size: size,
        textScale: scale,
        theme: PocketDeskTheme.light(),
        child: const GestureGuideSheet(),
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('ConnectScreen fits ($label)', (tester) async {
      await _pumpSized(
        tester,
        size: size,
        textScale: scale,
        theme: PocketDeskTheme.light(),
        secureStore: _EmptyStore(),
        child: const ConnectScreen(),
      );
      expect(tester.takeException(), isNull);
      await _scrollToEnd(tester, find.byType(SingleChildScrollView).first);
      await tester.tap(find.text('Enter code'));
      await tester.pump();
      expect(tester.takeException(), isNull);
      await _scrollToEnd(tester, find.byType(ListView).first);
      await tester.pumpWidget(const SizedBox.shrink());
    });

    testWidgets('Custom shortcut dialog fits ($label)', (tester) async {
      await _pumpSized(
        tester,
        size: size,
        textScale: scale,
        theme: PocketDeskTheme.dark(),
        child: Builder(
          builder: (context) => Center(
            child: ElevatedButton(
              onPressed: () => showCustomShortcutDialog(context),
              child: const Text('Open dialog'),
            ),
          ),
        ),
      );
      await tester.tap(find.text('Open dialog'));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }
}
