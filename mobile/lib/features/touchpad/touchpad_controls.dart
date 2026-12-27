import 'package:material_ui/material_ui.dart';

import '../../core/theme.dart';

class ControlQuickActionsRow extends StatelessWidget {
  const ControlQuickActionsRow({
    super.key,
    required this.enabled,
    required this.onHotkey,
  });

  final bool enabled;
  final ValueChanged<List<String>> onHotkey;

  static const _actions = <(String, List<String>, IconData)>[
    ('Copy', ['ctrl', 'c'], Icons.content_copy),
    ('Paste', ['ctrl', 'v'], Icons.content_paste),
    ('Undo', ['ctrl', 'z'], Icons.undo),
    ('Switch app', ['alt', 'tab'], Icons.swap_horiz),
    ('Show desktop', ['win', 'd'], Icons.desktop_windows_outlined),
  ];

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      height: PocketDeskTargets.remote,
      child: ListView.separated(
        scrollDirection: Axis.horizontal,
        itemCount: _actions.length,
        separatorBuilder: (_, _) =>
            const SizedBox(width: PocketDeskSpacing.s8),
        itemBuilder: (context, index) {
          final (label, keys, icon) = _actions[index];
          return Semantics(
            button: true,
            label: label,
            child: OutlinedButton.icon(
              style: OutlinedButton.styleFrom(
                minimumSize: const Size(0, PocketDeskTargets.remote),
                padding: const EdgeInsets.symmetric(
                  horizontal: PocketDeskSpacing.s16,
                ),
              ),
              onPressed: enabled ? () => onHotkey(keys) : null,
              icon: Icon(icon, size: 18),
              label: Text(label),
            ),
          );
        },
      ),
    );
  }
}

class ControlPrimaryRow extends StatelessWidget {
  const ControlPrimaryRow({
    super.key,
    required this.enabled,
    required this.scrollMode,
    required this.onLeftClick,
    required this.onRightClick,
    required this.onToggleScroll,
    this.onOpenKeyboard,
  });

  final bool enabled;
  final bool scrollMode;
  final VoidCallback onLeftClick;
  final VoidCallback onRightClick;
  final VoidCallback onToggleScroll;
  final VoidCallback? onOpenKeyboard;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final colors = PocketDeskColors.of(context);
    final labelStyle = const TextStyle(fontSize: 14, height: 1.15);

    Widget button({
      required String label,
      required String semanticsLabel,
      required IconData icon,
      required VoidCallback? onPressed,
      bool primary = false,
      bool active = false,
    }) {
      final style = primary
          ? FilledButton.styleFrom(
              minimumSize: const Size(0, PocketDeskTargets.remote),
              padding: const EdgeInsets.symmetric(
                horizontal: PocketDeskSpacing.s4,
                vertical: PocketDeskSpacing.s8,
              ),
            )
          : OutlinedButton.styleFrom(
              backgroundColor: active ? scheme.primaryContainer : colors.surfaceAlt,
              foregroundColor: active ? scheme.onPrimaryContainer : scheme.onSurface,
              side: BorderSide(
                color: active ? scheme.primary : colors.border,
                width: active ? 2 : 1,
              ),
              minimumSize: const Size(0, PocketDeskTargets.remote),
              padding: const EdgeInsets.symmetric(
                horizontal: PocketDeskSpacing.s4,
                vertical: PocketDeskSpacing.s8,
              ),
            );
      final child = Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 18),
          const SizedBox(height: PocketDeskSpacing.s4),
          Text(
            label,
            textAlign: TextAlign.center,
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: labelStyle,
          ),
        ],
      );
      return Expanded(
        child: Semantics(
          button: true,
          toggled: active ? true : null,
          label: semanticsLabel,
          child: primary
              ? FilledButton(
                  style: style,
                  onPressed: onPressed,
                  child: child,
                )
              : OutlinedButton(
                  style: style,
                  onPressed: onPressed,
                  child: child,
                ),
        ),
      );
    }

    return Row(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        button(
          label: 'Left click',
          semanticsLabel: 'Left click',
          icon: Icons.mouse_outlined,
          onPressed: enabled ? onLeftClick : null,
        ),
        const SizedBox(width: PocketDeskSpacing.s8),
        button(
          label: 'Right click',
          semanticsLabel: 'Right click',
          icon: Icons.touch_app_outlined,
          onPressed: enabled ? onRightClick : null,
        ),
        if (onOpenKeyboard != null) ...[
          const SizedBox(width: PocketDeskSpacing.s8),
          button(
            label: 'Keyboard',
            semanticsLabel: 'Open keyboard, shortcuts and clipboard',
            icon: Icons.keyboard_outlined,
            primary: true,
            onPressed: onOpenKeyboard,
          ),
        ],
        const SizedBox(width: PocketDeskSpacing.s8),
        button(
          label: 'Scroll',
          semanticsLabel: scrollMode
              ? 'Scroll mode on. Tap to return to pointer mode.'
              : 'Scroll mode off. Tap to scroll with one finger.',
          icon: Icons.swap_vert,
          active: scrollMode,
          onPressed: enabled ? onToggleScroll : null,
        ),
      ],
    );
  }
}
