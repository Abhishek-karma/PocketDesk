import 'package:material_ui/material_ui.dart';

import '../../core/client.dart';

class MediaScreen extends StatefulWidget {
  const MediaScreen({super.key, required this.client, required this.caps});

  final DeskClient? client;
  final List<String> caps;

  @override
  State<MediaScreen> createState() => _MediaScreenState();
}

class _MediaScreenState extends State<MediaScreen> {
  bool _presenting = false;
  double _volume = 0.5;
  double? _volumeDragStart;

  void _media(String action) {
    widget.client?.send({'t': 'media', 'a': action});
  }

  void _present(String action) {
    widget.client?.send({'t': 'present', 'a': action});
    setState(() {
      if (action == 'start') {
        _presenting = true;
      } else if (action == 'end') {
        _presenting = false;
      }
    });
  }

  Future<void> _confirmSystem(String action) async {
    final locking = action == 'lock';
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(locking ? 'Lock PC?' : 'Sleep PC?'),
        content: Text(
          locking ? 'Lock this PC now?' : 'Put this PC to sleep now?',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            child: Text(locking ? 'Lock' : 'Sleep'),
          ),
        ],
      ),
    );
    if (confirmed == true && mounted) {
      widget.client?.send({'t': 'system', 'a': action});
    }
  }

  @override
  Widget build(BuildContext context) {
    final hasMedia = widget.caps.contains('media');
    final hasSystem = widget.caps.contains('system');
    if (!hasMedia && !hasSystem) {
      return const Center(child: Text('Media controls are unavailable.'));
    }
    return SafeArea(
      child: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          if (hasMedia) ...[
            Text('Media', style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: 8),
            Row(
              children: [
                Expanded(
                  child: Slider(
                    value: _volume,
                    divisions: 10,
                    onChangeStart: (value) => _volumeDragStart = value,
                    onChanged: (value) => setState(() => _volume = value),
                    onChangeEnd: (value) {
                      final start = _volumeDragStart ?? value;
                      _volumeDragStart = null;
                      if (value > start) {
                        _media('volup');
                      } else if (value < start) {
                        _media('voldown');
                      }
                    },
                  ),
                ),
                IconButton(
                  tooltip: 'Mute',
                  onPressed: () => _media('mute'),
                  icon: const Icon(Icons.volume_off),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceEvenly,
              children: [
                for (final (action, label, icon) in const [
                  ('playpause', 'Play/Pause', Icons.play_circle_outline),
                  ('prev', 'Previous', Icons.skip_previous),
                  ('next', 'Next', Icons.skip_next),
                ])
                  IconButton(
                    tooltip: label,
                    visualDensity: VisualDensity.compact,
                    onPressed: () => _media(action),
                    icon: Icon(icon),
                  ),
              ],
            ),
            const SizedBox(height: 20),
            Text('Presentation', style: Theme.of(context).textTheme.titleMedium),
            if (_presenting)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 6),
                child: Chip(
                  avatar: Icon(Icons.slideshow, size: 18),
                  label: Text('Presentation mode'),
                ),
              ),
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                for (final (action, label) in const [
                  ('prev', 'Slide ←'),
                  ('next', 'Slide →'),
                  ('start', 'Start'),
                  ('end', 'End'),
                  ('blank', 'Blank'),
                ])
                  OutlinedButton(
                    onPressed: () => _present(action),
                    child: Text(label),
                  ),
              ],
            ),
          ],
          if (hasSystem) ...[
            const SizedBox(height: 24),
            Text('System', style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              children: [
                FilledButton.tonalIcon(
                  onPressed: () => _confirmSystem('lock'),
                  icon: const Icon(Icons.lock),
                  label: const Text('Lock PC'),
                ),
                FilledButton.tonalIcon(
                  onPressed: () => _confirmSystem('sleep'),
                  icon: const Icon(Icons.bedtime),
                  label: const Text('Sleep PC'),
                ),
              ],
            ),
          ],
        ],
      ),
    );
  }
}
