import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/models.dart';
import '../../state/connection.dart';
import '../../state/settings.dart';

class SettingsScreen extends ConsumerWidget {
  const SettingsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final settings = ref.watch(settingsProvider);
    final connection = ref.watch(connectionProvider);
    final controller = ref.read(settingsProvider.notifier);
    final credentials = connection.credentials;

    return SafeArea(
      child: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Text('Pointer', style: Theme.of(context).textTheme.titleMedium),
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
          Text('Appearance', style: Theme.of(context).textTheme.titleMedium),
          ListTile(
            title: const Text('Theme'),
            trailing: DropdownButton<AppThemeMode>(
              value: settings.theme,
              onChanged: (value) {
                if (value != null) {
                  controller.replace(settings.copyWith(theme: value));
                }
              },
              items: const [
                DropdownMenuItem(
                  value: AppThemeMode.system,
                  child: Text('System'),
                ),
                DropdownMenuItem(
                  value: AppThemeMode.light,
                  child: Text('Light'),
                ),
                DropdownMenuItem(
                  value: AppThemeMode.dark,
                  child: Text('Dark'),
                ),
              ],
            ),
          ),
          const Divider(height: 32),
          Text('Connection', style: Theme.of(context).textTheme.titleMedium),
          if (credentials != null) ...[
            ListTile(
              title: const Text('PC'),
              subtitle: Text('${credentials.host}:${credentials.port}'),
            ),
            ListTile(
              title: const Text('Certificate fingerprint'),
              subtitle: SelectableText(
                credentials.fingerprint,
                style: const TextStyle(
                  fontFamily: 'monospace',
                  fontSize: 11,
                ),
              ),
            ),
            ListTile(
              title: const Text('Latency'),
              subtitle: Text(
                connection.rttMs == null ? '—' : '${connection.rttMs} ms',
              ),
            ),
          ],
          FilledButton.tonalIcon(
            onPressed: () => ref.read(connectionProvider.notifier).retry(),
            icon: const Icon(Icons.refresh),
            label: const Text('Reconnect'),
          ),
          const SizedBox(height: 8),
          OutlinedButton.icon(
            onPressed: () async {
              final confirmed = await showDialog<bool>(
                context: context,
                builder: (context) => AlertDialog(
                  title: const Text('Forget this PC?'),
                  content: const Text(
                    'The saved token will be deleted. Pair again with the QR code.',
                  ),
                  actions: [
                    TextButton(
                      onPressed: () => Navigator.pop(context, false),
                      child: const Text('Cancel'),
                    ),
                    FilledButton(
                      onPressed: () => Navigator.pop(context, true),
                      child: const Text('Forget'),
                    ),
                  ],
                ),
              );
              if (confirmed == true) {
                await ref.read(connectionProvider.notifier).forget();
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
