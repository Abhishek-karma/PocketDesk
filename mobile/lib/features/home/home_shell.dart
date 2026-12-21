import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/models.dart';
import '../../state/connection.dart';
import '../../state/settings.dart';
import '../files/files_screen.dart';
import '../keyboard/keyboard_screen.dart';
import '../media/media_screen.dart';
import '../screen/screen_screen.dart';
import '../settings/settings_screen.dart';
import '../touchpad/touchpad_screen.dart';

class HomeShell extends ConsumerStatefulWidget {
  const HomeShell({super.key});

  @override
  ConsumerState<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends ConsumerState<HomeShell> {
  int _index = 0;
  bool _screenFullscreen = false;

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(connectionProvider);
    final settings = ref.watch(settingsProvider);
    final client = state.client;
    final connected = state.status == LinkStatus.connected;
    final pages = <Widget>[
      TouchpadScreen(client: client, settings: settings, connected: connected),
      KeyboardScreen(client: client, connected: connected),
      ScreenScreen(
        client: client,
        available: state.caps.contains('screen'),
        connected: connected,
        haptics: settings.haptics,
        onFullscreenChanged: (fullscreen) {
          if (_screenFullscreen == fullscreen) return;
          WidgetsBinding.instance.addPostFrameCallback((_) {
            if (!mounted) return;
            setState(() => _screenFullscreen = fullscreen);
          });
        },
      ),
      MediaScreen(client: client, caps: state.caps),
      FilesScreen(
        client: client,
        available: state.caps.contains('files'),
      ),
      const SettingsScreen(),
    ];

    final statusText = switch (state.status) {
      LinkStatus.connecting => 'Connecting…',
      LinkStatus.connected => 'Connected',
      LinkStatus.reconnecting => 'Reconnecting…',
      LinkStatus.pairing => 'Pairing…',
      LinkStatus.error => state.error ?? 'Connection error',
      LinkStatus.unpaired => 'Not paired',
      LinkStatus.booting => 'Starting…',
    };

    return Scaffold(
      appBar: _screenFullscreen
          ? null
          : AppBar(
              title: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    state.serverName.isEmpty
                        ? (state.credentials?.host ?? 'PocketDesk')
                        : state.serverName,
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                  Text(statusText, style: Theme.of(context).textTheme.labelSmall),
                ],
              ),
              actions: [
                if (state.rttMs != null)
                  Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 12),
                    child: Center(
                      child: Chip(
                        visualDensity: VisualDensity.compact,
                        label: Text('${state.rttMs} ms'),
                      ),
                    ),
                  ),
                IconButton(
                  tooltip: 'Reconnect',
                  onPressed: state.status == LinkStatus.connected
                      ? null
                      : () => ref.read(connectionProvider.notifier).retry(),
                  icon: const Icon(Icons.refresh),
                ),
              ],
            ),
      body: Column(
        children: [
          if (!_screenFullscreen && state.status != LinkStatus.connected)
            MaterialBanner(
              content: Text(
                state.error ??
                    (state.status == LinkStatus.reconnecting
                        ? 'Connection lost — retrying'
                        : 'Connecting to the PC…'),
              ),
              actions: [
                TextButton(
                  onPressed: () =>
                      ref.read(connectionProvider.notifier).retry(),
                  child: const Text('Retry'),
                ),
              ],
            ),
          Expanded(
            child: IndexedStack(index: _index, children: pages),
          ),
        ],
      ),
      bottomNavigationBar: _screenFullscreen
          ? null
          : NavigationBar(
              selectedIndex: _index,
              onDestinationSelected: (index) =>
                  setState(() => _index = index),
              destinations: const [
                NavigationDestination(
                  icon: Icon(Icons.touch_app),
                  label: 'Touchpad',
                ),
                NavigationDestination(
                  icon: Icon(Icons.keyboard),
                  label: 'Keyboard',
                ),
                NavigationDestination(
                  icon: Icon(Icons.monitor),
                  label: 'Screen',
                ),
                NavigationDestination(
                  icon: Icon(Icons.play_circle_outline),
                  label: 'Media',
                ),
                NavigationDestination(
                  icon: Icon(Icons.upload_file),
                  label: 'Files',
                ),
                NavigationDestination(
                  icon: Icon(Icons.settings),
                  label: 'Settings',
                ),
              ],
            ),
    );
  }
}
