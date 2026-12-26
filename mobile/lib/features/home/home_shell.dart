import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/models.dart';
import '../../core/theme.dart';
import '../../state/connection.dart' as app_conn;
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
  static const int _filesTabIndex = 3;

  int _index = 0;
  bool _screenFullscreen = false;

  void _openKeysSheet() {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (sheetContext) {
        final maxHeight = MediaQuery.sizeOf(sheetContext).height * 0.85;
        return ConstrainedBox(
          constraints: BoxConstraints(maxHeight: maxHeight),
          child: Consumer(
            builder: (context, ref, _) {
              final state = ref.watch(app_conn.connectionProvider);
              final settings = ref.watch(settingsProvider);
              return KeyboardScreen(
                client: state.client,
                connected: state.status == LinkStatus.connected,
                caps: state.caps,
                customShortcuts: settings.customShortcuts,
                onCustomShortcutsChanged: (next) => ref
                    .read(settingsProvider.notifier)
                    .replace(settings.copyWith(customShortcuts: next)),
              );
            },
          ),
        );
      },
    );
  }

  String _pcTitle(app_conn.ConnectionState state) {
    if (state.serverName.trim().isNotEmpty) return state.serverName.trim();
    final saved = state.credentials?.serverName.trim() ?? '';
    if (saved.isNotEmpty) return saved;
    return state.credentials?.host ?? 'PocketDesk';
  }

  (String, Color) _statusInfo(
    app_conn.ConnectionState state,
    PocketDeskColors colors,
  ) {
    final rtt = state.rttMs;
    return switch (state.status) {
      LinkStatus.connected when rtt != null && rtt > 300 => (
        'Slow connection · $rtt ms',
        colors.statusWarnFg,
      ),
      LinkStatus.connected when rtt != null => (
        'Connected · $rtt ms',
        colors.statusOkFg,
      ),
      LinkStatus.connected => ('Connected', colors.statusOkFg),
      LinkStatus.reconnecting => ('Reconnecting…', colors.statusWarnFg),
      LinkStatus.connecting => ('Connecting…', colors.statusWarnFg),
      LinkStatus.pairing => ('Pairing…', colors.statusWarnFg),
      LinkStatus.error => ('Not connected', colors.statusDangerFg),
      LinkStatus.unpaired => ('Not paired', colors.statusDangerFg),
      LinkStatus.booting => ('Starting…', colors.statusWarnFg),
    };
  }

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(app_conn.connectionProvider);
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
    final colors = PocketDeskColors.of(context);
    final (statusText, statusColor) = _statusInfo(state, colors);

    final pages = <Widget>[
      TouchpadScreen(
        client: client,
        settings: settings,
        connected: connected,
        onOpenKeys: _openKeysSheet,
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

    final bannerMessage =
        state.error ??
        switch (state.status) {
          LinkStatus.reconnecting =>
            'Connection lost. Check Wi-Fi or retry.',
          LinkStatus.connecting || LinkStatus.booting =>
            'Connecting to your PC…',
          _ => 'Not connected to your PC. Retry to reconnect.',
        };

    return Scaffold(
      appBar: _screenFullscreen
          ? null
          : AppBar(
              toolbarHeight: 64,
              titleSpacing: PocketDeskSpacing.s16,
              title: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(
                    _pcTitle(state),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                  const SizedBox(height: 2),
                  Semantics(
                    label: statusText,
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Container(
                          width: 8,
                          height: 8,
                          decoration: BoxDecoration(
                            color: statusColor,
                            shape: BoxShape.circle,
                          ),
                        ),
                        const SizedBox(width: PocketDeskSpacing.s8),
                        Flexible(
                          child: Text(
                            statusText,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              fontSize: 14,
                              fontWeight: FontWeight.w500,
                              color: statusColor,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
              actions: [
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
                const SizedBox(width: PocketDeskSpacing.s4),
              ],
            ),
      body: Column(
        children: [
          if (!_screenFullscreen &&
              (state.status != LinkStatus.connected || state.error != null))
            Container(
              width: double.infinity,
              padding: const EdgeInsets.symmetric(
                horizontal: PocketDeskSpacing.s16,
                vertical: PocketDeskSpacing.s8,
              ),
              decoration: BoxDecoration(
                color: state.status == LinkStatus.error || state.error != null
                    ? colors.statusDangerBg
                    : colors.statusWarnBg,
                border: Border(bottom: BorderSide(color: colors.border)),
              ),
              child: Row(
                children: [
                  Icon(
                    state.status == LinkStatus.error || state.error != null
                        ? Icons.error_outline
                        : Icons.wifi_off,
                    size: 20,
                    color: state.status == LinkStatus.error || state.error != null
                        ? colors.statusDangerFg
                        : colors.statusWarnFg,
                  ),
                  const SizedBox(width: PocketDeskSpacing.s8),
                  Expanded(
                    child: Text(
                      bannerMessage,
                      style: TextStyle(
                        fontSize: 14,
                        fontWeight: FontWeight.w500,
                        color: state.status == LinkStatus.error ||
                                state.error != null
                            ? colors.statusDangerFg
                            : colors.statusWarnFg,
                      ),
                    ),
                  ),
                  TextButton(
                    onPressed: () =>
                        ref.read(app_conn.connectionProvider.notifier).retry(),
                    child: const Text('Retry'),
                  ),
                ],
              ),
            ),
          Expanded(
            child: IndexedStack(index: _index, children: pages),
          ),
        ],
      ),
      bottomNavigationBar: _screenFullscreen
          ? null
          : DecoratedBox(
              decoration: BoxDecoration(
                border: Border(top: BorderSide(color: colors.border)),
              ),
              child: NavigationBar(
                selectedIndex: _index,
                onDestinationSelected: (index) =>
                    setState(() => _index = index),
                destinations: const [
                  NavigationDestination(
                    icon: Icon(Icons.touch_app_outlined),
                    selectedIcon: Icon(Icons.touch_app),
                    label: 'Control',
                  ),
                  NavigationDestination(
                    icon: Icon(Icons.monitor_outlined),
                    selectedIcon: Icon(Icons.monitor),
                    label: 'Screen',
                  ),
                  NavigationDestination(
                    icon: Icon(Icons.play_circle_outline),
                    selectedIcon: Icon(Icons.play_circle),
                    label: 'Media',
                  ),
                  NavigationDestination(
                    icon: Icon(Icons.upload_file_outlined),
                    selectedIcon: Icon(Icons.upload_file),
                    label: 'Files',
                  ),
                ],
              ),
            ),
    );
  }
}
