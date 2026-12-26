import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/models.dart';
import '../../state/connection.dart';
import '../../state/settings.dart';
import '../../state/share_inbox.dart';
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
  static const int _filesTabIndex = 4;

  int _index = 0;
  bool _screenFullscreen = false;

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(connectionProvider);
    final settings = ref.watch(settingsProvider);
    final sharedFiles = ref.watch(shareInboxProvider);
    if (sharedFiles.isNotEmpty && _index != _filesTabIndex) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted || _index == _filesTabIndex) return;
        setState(() => _index = _filesTabIndex);
      });
    }
    final client = state.client;
    final connected = state.status == LinkStatus.connected;
    final pages = <Widget>[
      TouchpadScreen(client: client, settings: settings, connected: connected),
      KeyboardScreen(
        client: client,
        connected: connected,
        caps: state.caps,
        customShortcuts: settings.customShortcuts,
        onCustomShortcutsChanged: (next) => ref
            .read(settingsProvider.notifier)
            .replace(settings.copyWith(customShortcuts: next)),
      ),
      ScreenScreen(
        client: client,
        available: state.caps.contains('screen'),
        connected: connected,
        haptics: settings.haptics,
        settings: settings,
        rttMs: state.rttMs,
        onSettingsChanged: (next) =>
            ref.read(settingsProvider.notifier).replace(next),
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
        sharedFiles: sharedFiles,
        onSharedFilesConsumed: (paths) =>
            ref.read(shareInboxProvider.notifier).removeByPaths(paths),
        onCleanupSharedFile: (path) =>
            ref.read(shareInboxProvider.notifier).cleanupFile(path),
      ),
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

    final scheme = Theme.of(context).colorScheme;
    final statusColor = switch (state.status) {
      LinkStatus.connected => scheme.primary,
      LinkStatus.error || LinkStatus.unpaired => scheme.error,
      _ => scheme.outline,
    };

    return Scaffold(
      appBar: _screenFullscreen
          ? null
          : AppBar(
              toolbarHeight: 48,
              titleSpacing: 16,
              title: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Tooltip(
                    message: statusText,
                    child: Container(
                      width: 10,
                      height: 10,
                      decoration: BoxDecoration(
                        color: statusColor,
                        shape: BoxShape.circle,
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Text('Home', style: Theme.of(context).textTheme.titleMedium),
                  if (state.rttMs != null) ...[
                    const SizedBox(width: 8),
                    Chip(
                      visualDensity: VisualDensity.compact,
                      materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
                      label: Text('${state.rttMs} ms'),
                    ),
                  ],
                ],
              ),
              actions: [
                IconButton(
                  tooltip: 'Reconnect',
                  onPressed: state.status == LinkStatus.connected
                      ? null
                      : () => ref.read(connectionProvider.notifier).retry(),
                  icon: const Icon(Icons.refresh),
                ),
                IconButton(
                  tooltip: 'Settings',
                  onPressed: () => Navigator.of(context).push(
                    MaterialPageRoute<void>(
                      builder: (_) => Scaffold(
                        appBar: AppBar(title: const Text('Settings')),
                        body: const SettingsScreen(),
                      ),
                    ),
                  ),
                  icon: const Icon(Icons.settings_outlined),
                ),
              ],
            ),
      body: Column(
        children: [
          if (!_screenFullscreen &&
              (state.status != LinkStatus.connected || state.error != null))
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
              ],
            ),
    );
  }
}
