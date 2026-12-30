import 'package:material_ui/material_ui.dart';

import '../../core/audio_stream.dart';
import '../../core/client.dart';
import '../../core/theme.dart';
import 'audio_controls.dart';

class MediaScreen extends StatefulWidget {
  const MediaScreen({
    super.key,
    required this.client,
    required this.caps,
    this.connected = true,
    this.permissions = const [],
    this.audioPlayback,
  });

  final DeskClient? client;
  final List<String> caps;
  final bool connected;
  final List<String> permissions;
  final AudioPlayback? audioPlayback;

  @override
  State<MediaScreen> createState() => _MediaScreenState();
}

class _MediaScreenState extends State<MediaScreen> {
  bool _presenting = false;

  @override
  void didUpdateWidget(covariant MediaScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.connected && !widget.connected && _presenting) {
      _presenting = false;
    }
  }

  bool get _canSend => widget.connected && widget.client != null;

  void _media(String action) {
    if (!_canSend) return;
    widget.client?.send({'t': 'media', 'a': action});
  }

  void _present(String action) {
    if (!_canSend) return;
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
    if (!_canSend) return;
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
            child: Text(locking ? 'Lock PC' : 'Sleep PC'),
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
    final hasAudio = widget.caps.contains('audio');
    if (!hasMedia && !hasSystem && !hasAudio) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(PocketDeskSpacing.s24),
          child: Text(
            'Media controls are unavailable on this PC.',
            style: Theme.of(context).textTheme.bodyMedium,
            textAlign: TextAlign.center,
          ),
        ),
      );
    }

    final colors = PocketDeskColors.of(context);
    final enabled = _canSend;
    final altStyle = OutlinedButton.styleFrom(
      backgroundColor: colors.surfaceAlt,
      minimumSize: const Size(0, PocketDeskTargets.remote),
      padding: const EdgeInsets.symmetric(horizontal: PocketDeskSpacing.s8),
    );
    final normalStyle = OutlinedButton.styleFrom(
      minimumSize: const Size(0, PocketDeskTargets.remote),
      padding: const EdgeInsets.symmetric(horizontal: PocketDeskSpacing.s8),
    );
    final endStyle = OutlinedButton.styleFrom(
      foregroundColor: colors.statusDangerFg,
      side: BorderSide(color: colors.statusDangerFg),
      minimumSize: const Size(0, PocketDeskTargets.remote),
      padding: const EdgeInsets.symmetric(horizontal: PocketDeskSpacing.s8),
    );

    return SafeArea(
      child: LayoutBuilder(
        builder: (context, constraints) {
          return SingleChildScrollView(
            padding: const EdgeInsets.all(PocketDeskSpacing.s16),
            child: ConstrainedBox(
              constraints: BoxConstraints(
                minHeight: (constraints.maxHeight - PocketDeskSpacing.s32)
                    .clamp(0.0, double.infinity),
              ),
              child: Column(
                mainAxisAlignment: MainAxisAlignment.end,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (hasAudio) ...[
                    AudioControls(
                      client: widget.client,
                      connected: widget.connected,
                      available: hasAudio,
                      permissions: widget.permissions,
                      playback: widget.audioPlayback,
                    ),
                    if (hasSystem || hasMedia)
                      const SizedBox(height: PocketDeskSpacing.s16),
                  ],
                  if (hasSystem) ...[
                    Text(
                      'System',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    const SizedBox(height: PocketDeskSpacing.s8),
                    Row(
                      children: [
                        Expanded(
                          child: OutlinedButton.icon(
                            style: altStyle,
                            onPressed: enabled
                                ? () => _confirmSystem('lock')
                                : null,
                            icon: const Icon(Icons.lock_outline, size: 20),
                            label: const Text('Lock PC'),
                          ),
                        ),
                        const SizedBox(width: PocketDeskSpacing.s8),
                        Expanded(
                          child: OutlinedButton.icon(
                            style: altStyle,
                            onPressed: enabled
                                ? () => _confirmSystem('sleep')
                                : null,
                            icon: const Icon(Icons.bedtime_outlined, size: 20),
                            label: const Text('Sleep PC'),
                          ),
                        ),
                      ],
                    ),
                    if (hasMedia) ...[
                      const SizedBox(height: PocketDeskSpacing.s24),
                      const Divider(),
                      const SizedBox(height: PocketDeskSpacing.s24),
                    ],
                  ],
                  if (hasMedia) ...[
                    Row(
                      children: [
                        Expanded(
                          child: Text(
                            'Slides',
                            style: Theme.of(context).textTheme.titleMedium,
                          ),
                        ),
                        if (_presenting)
                          Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: PocketDeskSpacing.s8,
                              vertical: PocketDeskSpacing.s4,
                            ),
                            decoration: BoxDecoration(
                              color: colors.statusWarnBg,
                              borderRadius: BorderRadius.circular(8),
                            ),
                            child: Row(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                Icon(
                                  Icons.slideshow,
                                  size: 16,
                                  color: colors.statusWarnFg,
                                ),
                                const SizedBox(width: PocketDeskSpacing.s4),
                                Text(
                                  'Presenting',
                                  style: TextStyle(
                                    fontSize: 14,
                                    fontWeight: FontWeight.w600,
                                    color: colors.statusWarnFg,
                                  ),
                                ),
                              ],
                            ),
                          ),
                      ],
                    ),
                    const SizedBox(height: PocketDeskSpacing.s8),
                    Row(
                      children: [
                        Expanded(
                          child: OutlinedButton(
                            style: normalStyle,
                            onPressed: enabled ? () => _present('prev') : null,
                            child: const Text(
                              'Previous slide',
                              textAlign: TextAlign.center,
                            ),
                          ),
                        ),
                        const SizedBox(width: PocketDeskSpacing.s8),
                        Expanded(
                          child: OutlinedButton(
                            style: normalStyle,
                            onPressed: enabled ? () => _present('next') : null,
                            child: const Text(
                              'Next slide',
                              textAlign: TextAlign.center,
                            ),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: PocketDeskSpacing.s8),
                    Row(
                      children: [
                        Expanded(
                          child: OutlinedButton(
                            style: altStyle,
                            onPressed: enabled ? () => _present('start') : null,
                            child: const Text('Start'),
                          ),
                        ),
                        const SizedBox(width: PocketDeskSpacing.s8),
                        Expanded(
                          child: OutlinedButton(
                            style: altStyle,
                            onPressed: enabled ? () => _present('blank') : null,
                            child: const Text('Blank'),
                          ),
                        ),
                        const SizedBox(width: PocketDeskSpacing.s8),
                        Expanded(
                          child: OutlinedButton(
                            style: _presenting ? endStyle : altStyle,
                            onPressed: enabled ? () => _present('end') : null,
                            child: const Text('End'),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: PocketDeskSpacing.s24),
                    const Divider(),
                    const SizedBox(height: PocketDeskSpacing.s24),
                    Text(
                      'Volume',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    const SizedBox(height: PocketDeskSpacing.s8),
                    Row(
                      children: [
                        Expanded(
                          child: Semantics(
                            button: true,
                            label: 'Volume down',
                            child: OutlinedButton(
                              style: normalStyle,
                              onPressed: enabled
                                  ? () => _media('voldown')
                                  : null,
                              child: const Text('Volume −'),
                            ),
                          ),
                        ),
                        const SizedBox(width: PocketDeskSpacing.s8),
                        Expanded(
                          child: Semantics(
                            button: true,
                            label: 'Mute volume',
                            child: OutlinedButton(
                              style: altStyle,
                              onPressed: enabled ? () => _media('mute') : null,
                              child: const Text('Mute'),
                            ),
                          ),
                        ),
                        const SizedBox(width: PocketDeskSpacing.s8),
                        Expanded(
                          child: Semantics(
                            button: true,
                            label: 'Volume up',
                            child: OutlinedButton(
                              style: normalStyle,
                              onPressed: enabled ? () => _media('volup') : null,
                              child: const Text('Volume +'),
                            ),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: PocketDeskSpacing.s24),
                    const Divider(),
                    const SizedBox(height: PocketDeskSpacing.s24),
                    Semantics(
                      button: true,
                      label: 'Play or pause media',
                      child: FilledButton.icon(
                        style: FilledButton.styleFrom(
                          minimumSize: const Size(double.infinity, 96),
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(14),
                          ),
                          textStyle: const TextStyle(
                            fontFamily: 'Roboto',
                            fontSize: 18,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                        onPressed: enabled ? () => _media('playpause') : null,
                        icon: const Icon(Icons.play_arrow, size: 28),
                        label: const Text('Play / Pause'),
                      ),
                    ),
                    const SizedBox(height: PocketDeskSpacing.s8),
                    Row(
                      children: [
                        Expanded(
                          child: OutlinedButton.icon(
                            style: normalStyle,
                            onPressed: enabled ? () => _media('prev') : null,
                            icon: const Icon(Icons.skip_previous, size: 20),
                            label: const Text('Previous'),
                          ),
                        ),
                        const SizedBox(width: PocketDeskSpacing.s8),
                        Expanded(
                          child: OutlinedButton.icon(
                            style: normalStyle,
                            onPressed: enabled ? () => _media('next') : null,
                            icon: const Icon(Icons.skip_next, size: 20),
                            label: const Text('Next'),
                          ),
                        ),
                      ],
                    ),
                  ],
                ],
              ),
            ),
          );
        },
      ),
    );
  }
}
