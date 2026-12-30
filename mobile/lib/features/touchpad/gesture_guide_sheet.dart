import 'package:material_ui/material_ui.dart';

import '../../core/theme.dart';

Future<void> showGestureGuideSheet(BuildContext context) {
  return showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    useSafeArea: true,
    builder: (_) => const GestureGuideSheet(),
  );
}

class GestureGuideSheet extends StatefulWidget {
  const GestureGuideSheet({super.key});

  @override
  State<GestureGuideSheet> createState() => _GestureGuideSheetState();
}

class _GestureGuideSheetState extends State<GestureGuideSheet> {
  static const _steps = <(IconData, String, String)>[
    (
      Icons.touch_app_outlined,
      'Move and click',
      'Drag one finger on the touchpad to move the pointer. Tap once for a '
          'left click, or press and hold to drag items.',
    ),
    (
      Icons.swap_vert,
      'Right-click and scroll',
      'Tap with two fingers to right-click. Drag with two fingers, use the '
          'edge rail, or tap Scroll to scroll with one finger.',
    ),
    (
      Icons.keyboard_outlined,
      'Zoom and quick actions',
      'Pinch with two fingers to zoom. Use Copy, Paste, Undo, Switch app and '
          'Show desktop below the touchpad, or tap Keyboard for typing and '
          'clipboard.',
    ),
  ];

  int _step = 0;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final (icon, title, body) = _steps[_step];
    final isLast = _step == _steps.length - 1;

    return Padding(
      padding: const EdgeInsets.fromLTRB(
        PocketDeskSpacing.s16,
        PocketDeskSpacing.s16,
        PocketDeskSpacing.s16,
        PocketDeskSpacing.s24,
      ),
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Wrap(
              alignment: WrapAlignment.spaceBetween,
              crossAxisAlignment: WrapCrossAlignment.center,
              spacing: PocketDeskSpacing.s8,
              runSpacing: PocketDeskSpacing.s4,
              children: [
                Text(
                  'Quick gesture guide',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                TextButton(
                  style: TextButton.styleFrom(
                    minimumSize: const Size(0, PocketDeskTargets.standard),
                  ),
                  onPressed: () => Navigator.of(context).pop(),
                  child: const Text('Skip'),
                ),
              ],
            ),
            const SizedBox(height: PocketDeskSpacing.s8),
            Wrap(
              alignment: WrapAlignment.spaceBetween,
              crossAxisAlignment: WrapCrossAlignment.center,
              spacing: PocketDeskSpacing.s8,
              runSpacing: PocketDeskSpacing.s4,
              children: [
                Text(
                  'Step ${_step + 1} of ${_steps.length}',
                  style: Theme.of(context).textTheme.bodySmall,
                ),
                Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    for (var i = 0; i < _steps.length; i += 1) ...[
                      if (i > 0) const SizedBox(width: PocketDeskSpacing.s8),
                      Container(
                        width: 24,
                        height: 6,
                        decoration: BoxDecoration(
                          color: i == _step
                              ? scheme.primary
                              : scheme.outlineVariant,
                          borderRadius: BorderRadius.circular(3),
                        ),
                      ),
                    ],
                  ],
                ),
              ],
            ),
            const SizedBox(height: PocketDeskSpacing.s24),
            Align(
              alignment: Alignment.centerLeft,
              child: Container(
                width: 64,
                height: 64,
                decoration: BoxDecoration(
                  color: scheme.primaryContainer,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Icon(
                  icon,
                  size: 28,
                  color: scheme.onPrimaryContainer,
                ),
              ),
            ),
            const SizedBox(height: PocketDeskSpacing.s16),
            Text(title, style: Theme.of(context).textTheme.headlineSmall),
            const SizedBox(height: PocketDeskSpacing.s8),
            Text(body, style: Theme.of(context).textTheme.bodyMedium),
            const SizedBox(height: PocketDeskSpacing.s24),
            Wrap(
              alignment: WrapAlignment.spaceBetween,
              crossAxisAlignment: WrapCrossAlignment.center,
              spacing: PocketDeskSpacing.s8,
              runSpacing: PocketDeskSpacing.s8,
              children: [
                if (_step > 0)
                  OutlinedButton(
                    style: OutlinedButton.styleFrom(
                      minimumSize: const Size(0, PocketDeskTargets.standard),
                    ),
                    onPressed: () => setState(() => _step -= 1),
                    child: const Text('Back'),
                  ),
                FilledButton(
                  style: FilledButton.styleFrom(
                    minimumSize: const Size(96, PocketDeskTargets.standard),
                  ),
                  onPressed: () {
                    if (isLast) {
                      Navigator.of(context).pop();
                    } else {
                      setState(() => _step += 1);
                    }
                  },
                  child: Text(isLast ? 'Done' : 'Next'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
