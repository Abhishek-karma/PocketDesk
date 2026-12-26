import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../../core/models.dart';
import '../../core/theme.dart';

const kScreenQuickKeys = <String>[
  'esc',
  'tab',
  'enter',
  'backspace',
  'left',
  'up',
  'down',
  'right',
];

const _stickyModifiers = <String>['ctrl', 'alt', 'shift', 'win'];

class ScreenToolbar extends StatelessWidget {
  const ScreenToolbar({
    super.key,
    required this.canStart,
    required this.active,
    required this.onToggleShare,
    required this.info,
    required this.monitor,
    required this.onMonitorChanged,
    required this.controlMode,
    required this.onModeChanged,
    required this.landscape,
    required this.onToggleLandscape,
    required this.onResetZoom,
    required this.showKeys,
    required this.onShowKeysChanged,
    required this.preset,
    required this.onPresetChanged,
    required this.loupe,
    required this.onLoupeChanged,
    required this.stats,
    required this.onStatsChanged,
  });

  final bool canStart;
  final bool active;
  final VoidCallback onToggleShare;
  final ScreenInfo? info;
  final int monitor;
  final ValueChanged<int> onMonitorChanged;
  final bool controlMode;
  final ValueChanged<bool> onModeChanged;
  final bool landscape;
  final VoidCallback onToggleLandscape;
  final VoidCallback onResetZoom;
  final bool showKeys;
  final ValueChanged<bool> onShowKeysChanged;
  final String preset;
  final ValueChanged<String> onPresetChanged;
  final bool loupe;
  final ValueChanged<bool> onLoupeChanged;
  final bool stats;
  final ValueChanged<bool> onStatsChanged;

  @override
  Widget build(BuildContext context) {
    final info = this.info;
    final colors = PocketDeskColors.of(context);
    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      child: Row(
        children: [
          FilledButton.icon(
            style: FilledButton.styleFrom(
              backgroundColor: active ? colors.dangerSolid : null,
              foregroundColor: active ? colors.onDangerSolid : null,
              minimumSize: const Size(0, PocketDeskTargets.standard),
              padding: const EdgeInsets.symmetric(
                horizontal: PocketDeskSpacing.s16,
              ),
            ),
            onPressed: canStart ? onToggleShare : null,
            icon: Icon(active ? Icons.stop : Icons.play_arrow, size: 20),
            label: Text(active ? 'Stop' : 'Share screen'),
          ),
          if (info != null && info.monitors > 1) ...[
            const SizedBox(width: PocketDeskSpacing.s8),
            DropdownButton<int>(
              value: monitor,
              items: [
                for (var index = 1; index <= info.monitors; index += 1)
                  DropdownMenuItem(value: index, child: Text('M$index')),
              ],
              onChanged: (value) {
                if (value != null) onMonitorChanged(value);
              },
            ),
          ],
          const SizedBox(width: PocketDeskSpacing.s8),
          SegmentedButton<bool>(
            showSelectedIcon: false,
            style: ButtonStyle(
              minimumSize: WidgetStateProperty.all(
                const Size(0, PocketDeskTargets.standard),
              ),
              padding: WidgetStateProperty.all(
                const EdgeInsets.symmetric(horizontal: PocketDeskSpacing.s16),
              ),
            ),
            segments: const [
              ButtonSegment(value: true, label: Text('Control')),
              ButtonSegment(value: false, label: Text('View')),
            ],
            selected: {controlMode},
            onSelectionChanged: (selection) => onModeChanged(selection.first),
          ),
          const SizedBox(width: PocketDeskSpacing.s4),
          IconButton(
            tooltip: landscape ? 'Portrait' : 'Rotate to landscape',
            onPressed: active ? onToggleLandscape : null,
            icon: Icon(
              landscape
                  ? Icons.screen_lock_portrait
                  : Icons.screen_rotation,
            ),
          ),
          IconButton(
            tooltip: 'Reset zoom',
            onPressed: onResetZoom,
            icon: const Icon(Icons.fit_screen),
          ),
          FilterChip(
            label: const Text('Keys'),
            selected: showKeys,
            onSelected: onShowKeysChanged,
          ),
          const SizedBox(width: PocketDeskSpacing.s8),
          DropdownButton<String>(
            value: preset,
            onChanged: (value) {
              if (value != null) onPresetChanged(value);
            },
            items: const [
              DropdownMenuItem(value: 'smooth', child: Text('Smooth')),
              DropdownMenuItem(value: 'balanced', child: Text('Balanced')),
              DropdownMenuItem(value: 'sharp', child: Text('Sharp')),
              DropdownMenuItem(value: 'custom', child: Text('Custom')),
            ],
          ),
          IconButton(
            tooltip: 'Precision loupe',
            onPressed: () => onLoupeChanged(!loupe),
            isSelected: loupe,
            icon: const Icon(Icons.zoom_in),
          ),
          IconButton(
            tooltip: 'Streaming statistics',
            onPressed: () => onStatsChanged(!stats),
            isSelected: stats,
            icon: const Icon(Icons.bar_chart),
          ),
          if (info != null) ...[
            const SizedBox(width: PocketDeskSpacing.s8),
            Text(
              '${info.mw}×${info.mh}',
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ],
        ],
      ),
    );
  }
}

