import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/clipboard_sync.dart';
import '../../core/client.dart';
import '../../core/friendly_errors.dart';
import '../../core/models.dart';
import '../../core/share_target.dart';
import '../../core/theme.dart';
import '../../state/connection.dart' as app_conn;
import '../../state/providers.dart';
import '../../state/settings.dart';
import '../../state/share_inbox.dart';
import '../files/files_screen.dart';
import '../keyboard/keyboard_screen.dart';
import '../media/media_screen.dart';
import '../screen/screen_screen.dart';
import '../settings/settings_screen.dart';
import '../touchpad/gesture_guide_sheet.dart';
import '../touchpad/touchpad_screen.dart';

class HomeShell extends ConsumerStatefulWidget {
  const HomeShell({super.key});

  @override
  ConsumerState<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends ConsumerState<HomeShell>
    with WidgetsBindingObserver {
  static const int _filesTabIndex = 3;

  int _index = 0;
  bool _screenFullscreen = false;
  bool _foreground = true;
  bool _guidePrompted = false;
  bool _notificationPermissionRequested = false;
  DeskClient? _watchedClient;
  StreamSubscription<Map<String, dynamic>>? _clipChangeSub;
  final ClipboardSyncController _clipboardSync = ClipboardSyncController();

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final state = ref.read(app_conn.connectionProvider);
      final settings = ref.read(settingsProvider);
      _syncClipboardBindings(state, settings);
      _syncNotification(state, settings, requestPermission: true);
      _maybeShowGestureGuide(settings);
      if (ref.read(shareInboxProvider).isNotEmpty && _index != _filesTabIndex) {
        setState(() => _index = _filesTabIndex);
      }
    });
  }

  void _syncNotification(
    app_conn.ConnectionState state,
    AppSettings settings, {
    bool requestPermission = false,
  }) {
    final notifier = ref.read(notificationServiceProvider);
    if (requestPermission &&
        settings.notificationsEnabled &&
        !_notificationPermissionRequested) {
      _notificationPermissionRequested = true;
      unawaited(
        notifier.requestPermission().then((_) {
          if (!mounted) return;
          unawaited(
            notifier.syncConnection(
              enabled: ref.read(settingsProvider).notificationsEnabled,
              status: ref.read(app_conn.connectionProvider).status,
              pcName: _pcTitle(ref.read(app_conn.connectionProvider)),
            ),
          );
        }),
      );
      return;
    }
    unawaited(
      notifier.syncConnection(
        enabled: settings.notificationsEnabled,
        status: state.status,
        pcName: _pcTitle(state),
      ),
    );
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    unawaited(_clipChangeSub?.cancel());
    _clipboardSync.clear(send: _watchedClient?.send);
    unawaited(ref.read(notificationServiceProvider).clearConnection());
    super.dispose();
  }

  bool _clipboardAllowed(app_conn.ConnectionState state) {
    if (!state.caps.contains('clipboard')) return false;
    final isV2 = state.credentials?.isKeyPaired ?? false;
    if (isV2) return state.permissions.contains('clipboard.text');
    return state.permissions.isEmpty ||
        state.permissions.contains('clipboard.text');
  }

  void _syncClipboardBindings(
    app_conn.ConnectionState state,
    AppSettings settings,
  ) {
    final client = state.client;
    if (!identical(client, _watchedClient)) {
      unawaited(_clipChangeSub?.cancel());
      _watchedClient = client;
      _clipboardSync.clear();
      _clipChangeSub = client?.clipboardChanges.listen((event) {
        final text = event['s'];
        if (text is! String) return;
        final currentState = ref.read(app_conn.connectionProvider);
        final currentSettings = ref.read(settingsProvider);
        unawaited(
          _clipboardSync.handleRemoteChanged(
            text,
            foreground: _foreground,
            enabled: currentSettings.clipboardAutoSync,
            allowed: _clipboardAllowed(currentState),
          ),
        );
      });
    }
    if (client == null) return;
    _clipboardSync.updateWatch(
      foreground: _foreground,
      enabled: settings.clipboardAutoSync,
      connected: state.status == LinkStatus.connected,
      allowed: _clipboardAllowed(state),
      send: client.send,
    );
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState lifecycle) {
    final nextForeground = lifecycle == AppLifecycleState.resumed;
    if (nextForeground == _foreground) return;
    _foreground = nextForeground;
    final state = ref.read(app_conn.connectionProvider);
    final settings = ref.read(settingsProvider);
    final client = state.client;
    if (client == null) return;
    final allowed = _clipboardAllowed(state);
    final connected = state.status == LinkStatus.connected;
    _clipboardSync.updateWatch(
      foreground: _foreground,
      enabled: settings.clipboardAutoSync,
      connected: connected,
      allowed: allowed,
      send: client.send,
    );
    if (_foreground) {
      client.reconnectIfNeeded();
      unawaited(
        _clipboardSync.checkPhoneOnResume(
          foreground: true,
          enabled: settings.clipboardAutoSync,
          connected: connected,
          allowed: allowed,
          send: client.send,
        ),
      );
    }
  }

  void _maybeShowGestureGuide(AppSettings settings) {
    if (_guidePrompted || settings.gestureGuideCompleted) return;
    _guidePrompted = true;
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      if (!mounted) return;
      await showGestureGuideSheet(context);
      if (!mounted) return;
      final current = ref.read(settingsProvider);
      if (!current.gestureGuideCompleted) {
        ref
            .read(settingsProvider.notifier)
            .replace(current.copyWith(gestureGuideCompleted: true));
      }
    });
  }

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
                haptics: settings.haptics,
                clipboardAllowed: _clipboardAllowed(state),
                autoSync: settings.clipboardAutoSync,
                onAutoSyncChanged: (value) => ref
                    .read(settingsProvider.notifier)
                    .replace(settings.copyWith(clipboardAutoSync: value)),
                onClipboardSynced: _clipboardSync.noteSyncedText,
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
    ref.listen<app_conn.ConnectionState>(app_conn.connectionProvider, (
      _,
      next,
    ) {
      final currentSettings = ref.read(settingsProvider);
      _syncClipboardBindings(next, currentSettings);
      _syncNotification(next, currentSettings);
    });
    ref.listen<AppSettings>(settingsProvider, (_, next) {
      final currentConnection = ref.read(app_conn.connectionProvider);
      _syncClipboardBindings(currentConnection, next);
      _syncNotification(currentConnection, next);
      _maybeShowGestureGuide(next);
    });
    ref.listen<List<SharedFileItem>>(shareInboxProvider, (_, next) {
      if (next.isNotEmpty && _index != _filesTabIndex && mounted) {
        setState(() => _index = _filesTabIndex);
      }
    });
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
      MediaScreen(
        client: client,
        caps: state.caps,
        connected: connected,
        permissions: state.permissions,
      ),
      FilesScreen(
        client: client,
        available: state.caps.contains('files'),
        connected: connected,
        sharedFiles: sharedFiles,
        onSharedFilesConsumed: (paths) =>
            ref.read(shareInboxProvider.notifier).removeByPaths(paths),
        onCleanupSharedFile: (path) =>
            ref.read(shareInboxProvider.notifier).cleanupFile(path),
      ),
    ];

    final bannerInfo = state.error != null
        ? FriendlyError(state.error!, actionLabel: state.errorAction ?? 'Retry')
        : switch (state.status) {
            LinkStatus.reconnecting => const FriendlyError(
              "Connection lost. Check that both devices are on the same Wi-Fi, then retry.",
              actionLabel: 'Retry',
            ),
            LinkStatus.connecting || LinkStatus.booting => const FriendlyError(
              'Connecting to your PC…',
            ),
            _ => const FriendlyError(
              'Not connected to your PC. Make sure PocketDesk is running on your PC, then retry.',
              actionLabel: 'Retry',
            ),
          };
    final isDanger = state.status == LinkStatus.error || state.error != null;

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
          if (!_screenFullscreen && (!connected || state.error != null))
            Container(
              width: double.infinity,
              padding: const EdgeInsets.symmetric(
                horizontal: PocketDeskSpacing.s16,
                vertical: PocketDeskSpacing.s8,
              ),
              decoration: BoxDecoration(
                color: isDanger ? colors.statusDangerBg : colors.statusWarnBg,
                border: Border(bottom: BorderSide(color: colors.border)),
              ),
              child: Row(
                children: [
                  Icon(
                    isDanger ? Icons.error_outline : Icons.wifi_off,
                    size: 20,
                    color: isDanger
                        ? colors.statusDangerFg
                        : colors.statusWarnFg,
                  ),
                  const SizedBox(width: PocketDeskSpacing.s8),
                  Expanded(
                    child: Text(
                      bannerInfo.message,
                      style: TextStyle(
                        fontSize: 14,
                        fontWeight: FontWeight.w500,
                        color: isDanger
                            ? colors.statusDangerFg
                            : colors.statusWarnFg,
                      ),
                    ),
                  ),
                  if (bannerInfo.actionLabel != null)
                    TextButton(
                      style: TextButton.styleFrom(
                        foregroundColor: isDanger
                            ? colors.statusDangerFg
                            : colors.statusWarnFg,
                      ),
                      onPressed: () {
                        final notifier =
                            ref.read(app_conn.connectionProvider.notifier);
                        if (bannerInfo.actionLabel == 'Pair again') {
                          unawaited(notifier.forget());
                        } else if (bannerInfo.actionLabel == 'OK') {
                          notifier.clearError();
                        } else {
                          unawaited(notifier.retry());
                        }
                      },
                      child: Text(bannerInfo.actionLabel!),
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
