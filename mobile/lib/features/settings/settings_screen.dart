import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/device_name.dart';
import '../../core/models.dart';
import '../../core/theme.dart';
import '../../core/updater.dart';
import '../../state/connection.dart';
import '../../state/providers.dart';
import '../../state/settings.dart';
import '../touchpad/gesture_guide_sheet.dart';

class SettingsScreen extends ConsumerWidget {
  const SettingsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final settings = ref.watch(settingsProvider);
    final connection = ref.watch(connectionProvider);
    final controller = ref.read(settingsProvider.notifier);
    final credentials = connection.credentials;
    final colors = PocketDeskColors.of(context);

    return SafeArea(
      child: ListView(
        padding: const EdgeInsets.all(PocketDeskSpacing.s16),
        children: [
          Text('Pointer', style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: PocketDeskSpacing.s8),
          ListTile(
            title: const Text('Sensitivity'),
            subtitle: Slider(
              value: settings.sensitivity,
              min: 0.5,
              max: 3,
              divisions: 25,
              label: '${settings.sensitivity.toStringAsFixed(1)}×',
              onChanged: (value) => controller.replace(
                settings.copyWith(sensitivity: value),
              ),
            ),
            trailing: Text('${settings.sensitivity.toStringAsFixed(1)}×'),
          ),
          ListTile(
            title: const Text('Scroll speed'),
            subtitle: Slider(
              value: settings.scrollSpeed,
              min: 0.5,
              max: 3,
              divisions: 25,
              label: '${settings.scrollSpeed.toStringAsFixed(1)}×',
              onChanged: (value) => controller.replace(
                settings.copyWith(scrollSpeed: value),
              ),
            ),
            trailing: Text('${settings.scrollSpeed.toStringAsFixed(1)}×'),
          ),
          SwitchListTile(
            title: const Text('Pointer acceleration'),
            subtitle: const Text('Slow moves stay precise; fast flicks cross wide screens'),
            value: settings.pointerAcceleration,
            onChanged: (value) => controller.replace(
              settings.copyWith(pointerAcceleration: value),
            ),
          ),
          SwitchListTile(
            title: const Text('Natural scrolling'),
            value: settings.naturalScrolling,
            onChanged: (value) => controller.replace(
              settings.copyWith(naturalScrolling: value),
            ),
          ),
          SwitchListTile(
            title: const Text('Haptics'),
            value: settings.haptics,
            onChanged: (value) => controller.replace(
              settings.copyWith(haptics: value),
            ),
          ),
          const Divider(height: 32),
          Text('Scroll rail', style: Theme.of(context).textTheme.titleMedium),
          ListTile(
            title: const Text('Rail speed'),
            subtitle: Slider(
              value: settings.scrollRailSpeed,
              min: 0.5,
              max: 2,
              divisions: 15,
              label: '${settings.scrollRailSpeed.toStringAsFixed(1)}×',
              onChanged: (value) => controller.replace(
                settings.copyWith(scrollRailSpeed: value),
              ),
            ),
            trailing: Text('${settings.scrollRailSpeed.toStringAsFixed(1)}×'),
          ),
          SwitchListTile(
            title: const Text('Fling momentum'),
            value: settings.scrollRailInertia,
            onChanged: (value) => controller.replace(
              settings.copyWith(scrollRailInertia: value),
            ),
          ),
          SwitchListTile(
            title: const Text('Show scroll rail'),
            value: settings.scrollRailVisible,
            onChanged: (value) => controller.replace(
              settings.copyWith(scrollRailVisible: value),
            ),
          ),
          SwitchListTile(
            title: const Text('Scroll rail on left'),
            subtitle: const Text('Move the vertical scroll bar to the left edge'),
            value: settings.scrollRailOnLeft,
            onChanged: (value) => controller.replace(
              settings.copyWith(scrollRailOnLeft: value),
            ),
          ),
          const Divider(height: 32),
          Text('Screen view', style: Theme.of(context).textTheme.titleMedium),
          Padding(
            padding: const EdgeInsets.symmetric(vertical: PocketDeskSpacing.s8),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text('Quality preset'),
                const SizedBox(height: PocketDeskSpacing.s8),
                Wrap(
                  spacing: PocketDeskSpacing.s8,
                  runSpacing: PocketDeskSpacing.s8,
                  children: [
                    for (final (value, label) in const [
                      ('smooth', 'Smooth'),
                      ('balanced', 'Balanced'),
                      ('sharp', 'Sharp'),
                      ('custom', 'Custom'),
                    ])
                      ChoiceChip(
                        label: Text(label),
                        selected: settings.screenPreset == value,
                        onSelected: (_) => controller.replace(
                          settings.applyPreset(value),
                        ),
                      ),
                  ],
                ),
              ],
            ),
          ),
          ListTile(
            title: const Text('Frames per second'),
            subtitle: Slider(
              value: settings.screenFps.toDouble(),
              min: 1,
              max: 30,
              divisions: 29,
              label: '${settings.screenFps} fps',
              onChanged: (value) => controller.replace(
                settings.copyWith(
                  screenFps: value.round(),
                  screenPreset: 'custom',
                ),
              ),
            ),
            trailing: Text('${settings.screenFps} fps'),
          ),
          ListTile(
            title: const Text('JPEG quality'),
            subtitle: Slider(
              value: settings.screenQuality.toDouble(),
              min: 10,
              max: 100,
              divisions: 18,
              label: '${settings.screenQuality}',
              onChanged: (value) => controller.replace(
                settings.copyWith(
                  screenQuality: value.round(),
                  screenPreset: 'custom',
                ),
              ),
            ),
            trailing: Text('${settings.screenQuality}'),
          ),
          ListTile(
            title: const Text('Scale'),
            subtitle: Slider(
              value: settings.screenScale,
              min: 0.1,
              max: 1.0,
              divisions: 18,
              label: '${settings.screenScale.toStringAsFixed(2)}×',
              onChanged: (value) => controller.replace(
                settings.copyWith(
                  screenScale: value,
                  screenPreset: 'custom',
                ),
              ),
            ),
            trailing: Text('${settings.screenScale.toStringAsFixed(2)}×'),
          ),
          SwitchListTile(
            title: const Text('Precision loupe'),
            subtitle: const Text('2× magnifier and crosshair while controlling'),
            value: settings.screenPrecisionLoupe,
            onChanged: (value) => controller.replace(
              settings.copyWith(screenPrecisionLoupe: value),
            ),
          ),
          SwitchListTile(
            title: const Text('Show streaming statistics'),
            value: settings.screenShowStats,
            onChanged: (value) => controller.replace(
              settings.copyWith(screenShowStats: value),
            ),
          ),
          const Divider(height: 32),
          Text('Appearance', style: Theme.of(context).textTheme.titleMedium),
          Padding(
            padding: const EdgeInsets.symmetric(vertical: PocketDeskSpacing.s8),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text('Theme'),
                const SizedBox(height: PocketDeskSpacing.s8),
                Wrap(
                  spacing: PocketDeskSpacing.s8,
                  runSpacing: PocketDeskSpacing.s8,
                  children: [
                    for (final (value, label) in const [
                      (AppThemeMode.system, 'System'),
                      (AppThemeMode.light, 'Light'),
                      (AppThemeMode.dark, 'Dark'),
                    ])
                      ChoiceChip(
                        label: Text(label),
                        selected: settings.theme == value,
                        onSelected: (_) => controller.replace(
                          settings.copyWith(theme: value),
                        ),
                      ),
                  ],
                ),
              ],
            ),
          ),
          const Divider(height: 32),
          Text('Clipboard', style: Theme.of(context).textTheme.titleMedium),
          SwitchListTile(
            title: const Text('Auto sync clipboard'),
            subtitle: const Text(
              'Off by default · foreground only · skips sensitive text · requires clipboard.text on PC',
            ),
            value: settings.clipboardAutoSync,
            onChanged: (value) => controller.replace(
              settings.copyWith(clipboardAutoSync: value),
            ),
          ),
          const Divider(height: 32),
          Text('Help', style: Theme.of(context).textTheme.titleMedium),
          ListTile(
            leading: const Icon(Icons.touch_app_outlined),
            title: const Text('Gesture guide'),
            subtitle: const Text('Review the 3-step touchpad walkthrough'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => showGestureGuideSheet(context),
          ),
          const Divider(height: 32),
          Text('Notifications', style: Theme.of(context).textTheme.titleMedium),
          SwitchListTile(
            title: const Text('Show notifications'),
            subtitle: const Text(
              'Connection status and update alerts when you check for updates',
            ),
            value: settings.notificationsEnabled,
            onChanged: (value) async {
              controller.replace(settings.copyWith(notificationsEnabled: value));
              final notifier = ref.read(notificationServiceProvider);
              if (value) {
                await notifier.requestPermission();
              } else {
                await notifier.clearAll();
              }
            },
          ),
          const Divider(height: 32),
          const _UpdateSection(),
          const Divider(height: 32),
          Text('Connection', style: Theme.of(context).textTheme.titleMedium),
          if (credentials != null) ...[
            ListTile(
              title: const Text('PC'),
              subtitle: Text('${credentials.host}:${credentials.port}'),
            ),
            ListTile(
              title: const Text('Certificate fingerprint'),
              subtitle: Row(
                children: [
                  Expanded(
                    child: Text(
                      credentials.fingerprint,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                        fontFamily: 'monospace',
                        fontSize: 14,
                      ),
                    ),
                  ),
                  IconButton(
                    tooltip: 'Copy fingerprint',
                    onPressed: () async {
                      await Clipboard.setData(
                        ClipboardData(text: credentials.fingerprint),
                      );
                      if (!context.mounted) return;
                      ScaffoldMessenger.of(context).showSnackBar(
                        const SnackBar(
                          content: Text('Certificate fingerprint copied'),
                          duration: Duration(seconds: 2),
                        ),
                      );
                    },
                    icon: const Icon(Icons.content_copy),
                  ),
                ],
              ),
            ),
            ListTile(
              title: const Text('Trust on this PC'),
              subtitle: Text(
                credentials.trust.isEmpty
                    ? 'Unknown'
                    : credentials.trust.replaceAll('_', ' '),
              ),
            ),
            ListTile(
              title: const Text('Latency'),
              subtitle: Text(
                connection.rttMs == null ? '—' : '${connection.rttMs} ms',
              ),
            ),
          ],
          const SizedBox(height: PocketDeskSpacing.s16),
          FilledButton.icon(
            onPressed: () => ref.read(connectionProvider.notifier).retry(),
            icon: const Icon(Icons.refresh),
            label: const Text('Reconnect'),
          ),
          const SizedBox(height: PocketDeskSpacing.s8),
          OutlinedButton.icon(
            style: OutlinedButton.styleFrom(
              foregroundColor: colors.statusDangerFg,
              side: BorderSide(color: colors.statusDangerFg),
            ),
            onPressed: () async {
              final confirmed = await showDialog<bool>(
                context: context,
                builder: (context) => AlertDialog(
                  title: const Text('Forget this PC?'),
                  content: const Text(
                    'The saved pairing will be deleted. Pair again with the QR code.',
                  ),
                  actions: [
                    TextButton(
                      onPressed: () => Navigator.pop(context, false),
                      child: const Text('Cancel'),
                    ),
                    FilledButton(
                      style: FilledButton.styleFrom(
                        backgroundColor: colors.dangerSolid,
                        foregroundColor: colors.onDangerSolid,
                      ),
                      onPressed: () => Navigator.pop(context, true),
                      child: const Text('Forget PC'),
                    ),
                  ],
                ),
              );
              if (confirmed == true) {
                await ref.read(connectionProvider.notifier).forget();
                if (context.mounted) {
                  Navigator.of(context).popUntil((route) => route.isFirst);
                }
              }
            },
            icon: const Icon(Icons.delete_outline),
            label: const Text('Forget this PC'),
          ),
        ],
      ),
    );
  }
}

