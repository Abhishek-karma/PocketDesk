import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../../core/client.dart';
import '../../core/custom_shortcuts.dart';
import 'clipboard_bar.dart';
import 'custom_shortcut_dialog.dart';

class KeyboardScreen extends StatefulWidget {
  const KeyboardScreen({
    super.key,
    required this.client,
    this.connected = true,
    this.caps = const [],
    this.customShortcuts = const [],
    this.onCustomShortcutsChanged,
    this.readClipboard,
    this.writeClipboard,
    this.clipboardAllowed = true,
    this.autoSync = false,
    this.onAutoSyncChanged,
    this.onClipboardSynced,
  });

  final DeskClient? client;
  final bool connected;
  final List<String> caps;
  final List<CustomShortcut> customShortcuts;
  final ValueChanged<List<CustomShortcut>>? onCustomShortcutsChanged;
  final ClipboardReader? readClipboard;
  final ClipboardWriter? writeClipboard;
  final bool clipboardAllowed;
  final bool autoSync;
  final ValueChanged<bool>? onAutoSyncChanged;
  final ValueChanged<String>? onClipboardSynced;

  @override
  State<KeyboardScreen> createState() => _KeyboardScreenState();
}

class _KeyboardScreenState extends State<KeyboardScreen> {
  static final _visibleKeys = <(String, String)>[
    ('Esc', 'esc'),
    ('Tab', 'tab'),
    ('Ctrl', 'ctrl'),
    ('Alt', 'alt'),
    ('Shift', 'shift'),
    ('Win', 'win'),
    ('←', 'left'),
    ('↑', 'up'),
    ('↓', 'down'),
    ('→', 'right'),
    ('Home', 'home'),
    ('End', 'end'),
    ('Del', 'delete'),
    ('Caps', 'capslock'),
  ];

  static final _expandableKeys = <(String, String)>[
    ('PgUp', 'pageup'),
    ('PgDn', 'pagedown'),
    ('Ins', 'insert'),
    ('PrtSc', 'printscreen'),
    for (var index = 1; index <= 12; index += 1)
      ('F$index', 'f$index'),
  ];

  final TextEditingController _controller = TextEditingController();
  final Set<String> _sticky = {};
  final List<Map<String, dynamic>> _queue = [];
  Timer? _timer;
  String _lastText = '';
  bool _composing = false;
  bool _resetting = false;

  bool get _canSend => widget.connected && widget.client != null;

  @override
  void initState() {
    super.initState();
    _controller.addListener(_onTextChanged);
  }

