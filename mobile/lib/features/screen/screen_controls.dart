import 'package:material_ui/material_ui.dart';

import '../../core/models.dart';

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

  @override
  Widget build(BuildContext context) {
    final info = this.info;
    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      child: Row(
        children: [
          FilledButton.icon(
            style: FilledButton.styleFrom(
              visualDensity: VisualDensity.compact,
              padding: const EdgeInsets.symmetric(horizontal: 12),
              minimumSize: const Size(0, 36),
              tapTargetSize: MaterialTapTargetSize.shrinkWrap,
            ),
            onPressed: canStart ? onToggleShare : null,
            icon: Icon(active ? Icons.stop : Icons.play_arrow, size: 18),
            label: Text(active ? 'Stop' : 'Share screen'),
          ),
          if (info != null && info.monitors > 1) ...[
            const SizedBox(width: 6),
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
          const SizedBox(width: 6),
          SegmentedButton<bool>(
            showSelectedIcon: false,
            style: ButtonStyle(
              visualDensity: VisualDensity.compact,
              tapTargetSize: MaterialTapTargetSize.shrinkWrap,
              padding: WidgetStateProperty.all(
                const EdgeInsets.symmetric(horizontal: 10),
              ),
            ),
            segments: const [
              ButtonSegment(value: true, label: Text('Control')),
              ButtonSegment(value: false, label: Text('View')),
            ],
            selected: {controlMode},
            onSelectionChanged: (selection) => onModeChanged(selection.first),
          ),
          const SizedBox(width: 2),
          IconButton(
            visualDensity: VisualDensity.compact,
            tooltip: landscape ? 'Portrait' : 'Rotate to landscape',
            onPressed: active ? onToggleLandscape : null,
            icon: Icon(
              landscape
                  ? Icons.screen_lock_portrait
                  : Icons.screen_rotation,
            ),
          ),
          IconButton(
            visualDensity: VisualDensity.compact,
            tooltip: 'Reset zoom',
            onPressed: onResetZoom,
            icon: const Icon(Icons.fit_screen),
          ),
          FilterChip(
            label: const Text('Keys'),
            selected: showKeys,
            onSelected: onShowKeysChanged,
          ),
          if (info != null) ...[
            const SizedBox(width: 6),
            Text(
              '${info.mw}×${info.mh}',
              style: Theme.of(context).textTheme.labelSmall,
            ),
          ],
        ],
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
    return Column(
      children: [
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceEvenly,
          children: [
            for (final (label, button) in const [
              ('L', 'left'),
              ('M', 'middle'),
              ('R', 'right'),
            ])
              Expanded(
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 3),
                  child: FilledButton.tonal(
                    style: FilledButton.styleFrom(
                      visualDensity: VisualDensity.compact,
                      padding: const EdgeInsets.symmetric(
                        horizontal: 8,
                        vertical: 10,
                      ),
                    ),
                    onPressed: canControl ? () => onClick(button) : null,
                    child: Text(label, maxLines: 1, softWrap: false),
                  ),
                ),
              ),
            IconButton(
              tooltip: 'Scroll up',
              onPressed: canControl ? () => onScroll(3) : null,
              icon: const Icon(Icons.keyboard_arrow_up),
            ),
            IconButton(
              tooltip: 'Scroll down',
              onPressed: canControl ? () => onScroll(-3) : null,
              icon: const Icon(Icons.keyboard_arrow_down),
            ),
          ],
        ),
        if (showKeys) ...[
          const SizedBox(height: 6),
          TextField(
            controller: textController,
            focusNode: textFocus,
            enabled: canControl,
            maxLines: 1,
            keyboardAppearance: Brightness.dark,
            textInputAction: TextInputAction.send,
            onSubmitted: (_) {
              if (canControl) onSubmitted();
            },
            decoration: const InputDecoration(
              hintText: 'Tap to open phone keyboard',
              prefixIcon: Icon(Icons.keyboard, size: 20),
              isDense: true,
              border: OutlineInputBorder(),
              contentPadding: EdgeInsets.symmetric(horizontal: 8, vertical: 8),
            ),
          ),
          const SizedBox(height: 4),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: [
                for (final key in kScreenQuickKeys)
                  Padding(
                    padding: const EdgeInsets.only(right: 4),
                    child: OutlinedButton(
                      style: OutlinedButton.styleFrom(
                        padding: const EdgeInsets.symmetric(horizontal: 8),
                        minimumSize: const Size(0, 34),
                        tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                      ),
                      onPressed: canControl ? () => onKey(key) : null,
                      child: Text(key == 'backspace' ? 'Bksp' : key),
                    ),
                  ),
                for (final mod in _stickyModifiers)
                  Padding(
                    padding: const EdgeInsets.only(right: 4),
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
