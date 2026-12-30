import 'dart:async';

import 'package:material_ui/material_ui.dart';

/// Interval between repeated key events while held (~11.7/s, under 20/s limit).
const Duration keyRepeatInterval = Duration(milliseconds: 85);

/// Initial delay before a held key starts repeating.
const Duration keyRepeatDelay = Duration(milliseconds: 350);

/// Button that sends a key once on tap and repeats while held.
class RepeatableKeyButton extends StatefulWidget {
  const RepeatableKeyButton({
    super.key,
    required this.label,
    required this.onTrigger,
    this.enabled = true,
    this.repeatable = false,
    this.tooltip,
    this.compact = false,
  });

  final String label;
  final VoidCallback onTrigger;
  final bool enabled;
  final bool repeatable;
  final String? tooltip;
  final bool compact;

  @override
  State<RepeatableKeyButton> createState() => _RepeatableKeyButtonState();
}

class _RepeatableKeyButtonState extends State<RepeatableKeyButton> {
  Timer? _delayTimer;
  Timer? _repeatTimer;

  void _stopRepeat() {
    _delayTimer?.cancel();
    _delayTimer = null;
    _repeatTimer?.cancel();
    _repeatTimer = null;
  }

  void _startRepeat() {
    if (!widget.enabled || !widget.repeatable) return;
    _stopRepeat();
    _delayTimer = Timer(keyRepeatDelay, () {
      if (!mounted || !widget.enabled) return;
      widget.onTrigger();
      _repeatTimer = Timer.periodic(keyRepeatInterval, (_) {
        if (!mounted || !widget.enabled) {
          _stopRepeat();
          return;
        }
        widget.onTrigger();
      });
    });
  }

  @override
  void didUpdateWidget(covariant RepeatableKeyButton oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!widget.enabled) _stopRepeat();
  }

  @override
  void dispose() {
    _stopRepeat();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final child = OutlinedButton(
      style: widget.compact
          ? OutlinedButton.styleFrom(
              minimumSize: const Size(48, 44),
              padding: const EdgeInsets.symmetric(horizontal: 12),
              visualDensity: VisualDensity.compact,
            )
          : null,
      onPressed: widget.enabled ? widget.onTrigger : null,
      child: Text(widget.label),
    );
    final wrapped = widget.repeatable
        ? Listener(
            onPointerDown: (_) => _startRepeat(),
            onPointerUp: (_) => _stopRepeat(),
            onPointerCancel: (_) => _stopRepeat(),
            child: child,
          )
        : child;
    if (widget.tooltip == null) return wrapped;
    return Tooltip(message: widget.tooltip!, child: wrapped);
  }
}

/// Pinned horizontally scrollable toolbar kept above the soft keyboard.
class PinnedKeyBar extends StatelessWidget {
  const PinnedKeyBar({
    super.key,
    required this.enabled,
    required this.sticky,
    required this.locked,
    required this.onToggleModifier,
    required this.onLockModifier,
    required this.onSendKey,
  });

  final bool enabled;
  final Set<String> sticky;
  final Set<String> locked;
  final ValueChanged<String> onToggleModifier;
  final ValueChanged<String> onLockModifier;
  final ValueChanged<String> onSendKey;

  static const _items = <(String label, String key, bool isMod, bool repeat)>[
    ('Esc', 'esc', false, false),
    ('Tab', 'tab', false, false),
    ('Ctrl', 'ctrl', true, false),
    ('Alt', 'alt', true, false),
    ('Shift', 'shift', true, false),
    ('Win', 'win', true, false),
    ('←', 'left', false, true),
    ('↓', 'down', false, true),
    ('↑', 'up', false, true),
    ('→', 'right', false, true),
    ('Bksp', 'backspace', false, true),
    ('Enter', 'enter', false, false),
    ('Space', 'space', false, true),
  ];

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      decoration: BoxDecoration(
        color: scheme.surfaceContainerLow,
        border: Border(top: BorderSide(color: scheme.outlineVariant)),
      ),
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
      child: SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Row(
          children: [
            for (final (label, key, isMod, repeat) in _items) ...[
              if (isMod)
                _ModifierChip(
                  label: label,
                  active: sticky.contains(key),
                  locked: locked.contains(key),
                  enabled: enabled,
                  onTap: () => onToggleModifier(key),
                  onLongPress: () => onLockModifier(key),
                )
              else
                RepeatableKeyButton(
                  label: label,
                  enabled: enabled,
                  repeatable: repeat,
                  compact: true,
                  tooltip: repeat ? 'Tap or hold to repeat' : null,
                  onTrigger: () => onSendKey(key),
                ),
              const SizedBox(width: 6),
            ],
          ],
        ),
      ),
    );
  }
}

class _ModifierChip extends StatelessWidget {
  const _ModifierChip({
    required this.label,
    required this.active,
    required this.locked,
    required this.enabled,
    required this.onTap,
    required this.onLongPress,
  });

  final String label;
  final bool active;
  final bool locked;
  final bool enabled;
  final VoidCallback onTap;
  final VoidCallback onLongPress;

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onLongPress: enabled ? onLongPress : null,
      child: FilterChip(
        avatar: locked ? const Icon(Icons.lock, size: 16) : null,
        label: Text(label),
        selected: active || locked,
        onSelected: enabled ? (_) => onTap() : null,
        tooltip: 'Tap for next key · Hold to lock',
      ),
    );
  }
}

/// Compact banner shown when one-shot or locked modifiers are active.
class ActiveModifiersBar extends StatelessWidget {
  const ActiveModifiersBar({
    super.key,
    required this.sticky,
    required this.locked,
    required this.onReleaseAll,
  });

  final Set<String> sticky;
  final Set<String> locked;
  final VoidCallback onReleaseAll;

  @override
  Widget build(BuildContext context) {
    final labels = [
      for (final key in {...sticky, ...locked})
        locked.contains(key) ? '${key.toUpperCase()} (locked)' : key.toUpperCase(),
    ];
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Row(
        children: [
          const Icon(Icons.keyboard_command_key, size: 18),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              'Active: ${labels.join(' + ')}',
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ),
          TextButton(
            onPressed: onReleaseAll,
            child: const Text('Release all'),
          ),
        ],
      ),
    );
  }
}

/// Interactive bar shown while Alt is held down for window switching.
class AltTabBar extends StatelessWidget {
  const AltTabBar({
    super.key,
    required this.enabled,
    required this.onStep,
    required this.onDone,
  });

  final bool enabled;
  final ValueChanged<String> onStep;
  final VoidCallback onDone;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      margin: const EdgeInsets.only(bottom: 12),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      decoration: BoxDecoration(
        color: scheme.primaryContainer,
        borderRadius: BorderRadius.circular(8),
      ),
      child: Wrap(
        crossAxisAlignment: WrapCrossAlignment.center,
        spacing: 8,
        runSpacing: 8,
        children: [
          Text(
            'Alt+Tab active',
            style: TextStyle(
              fontWeight: FontWeight.w600,
              color: scheme.onPrimaryContainer,
            ),
          ),
          OutlinedButton(
            onPressed: enabled ? () => onStep('left') : null,
            child: const Text('←'),
          ),
          OutlinedButton(
            onPressed: enabled ? () => onStep('tab') : null,
            child: const Text('Tab'),
          ),
          OutlinedButton(
            onPressed: enabled ? () => onStep('right') : null,
            child: const Text('→'),
          ),
          FilledButton(
            onPressed: onDone,
            child: const Text('Done'),
          ),
        ],
      ),
    );
  }
}