class _UpdateSection extends ConsumerStatefulWidget {
  const _UpdateSection();

  @override
  ConsumerState<_UpdateSection> createState() => _UpdateSectionState();
}

class _UpdateSectionState extends ConsumerState<_UpdateSection> {
  bool _checking = false;
  UpdateInfo? _result;

  Future<void> _check() async {
    if (_checking) return;
    setState(() => _checking = true);
    final result = await AppUpdater.checkForUpdate();
    if (!mounted) return;
    setState(() {
      _checking = false;
      _result = result;
    });
    if (result.hasUpdate && ref.read(settingsProvider).notificationsEnabled) {
      await ref
          .read(notificationServiceProvider)
          .showUpdate(
            version: result.latestVersion,
            releaseUrl: result.releaseUrl,
          );
    }
  }

  @override
  Widget build(BuildContext context) {
    final result = _result;
    final subtitle = _checking
        ? 'Checking GitHub Releases…'
        : result?.message ??
              'PocketDesk $appVersion · Checks GitHub only when you tap.';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('Updates', style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: PocketDeskSpacing.s8),
        ListTile(
          contentPadding: EdgeInsets.zero,
          leading: const Icon(Icons.system_update_outlined),
          title: const Text('Check for updates'),
          subtitle: Text(subtitle),
          trailing: _checking
              ? const SizedBox(
                  width: 20,
                  height: 20,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : const Icon(Icons.refresh),
          onTap: _checking ? null : _check,
        ),
        if (result != null && result.hasUpdate) ...[
          const SizedBox(height: PocketDeskSpacing.s8),
          Wrap(
            spacing: PocketDeskSpacing.s8,
            runSpacing: PocketDeskSpacing.s8,
            children: [
              FilledButton.icon(
                onPressed: () async {
                  final opened = await DeviceNameService.openReleaseUrl(
                    result.releaseUrl,
                  );
                  if (!opened && context.mounted) {
                    await Clipboard.setData(
                      ClipboardData(text: result.releaseUrl),
                    );
                    if (!context.mounted) return;
                    ScaffoldMessenger.of(context).showSnackBar(
                      const SnackBar(
                        content: Text('Release link copied'),
                        duration: Duration(seconds: 2),
                      ),
                    );
                  }
                },
                icon: const Icon(Icons.open_in_new),
                label: Text('Open ${result.latestVersion} release'),
              ),
              OutlinedButton.icon(
                onPressed: () async {
                  await Clipboard.setData(
                    ClipboardData(text: result.releaseUrl),
                  );
                  if (!context.mounted) return;
                  ScaffoldMessenger.of(context).showSnackBar(
                    const SnackBar(
                      content: Text('Release link copied'),
                      duration: Duration(seconds: 2),
                    ),
                  );
                },
                icon: const Icon(Icons.content_copy),
                label: const Text('Copy link'),
              ),
            ],
          ),
        ],
      ],
    );
  }
}
