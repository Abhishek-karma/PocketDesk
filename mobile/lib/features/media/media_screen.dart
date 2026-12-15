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

  @override
  Widget build(BuildContext context) {
    final hasMedia = widget.caps.contains('media');
    final hasSystem = widget.caps.contains('system');
    if (!hasMedia && !hasSystem) {
      return const Center(child: Text('Media controls are unavailable.'));
    }
    final actions = <(String, String, IconData)>[
      ('playpause', 'Play/Pause', Icons.play_circle_outline),
      ('prev', 'Previous', Icons.skip_previous),
      ('next', 'Next', Icons.skip_next),
      ('volup', 'Volume +', Icons.volume_up),
      ('voldown', 'Volume −', Icons.volume_down),
      ('mute', 'Mute', Icons.volume_off),
    ];
    return SafeArea(
      child: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          if (hasMedia) ...[
            Text('Media', style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: 8),
            GridView.count(
              crossAxisCount: 3,
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              mainAxisSpacing: 8,
              crossAxisSpacing: 8,
              children: [
                for (final (action, label, icon) in actions)
                  FilledButton.tonal(
                    onPressed: () => _media(action),
                    style: FilledButton.styleFrom(
                      padding: const EdgeInsets.all(8),
                    ),
                    child: Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        Icon(icon),
                        const SizedBox(height: 4),
                        Text(
                          label,
                          textAlign: TextAlign.center,
                          style: Theme.of(context).textTheme.labelMedium,
                        ),
                      ],
                    ),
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
                  onPressed: () => widget.client?.send({
                    't': 'system',
                    'a': 'lock',
                  }),
                  icon: const Icon(Icons.lock),
                  label: const Text('Lock PC'),
                ),
                FilledButton.tonalIcon(
                  onPressed: () => widget.client?.send({
                    't': 'system',
                    'a': 'sleep',
                  }),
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