class _RepeatIconButton extends StatefulWidget {
  const _RepeatIconButton({
    required this.tooltip,
    required this.enabled,
    required this.icon,
    required this.onRepeat,
  });

  final String tooltip;
  final bool enabled;
  final IconData icon;
  final VoidCallback onRepeat;

  @override
  State<_RepeatIconButton> createState() => _RepeatIconButtonState();
}

class _RepeatIconButtonState extends State<_RepeatIconButton> {
  Timer? _timer;

  void _start() {
    _timer?.cancel();
    _timer = Timer.periodic(const Duration(milliseconds: 120), (_) {
      if (mounted && widget.enabled) widget.onRepeat();
    });
  }

  void _stop() {
    _timer?.cancel();
    _timer = null;
  }

  @override
  void dispose() {
    _stop();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onLongPressStart: widget.enabled ? (_) => _start() : null,
      onLongPressEnd: widget.enabled ? (_) => _stop() : null,
      onLongPressCancel: _stop,
      child: OutlinedButton(
        style: OutlinedButton.styleFrom(
          minimumSize: const Size(
            PocketDeskTargets.remote,
            PocketDeskTargets.remote,
          ),
          padding: EdgeInsets.zero,
        ),
        onPressed: widget.enabled ? widget.onRepeat : null,
        child: Tooltip(message: widget.tooltip, child: Icon(widget.icon)),
      ),
    );
  }
}

class ScreenControlBar extends StatelessWidget {
  const ScreenControlBar({
    super.key,
    required this.canControl,
    required this.showKeys,
    required this.onClick,
    required this.onScroll,
    required this.textController,
    required this.textFocus,
    required this.onSubmitted,
    required this.onKey,
    required this.stickyKeys,
    required this.onToggleSticky,
  });

  final bool canControl;
  final bool showKeys;
  final ValueChanged<String> onClick;
  final ValueChanged<int> onScroll;
  final TextEditingController textController;
  final FocusNode textFocus;
  final VoidCallback onSubmitted;
  final ValueChanged<String> onKey;
  final Set<String> stickyKeys;
  final ValueChanged<String> onToggleSticky;

  @override
  Widget build(BuildContext context) {
    final colors = PocketDeskColors.of(context);
    return Column(
      children: [
        Row(
          children: [
            for (final (label, button, tooltip, alt) in const [
              ('L', 'left', 'Left click', false),
              ('M', 'middle', 'Middle click', true),
              ('R', 'right', 'Right click', false),
            ]) ...[
              Expanded(
                child: Semantics(
                  button: true,
                  label: tooltip,
                  child: OutlinedButton(
                    style: OutlinedButton.styleFrom(
                      backgroundColor: alt ? colors.surfaceAlt : null,
                      minimumSize: const Size(0, PocketDeskTargets.remote),
                      padding: const EdgeInsets.symmetric(
                        horizontal: PocketDeskSpacing.s8,
                      ),
                    ),
                    onPressed: canControl ? () => onClick(button) : null,
                    child: Text(label, maxLines: 1, softWrap: false),
                  ),
                ),
              ),
              const SizedBox(width: PocketDeskSpacing.s8),
            ],
            _RepeatIconButton(
              tooltip: 'Scroll up',
              enabled: canControl,
              icon: Icons.keyboard_arrow_up,
              onRepeat: () => onScroll(3),
            ),
            const SizedBox(width: PocketDeskSpacing.s8),
            _RepeatIconButton(
              tooltip: 'Scroll down',
              enabled: canControl,
              icon: Icons.keyboard_arrow_down,
              onRepeat: () => onScroll(-3),
            ),
          ],
        ),
        if (showKeys) ...[
          const SizedBox(height: PocketDeskSpacing.s8),
          TextField(
            controller: textController,
            focusNode: textFocus,
            enabled: canControl,
            maxLines: 1,
            textInputAction: TextInputAction.send,
            onSubmitted: (_) {
              if (canControl) onSubmitted();
            },
            decoration: const InputDecoration(
              hintText: 'Tap to open phone keyboard',
              prefixIcon: Icon(Icons.keyboard_outlined, size: 20),
            ),
          ),
          const SizedBox(height: PocketDeskSpacing.s8),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: [
                for (final key in kScreenQuickKeys)
                  Padding(
                    padding: const EdgeInsets.only(right: PocketDeskSpacing.s4),
                    child: OutlinedButton(
                      style: OutlinedButton.styleFrom(
                        minimumSize: const Size(
                          PocketDeskTargets.standard,
                          PocketDeskTargets.standard,
                        ),
                        padding: const EdgeInsets.symmetric(
                          horizontal: PocketDeskSpacing.s8,
                        ),
                      ),
                      onPressed: canControl ? () => onKey(key) : null,
                      child: Text(key == 'backspace' ? 'Bksp' : key),
                    ),
                  ),
                for (final mod in _stickyModifiers)
                  Padding(
                    padding: const EdgeInsets.only(right: PocketDeskSpacing.s4),
                    child: FilterChip(
                      label: Text(mod),
                      selected: stickyKeys.contains(mod),
                      onSelected: (_) => onToggleSticky(mod),
                    ),
                  ),
              ],
            ),
          ),
        ],
      ],
    );
  }
}
