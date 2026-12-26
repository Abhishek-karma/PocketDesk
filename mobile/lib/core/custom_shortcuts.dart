/// Pure model and allowlist validation for user-defined hotkey buttons.
///
/// Mirrors `docs/PROTOCOL.md` §4.2 and `server/src/pocketdesk/protocol/base.py`.
class CustomShortcut {
  const CustomShortcut({
    required this.id,
    required this.label,
    required this.keys,
  });

  final String id;
  final String label;
  final List<String> keys;

  Map<String, dynamic> toJson() => {
    'id': id,
    'label': label,
    'keys': keys,
  };

  static CustomShortcut? fromJson(dynamic raw) {
    if (raw is! Map<String, dynamic>) return null;
    final id = raw['id'];
    final label = raw['label'];
    final keys = raw['keys'];
    if (id is! String || id.trim().isEmpty || id.length > 64) return null;
    if (label is! String || keys is! List) return null;
    if (keys.any((item) => item is! String)) return null;
    final normalizedKeys = normalizeShortcutKeys(keys.cast<String>());
    final trimmedLabel = label.trim();
    if (validateCustomShortcut(trimmedLabel, normalizedKeys) != null) {
      return null;
    }
    return CustomShortcut(
      id: id.trim(),
      label: trimmedLabel,
      keys: List<String>.unmodifiable(normalizedKeys),
    );
  }
}

const Set<String> modifierShortcutKeys = {
  'ctrl',
  'alt',
  'shift',
  'win',
  'cmd',
};

const List<String> nonModifierShortcutKeys = [
  'a', 'b', 'c', 'd', 'e', 'f', 'g', 'h', 'i', 'j', 'k', 'l', 'm',
  'n', 'o', 'p', 'q', 'r', 's', 't', 'u', 'v', 'w', 'x', 'y', 'z',
  '0', '1', '2', '3', '4', '5', '6', '7', '8', '9',
  'f1', 'f2', 'f3', 'f4', 'f5', 'f6', 'f7', 'f8', 'f9', 'f10', 'f11', 'f12',
  'f13', 'f14', 'f15', 'f16', 'f17', 'f18', 'f19', 'f20', 'f21', 'f22', 'f23',
  'f24',
  'enter',
  'esc',
  'tab',
  'space',
  'backspace',
  'delete',
  'home',
  'end',
  'pageup',
  'pagedown',
  'up',
  'down',
  'left',
  'right',
  'capslock',
  'insert',
  'printscreen',
];

final Set<String> allowedShortcutKeys = Set<String>.unmodifiable({
  ...modifierShortcutKeys,
  ...nonModifierShortcutKeys,
});

const int maxCustomShortcuts = 24;
const int maxShortcutLabelLength = 32;

final _controlCharPattern = RegExp(r'[\u0000-\u001F\u007F-\u009F]');

List<String> normalizeShortcutKeys(Iterable<String> keys) =>
    keys.map((key) => key.trim().toLowerCase()).toList();

/// Returns a human-readable validation error, or `null` when valid.
String? validateCustomShortcut(String label, List<String> rawKeys) {
  final trimmed = label.trim();
  if (trimmed.isEmpty) return 'Enter a shortcut label.';
  if (trimmed.length > maxShortcutLabelLength) {
    return 'Label must be at most $maxShortcutLabelLength characters.';
  }
  if (_controlCharPattern.hasMatch(trimmed)) {
    return 'Label cannot contain control characters.';
  }

  final keys = normalizeShortcutKeys(rawKeys);
  if (keys.length < 2 || keys.length > 4) {
    return 'Choose 2 to 4 keys.';
  }
  if (keys.toSet().length != keys.length) {
    return 'Each key can only be used once.';
  }
  for (final key in keys) {
    if (!allowedShortcutKeys.contains(key)) {
      return 'Key "$key" is not allowed.';
    }
  }
  final modifiers = keys.where(modifierShortcutKeys.contains).length;
  final nonModifiers = keys.length - modifiers;
  if (modifiers == 0) {
    return 'Include at least one modifier key (Ctrl, Alt, Shift, Win, or Cmd).';
  }
  if (nonModifiers > 1) {
    return 'Include at most one non-modifier key.';
  }
  final keySet = keys.toSet();
  if (keySet.length == 3 &&
      keySet.containsAll(const {'ctrl', 'alt', 'delete'})) {
    return 'Ctrl+Alt+Del is restricted by the OS.';
  }
  return null;
}

List<CustomShortcut> parseCustomShortcuts(dynamic raw) {
  if (raw is! List) return const [];
  final result = <CustomShortcut>[];
  final seenIds = <String>{};
  for (final entry in raw) {
    if (result.length >= maxCustomShortcuts) break;
    final parsed = CustomShortcut.fromJson(entry);
    if (parsed == null || !seenIds.add(parsed.id)) continue;
    result.add(parsed);
  }
  return List<CustomShortcut>.unmodifiable(result);
}

String formatShortcutKeyLabel(String key) {
  return switch (key) {
    'ctrl' => 'Ctrl',
    'alt' => 'Alt',
    'shift' => 'Shift',
    'win' => 'Win',
    'cmd' => 'Cmd',
    'esc' => 'Esc',
    'tab' => 'Tab',
    'enter' => 'Enter',
    'space' => 'Space',
    'backspace' => 'Backspace',
    'delete' => 'Del',
    'home' => 'Home',
    'end' => 'End',
    'pageup' => 'PgUp',
    'pagedown' => 'PgDn',
    'capslock' => 'Caps',
    'insert' => 'Ins',
    'printscreen' => 'PrtSc',
    _ => key.toUpperCase(),
  };
}

String formatShortcutKeys(List<String> keys) =>
    keys.map(formatShortcutKeyLabel).join('+');