  @override
  void didUpdateWidget(covariant KeyboardScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.client != widget.client ||
        oldWidget.connected != widget.connected) {
      // Discard local edits together with the field; after a reconnect the
      // phone field and PC baseline start clean instead of sending deltas
      // against text the PC never received (QA-004).
      _resetLocal();
    }
  }

  @override
  void dispose() {
    _controller.removeListener(_onTextChanged);
    _controller.dispose();
    _timer?.cancel();
    super.dispose();
  }

  void _resetLocal() {
    _resetting = true;
    _timer?.cancel();
    _timer = null;
    _queue.clear();
    _sticky.clear();
    _lastText = '';
    _controller.clear();
    _resetting = false;
  }

  void _onTextChanged() {
    if (_resetting) return;
    _composing = !_controller.value.composing.isCollapsed;
    if (!_composing) _syncText();
  }

  void _syncText() {
    if (!_canSend) return;
    final next = _controller.text;
    if (next == _lastText) return;
    final previous = _lastText.runes.toList();
    final current = next.runes.toList();
    var prefix = 0;
    while (prefix < previous.length &&
        prefix < current.length &&
        previous[prefix] == current[prefix]) {
      prefix += 1;
    }
    _lastText = next;
    for (var index = 0; index < previous.length - prefix; index += 1) {
      _enqueue({'t': 'key', 'k': 'backspace', 'a': 'press'});
    }
    final added = current.sublist(prefix);
    if (added.isNotEmpty) {
      _queueText(String.fromCharCodes(added));
    }
  }

  void _queueText(String text) {
    final runes = text.runes.toList();
    for (var start = 0; start < runes.length; start += 256) {
      final end = (start + 256).clamp(0, runes.length).toInt();
      _enqueue({
        't': 'text',
        's': String.fromCharCodes(runes.sublist(start, end)),
      });
    }
  }

  void _enqueue(Map<String, dynamic> message) {
    if (!_canSend) return;
    _queue.add(message);
    _pump();
  }

  void _pump() {
    if (_timer != null) return;
    if (_queue.isEmpty) return;
    if (!_canSend) {
      _resetLocal();
      return;
    }
    final message = _queue.removeAt(0);
    if (widget.client?.send(message) != true) {
      // The send failed while we were not ready. Discard the queue and local
      // field together so a later reconnect cannot send deltas for lost text.
      _resetLocal();
      return;
    }
    _timer = Timer(const Duration(milliseconds: 55), () {
      _timer = null;
      _pump();
    });
  }

  void _sendKey(String key) {
    if (!_canSend) return;
    if (_sticky.isNotEmpty) {
      final keys = [..._sticky, key];
      if (keys.length <= 4) {
        // Queue hotkeys after pending text so order matches the field (QA-005).
        _enqueue({'t': 'hotkey', 'keys': keys});
        setState(_sticky.clear);
        return;
      }
    }
    _enqueue({'t': 'key', 'k': key, 'a': 'press'});
  }

  void _toggleSticky(String key) {
    if (!_canSend) return;
    setState(() {
      if (_sticky.contains(key)) {
        _sticky.remove(key);
      } else if (_sticky.length < 3) {
        _sticky.add(key);
      }
    });
  }

  void _sendHotkey(List<String> keys) {
    if (!_canSend) return;
    _enqueue({'t': 'hotkey', 'keys': keys});
  }

  Future<void> _addOrEditShortcut({CustomShortcut? existing}) async {
    final callback = widget.onCustomShortcutsChanged;
    if (callback == null) return;
    final result = await showCustomShortcutDialog(context, existing: existing);
    if (result == null || !mounted) return;
    final next = List<CustomShortcut>.from(widget.customShortcuts);
    if (result.deleted && existing != null) {
      next.removeWhere((item) => item.id == existing.id);
    } else if (result.shortcut != null) {
      final index = next.indexWhere((item) => item.id == result.shortcut!.id);
      if (index >= 0) {
        next[index] = result.shortcut!;
      } else if (next.length < maxCustomShortcuts) {
        next.add(result.shortcut!);
      }
    }
    callback(List<CustomShortcut>.unmodifiable(next));
  }

  Widget _buildKey((String, String) item) {
    final label = item.$1;
    final key = item.$2;
    if (key == 'ctrl' ||
        key == 'alt' ||
        key == 'shift' ||
        key == 'win') {
      return FilterChip(
        label: Text(label),
        selected: _sticky.contains(key),
        onSelected: (_) => _toggleSticky(key),
      );
    }
    return OutlinedButton(
      onPressed: _canSend ? () => _sendKey(key) : null,
      child: Text(label),
    );
  }

  @override
  Widget build(BuildContext context) {
    final enabled = _canSend;
    final canManageShortcuts = widget.onCustomShortcutsChanged != null;
    final canAddShortcut =
        canManageShortcuts && widget.customShortcuts.length < maxCustomShortcuts;
    return SafeArea(
      child: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Text('Keyboard', style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: 8),
          TextField(
            controller: _controller,
            enabled: enabled,
            decoration: const InputDecoration(
              labelText: 'Type on the PC',
              prefixIcon: Icon(Icons.keyboard_outlined),
            ),
            maxLines: 1,
            textInputAction: TextInputAction.send,
            onSubmitted: (_) {
              if (enabled) {
                _enqueue({'t': 'key', 'k': 'enter', 'a': 'press'});
              }
            },
          ),
          const SizedBox(height: 16),
          Text('Shortcuts', style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              for (final shortcut in const [
                ('Copy', ['ctrl', 'c']),
                ('Paste', ['ctrl', 'v']),
                ('Undo', ['ctrl', 'z']),
                ('Alt+Tab', ['alt', 'tab']),
                ('Win+D', ['win', 'd']),
              ])
                ActionChip(
                  label: Text(shortcut.$1),
                  onPressed: enabled
                      ? () {
                          setState(_sticky.clear);
                          _sendHotkey(shortcut.$2);
                        }
                      : null,
                ),
              ActionChip(
                avatar: const Icon(Icons.mouse_outlined, size: 18),
                label: const Text('Middle click'),
                onPressed: enabled
                    ? () {
                        widget.client?.send({
                          't': 'click',
                          'b': 'middle',
                          'n': 1,
                        });
                      }
                    : null,
              ),
              for (final custom in widget.customShortcuts)
                Tooltip(
                  message: formatShortcutKeys(custom.keys),
                  child: InputChip(
                    label: Text(custom.label),
                    onPressed: enabled
                        ? () {
                            setState(_sticky.clear);
                            _sendHotkey(custom.keys);
                          }
                        : null,
                    onDeleted: canManageShortcuts
                        ? () => _addOrEditShortcut(existing: custom)
                        : null,
                    deleteIcon: const Icon(Icons.edit_outlined, size: 18),
                    deleteButtonTooltipMessage: 'Edit shortcut',
                  ),
                ),
              if (canManageShortcuts)
                ActionChip(
                  avatar: const Icon(Icons.add, size: 18),
                  label: const Text('Add shortcut'),
                  onPressed: canAddShortcut ? () => _addOrEditShortcut() : null,
                ),
            ],
          ),
          const SizedBox(height: 16),
          ClipboardBar(
            client: widget.client,
            connected: widget.connected,
            available: widget.caps.contains('clipboard'),
            allowed: widget.clipboardAllowed,
            autoSync: widget.autoSync,
            onAutoSyncChanged: widget.onAutoSyncChanged,
            onSyncedText: widget.onClipboardSynced,
            readClipboard: widget.readClipboard,
            writeClipboard: widget.writeClipboard,
          ),
          const SizedBox(height: 16),
          const Divider(),
          const SizedBox(height: 16),
          Text('Keys', style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              for (final item in _visibleKeys) _buildKey(item),
            ],
          ),
          const SizedBox(height: 8),
          ExpansionTile(
            tilePadding: EdgeInsets.zero,
            title: const Text('More keys'),
            initiallyExpanded: false,
            children: [
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    for (final item in _expandableKeys) _buildKey(item),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          Text(
            'Backspace, Enter and shortcuts are sent as key events.',
            style: Theme.of(context).textTheme.bodySmall,
          ),
        ],
      ),
    );
  }
}
