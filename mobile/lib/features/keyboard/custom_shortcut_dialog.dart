import 'package:material_ui/material_ui.dart';

import '../../core/custom_shortcuts.dart';

class CustomShortcutDialogResult {
  const CustomShortcutDialogResult({this.shortcut, this.deleted = false});

  final CustomShortcut? shortcut;
  final bool deleted;
}

Future<CustomShortcutDialogResult?> showCustomShortcutDialog(
  BuildContext context, {
  CustomShortcut? existing,
}) {
  return showDialog<CustomShortcutDialogResult>(
    context: context,
    builder: (_) => _CustomShortcutDialog(existing: existing),
  );
}

class _CustomShortcutDialog extends StatefulWidget {
  const _CustomShortcutDialog({this.existing});

  final CustomShortcut? existing;

  @override
  State<_CustomShortcutDialog> createState() => _CustomShortcutDialogState();
}

class _CustomShortcutDialogState extends State<_CustomShortcutDialog> {
  static const _modifierOrder = ['ctrl', 'alt', 'shift', 'win', 'cmd'];

  late final TextEditingController _labelController;
  final Set<String> _modifiers = {};
  String? _key;
  String? _error;

  @override
  void initState() {
    super.initState();
    final existing = widget.existing;
    _labelController = TextEditingController(text: existing?.label ?? '');
    if (existing != null) {
      for (final key in existing.keys) {
        if (modifierShortcutKeys.contains(key)) {
          _modifiers.add(key);
        } else {
          _key = key;
        }
      }
    } else {
      _modifiers.add('ctrl');
      _key = 's';
    }
  }

  @override
  void dispose() {
    _labelController.dispose();
    super.dispose();
  }

  List<String> get _selectedKeys => [
    for (final mod in _modifierOrder)
      if (_modifiers.contains(mod)) mod,
    ?_key,
  ];

  void _toggleModifier(String mod) {
    setState(() {
      _error = null;
      if (_modifiers.contains(mod)) {
        _modifiers.remove(mod);
      } else if (_selectedKeys.length < 4) {
        _modifiers.add(mod);
      } else {
        _error = 'Choose 2 to 4 keys.';
      }
    });
  }

  void _save() {
    final label = _labelController.text.trim();
    final keys = _selectedKeys;
    final error = validateCustomShortcut(label, keys);
    if (error != null) {
      setState(() => _error = error);
      return;
    }
    final id =
        widget.existing?.id ??
        'sc_${DateTime.now().microsecondsSinceEpoch.toRadixString(36)}';
    Navigator.of(context).pop(
      CustomShortcutDialogResult(
        shortcut: CustomShortcut(
          id: id,
          label: label,
          keys: List<String>.unmodifiable(keys),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final editing = widget.existing != null;
    final preview = _selectedKeys.isEmpty
        ? 'None selected'
        : formatShortcutKeys(_selectedKeys);
    return AlertDialog(
      title: Text(editing ? 'Edit shortcut' : 'New shortcut'),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            TextField(
              controller: _labelController,
              maxLength: maxShortcutLabelLength,
              decoration: const InputDecoration(
                labelText: 'Button label',
                hintText: 'e.g. Save',
                border: OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 8),
            Text('Modifiers', style: Theme.of(context).textTheme.labelMedium),
            const SizedBox(height: 4),
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: [
                for (final mod in _modifierOrder)
                  FilterChip(
                    label: Text(formatShortcutKeyLabel(mod)),
                    selected: _modifiers.contains(mod),
                    onSelected: (_) => _toggleModifier(mod),
                  ),
              ],
            ),
            const SizedBox(height: 12),
            DropdownButtonFormField<String?>(
              initialValue: _key,
              isExpanded: true,
              decoration: const InputDecoration(
                labelText: 'Key (optional)',
                border: OutlineInputBorder(),
              ),
              items: [
                const DropdownMenuItem<String?>(
                  value: null,
                  child: Text(
                    'None (modifiers only)',
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                for (final key in nonModifierShortcutKeys)
                  DropdownMenuItem<String?>(
                    value: key,
                    child: Text(
                      formatShortcutKeyLabel(key),
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
              ],
              onChanged: (value) => setState(() {
                _error = null;
                _key = value;
              }),
            ),
            const SizedBox(height: 12),
            Text(
              'Hotkey: $preview',
              style: Theme.of(context).textTheme.bodySmall,
            ),
            if (_error != null) ...[
              const SizedBox(height: 8),
              Text(
                _error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ],
          ],
        ),
      ),
      actions: [
        if (editing)
          TextButton(
            onPressed: () => Navigator.of(context)
                .pop(const CustomShortcutDialogResult(deleted: true)),
            child: const Text('Delete'),
          ),
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Cancel'),
        ),
        FilledButton(onPressed: _save, child: const Text('Save')),
      ],
    );
  }
}
