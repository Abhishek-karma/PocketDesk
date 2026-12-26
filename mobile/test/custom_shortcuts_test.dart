import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:pocketdesk/core/custom_shortcuts.dart';
import 'package:pocketdesk/core/models.dart';

void main() {
  test('validates custom shortcut labels and allowlisted keys', () {
    expect(validateCustomShortcut('Save', ['ctrl', 's']), isNull);
    expect(validateCustomShortcut('Task Mgr', ['ctrl', 'shift', 'esc']), isNull);
    expect(validateCustomShortcut('Switch', ['alt', 'tab']), isNull);
    expect(validateCustomShortcut('Mods only', ['ctrl', 'shift']), isNull);

    expect(validateCustomShortcut('  ', ['ctrl', 's']), isNotNull);
    expect(validateCustomShortcut('a' * 33, ['ctrl', 's']), isNotNull);
    expect(validateCustomShortcut('Bad\nlabel', ['ctrl', 's']), isNotNull);
    expect(validateCustomShortcut('Shell', ['ctrl', 'powershell']), isNotNull);
    expect(validateCustomShortcut('One', ['ctrl']), isNotNull);
    expect(validateCustomShortcut('NoMod', ['a', 'b']), isNotNull);
    expect(validateCustomShortcut('TwoNonMod', ['ctrl', 'a', 'b']), isNotNull);
    expect(validateCustomShortcut('Dup', ['ctrl', 'ctrl']), isNotNull);
    expect(
      validateCustomShortcut('Restricted', ['ctrl', 'alt', 'delete']),
      isNotNull,
    );
  });

  test('AppSettings persists valid custom shortcuts and drops invalid ones', () {
    const shortcut = CustomShortcut(
      id: 'sc_1',
      label: 'New Tab',
      keys: ['ctrl', 't'],
    );
    final raw = jsonEncode(
      const AppSettings(customShortcuts: [shortcut]).toJson(),
    );
    final restored = AppSettings.fromJsonString(raw);
    expect(restored.customShortcuts.length, 1);
    expect(restored.customShortcuts.first.label, 'New Tab');
    expect(restored.customShortcuts.first.keys, ['ctrl', 't']);

    final mixed = jsonEncode({
      'customShortcuts': [
        {'id': 'ok', 'label': 'Find', 'keys': ['CTRL', 'F']},
        {'id': 'bad1', 'label': 'Evil', 'keys': ['ctrl', 'powershell']},
        {'id': 'bad2', 'label': 'CAD', 'keys': ['ctrl', 'alt', 'delete']},
        {'id': 'ok', 'label': 'DupId', 'keys': ['ctrl', 's']},
      ],
    });
    final sanitized = AppSettings.fromJsonString(mixed);
    expect(sanitized.customShortcuts.length, 1);
    expect(sanitized.customShortcuts.first.id, 'ok');
    expect(sanitized.customShortcuts.first.keys, ['ctrl', 'f']);
  });
}
