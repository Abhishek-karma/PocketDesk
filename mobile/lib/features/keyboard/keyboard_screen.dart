import 'dart:async';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/client.dart';
import '../../core/custom_shortcuts.dart';
import 'clipboard_bar.dart';
import 'custom_shortcut_dialog.dart';
import 'pinned_key_bar.dart';

class KeyboardScreen extends StatefulWidget {
  const KeyboardScreen({
    super.key,
    required this.client,
    this.connected = true,
    this.caps = const [],
    this.haptics = false,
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
  final bool haptics;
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

class _KeyboardScreenState extends State<KeyboardScreen>
    with WidgetsBindingObserver {
  static final _visibleKeys = <(String label, String key, bool repeat)>[
    ('Bksp', 'backspace', true),
    ('Enter', 'enter', false),
    ('Space', 'space', true),
    ('Home', 'home', false),
    ('End', 'end', false),
    ('Del', 'delete', true),
    ('Caps', 'capslock', false),
  ];

  static final _expandableKeys = <(String label, String key, bool repeat)>[
    ('PgUp', 'pageup', true),
    ('PgDn', 'pagedown', true),
    ('Ins', 'insert', false),
    ('PrtSc', 'printscreen', false),
    for (var index = 1; index <= 12; index += 1) ('F$index', 'f$index', false),
  ];

  static const _presetShortcuts = <(String label, List<String> keys)>[
    ('Copy', ['ctrl', 'c']),
    ('Paste', ['ctrl', 'v']),
    ('Cut', ['ctrl', 'x']),
    ('Select all', ['ctrl', 'a']),
    ('Undo', ['ctrl', 'z']),
    ('Redo', ['ctrl', 'y']),
    ('Find', ['ctrl', 'f']),
    ('Close tab', ['ctrl', 'w']),
    ('Alt+Tab', ['alt', 'tab']),
    ('Win+D', ['win', 'd']),
    ('Task Mgr', ['ctrl', 'shift', 'esc']),
  ];

  static final _asciiAlnum = RegExp(r'^[a-zA-Z0-9]$');

  final TextEditingController _controller = TextEditingController();
  final Set<String> _sticky = {};
  final Set<String> _locked = {};
  final List<Map<String, dynamic>> _queue = [];
  Timer? _timer;
  String _lastText = '';
  bool _composing = false;
  bool _resetting = false;
  bool _privateMode = false;
  bool _altTabActive = false;

  bool get _canSend => widget.connected && widget.client != null;
  Set<String> get _activeModifiers => {..._sticky, ..._locked};

  void _haptic() {
    if (widget.haptics) unawaited(HapticFeedback.selectionClick());
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _controller.addListener(_onTextChanged);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state != AppLifecycleState.resumed) {
      _releaseAltTab();
      if (_activeModifiers.isNotEmpty && mounted) {
        setState(() {
          _sticky.clear();
          _locked.clear();
        });
      }
    }
  }

  @override
  void didUpdateWidget(covariant KeyboardScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.client != widget.client ||
        oldWidget.connected != widget.connected) {
      _releaseAltTab(sendRelease: false);
      // Discard local edits together with the field; after a reconnect the
      // phone field and PC baseline start clean instead of sending deltas
      // against text the PC never received (QA-004).
      _resetLocal();
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _releaseAltTab();
    _controller.removeListener(_onTextChanged);
    _controller.dispose();
    _timer?.cancel();
    super.dispose();
  }

  void _resetLocal({bool clearModifiers = true}) {
    _resetting = true;
    _timer?.cancel();
    _timer = null;
    _queue.clear();
    if (clearModifiers) {
      _sticky.clear();
      _locked.clear();
    }
    _lastText = '';
    _controller.clear();
    _resetting = false;
  }

  void _clearFieldOnly() {
    _resetting = true;
    _lastText = '';
    _controller.clear();
    _resetting = false;
    setState(() {});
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
    final added = current.sublist(prefix);
    final removed = previous.length - prefix;

    // When a modifier is active/locked, turn a single typed ASCII letter/digit
    // into a hotkey (e.g. Ctrl + a -> Ctrl+A) instead of typing raw text.
    if (_activeModifiers.isNotEmpty && removed == 0 && added.length == 1) {
      final char = String.fromCharCodes(added);
      if (_asciiAlnum.hasMatch(char)) {
        _resetting = true;
        _controller.text = _lastText;
        _controller.selection = TextSelection.collapsed(offset: _lastText.length);
        _resetting = false;
        _sendKey(char.toLowerCase());
        return;
      }
    }

    _lastText = next;
    for (var index = 0; index < removed; index += 1) {
      _enqueue({'t': 'key', 'k': 'backspace', 'a': 'press'});
    }
    if (added.isNotEmpty) _queueText(String.fromCharCodes(added));
  }

  void _queueText(String text) {
    final runes = text.runes.toList();
    for (var start = 0; start < runes.length; start += 256) {
      final end = (start + 256).clamp(0, runes.length).toInt();
      _enqueue({'t': 'text', 's': String.fromCharCodes(runes.sublist(start, end))});
    }
  }

  void _enqueue(Map<String, dynamic> message) {
    if (!_canSend) return;
    _queue.add(message);
    if (mounted) setState(() {});
    _pump();
  }

  void _pump() {
    if (_timer != null || _queue.isEmpty) return;
    if (!_canSend) {
      _resetLocal();
      return;
    }
    final message = _queue.removeAt(0);
    if (widget.client?.send(message) != true) {
      _resetLocal();
      return;
    }
    if (mounted) setState(() {});
    _timer = Timer(const Duration(milliseconds: 55), () {
      _timer = null;
      _pump();
    });
  }

  void _sendKey(String key) {
    if (!_canSend) return;
    _haptic();
    final mods = _activeModifiers;
    if (mods.isNotEmpty) {
      final keys = [...mods, key];
      if (keys.length <= 4) {
        _enqueue({'t': 'hotkey', 'keys': keys});
        if (_sticky.isNotEmpty) setState(_sticky.clear);
        return;
      }
    }
    _enqueue({'t': 'key', 'k': key, 'a': 'press'});
  }

  void _toggleModifier(String key) {
    if (!_canSend) return;
    _haptic();
    setState(() {
      if (_locked.contains(key)) {
        _locked.remove(key);
        _sticky.remove(key);
      } else if (_sticky.contains(key)) {
        // Second tap promotes a one-shot modifier to locked.
        _sticky.remove(key);
        _locked.add(key);
      } else if (_activeModifiers.length < 3) {
        _sticky.add(key);
      }
    });
  }

  void _lockModifier(String key) {
    if (!_canSend) return;
    _haptic();
    setState(() {
      if (_locked.contains(key)) {
        _locked.remove(key);
      } else if (_activeModifiers.length < 3 || _sticky.contains(key)) {
        _sticky.remove(key);
        _locked.add(key);
      }
    });
  }

  void _releaseAllModifiers() {
    _haptic();
    setState(() {
      _sticky.clear();
      _locked.clear();
    });
  }

  void _startAltTab() {
    if (!_canSend || _altTabActive) return;
    _haptic();
    setState(() {
      _sticky.clear();
      _locked.clear();
      _altTabActive = true;
    });
    _enqueue({'t': 'key', 'k': 'alt', 'a': 'down'});
    _enqueue({'t': 'key', 'k': 'tab', 'a': 'press'});
  }

  void _stepAltTab(String key) {
    if (!_canSend || !_altTabActive) return;
    _haptic();
    _enqueue({'t': 'key', 'k': key, 'a': 'press'});
  }

  void _releaseAltTab({bool sendRelease = true}) {
    if (!_altTabActive) return;
    _altTabActive = false;
    if (sendRelease && widget.client != null) {
      widget.client!.send({'t': 'key', 'k': 'alt', 'a': 'up'});
    }
    if (mounted) setState(() {});
  }

  void _sendHotkey(List<String> keys) {
    if (!_canSend) return;
    _haptic();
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

  @override
  Widget build(BuildContext context) {
    final enabled = _canSend;
    final canManageShortcuts = widget.onCustomShortcutsChanged != null;
    final canAddShortcut =
        canManageShortcuts && widget.customShortcuts.length < maxCustomShortcuts;
    return SafeArea(
      child: Column(
        children: [
          Expanded(
            child: ListView(
              padding: const EdgeInsets.all(16),
              children: [
                Row(
                  children: [
                    Text('Keyboard', style: Theme.of(context).textTheme.titleMedium),
                    const Spacer(),
                    if (_queue.length > 1)
                      Padding(
                        padding: const EdgeInsets.only(right: 8),
                        child: Text(
                          'Sending ${_queue.length}…',
                          style: Theme.of(context).textTheme.bodySmall,
                        ),
                      ),
                    FilterChip(
                      avatar: Icon(
                        _privateMode ? Icons.visibility_off : Icons.visibility_outlined,
                        size: 16,
                      ),
                      label: const Text('Private'),
                      selected: _privateMode,
                      onSelected: (value) => setState(() => _privateMode = value),
                      tooltip: 'Hide text and disable keyboard suggestions/learning',
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                if (_altTabActive)
                  AltTabBar(
                    enabled: enabled,
                    onStep: _stepAltTab,
                    onDone: _releaseAltTab,
                  ),
                if (_activeModifiers.isNotEmpty)
                  ActiveModifiersBar(
                    sticky: _sticky,
                    locked: _locked,
                    onReleaseAll: _releaseAllModifiers,
                  ),
                TextField(
                  controller: _controller,
                  enabled: enabled,
                  obscureText: _privateMode,
                  autocorrect: !_privateMode,
                  enableSuggestions: !_privateMode,
                  enableIMEPersonalizedLearning: !_privateMode,
                  maxLines: _privateMode ? 1 : 3,
                  minLines: 1,
                  decoration: InputDecoration(
                    labelText: _privateMode ? 'Private input (password)' : 'Type on the PC',
                    prefixIcon: Icon(
                      _privateMode ? Icons.password : Icons.keyboard_outlined,
                    ),
                    suffixIcon: _controller.text.isEmpty
                        ? null
                        : IconButton(
                            tooltip: 'Clear field',
                            onPressed: _clearFieldOnly,
                            icon: const Icon(Icons.close),
                          ),
                  ),
                  textInputAction: TextInputAction.send,
                  onSubmitted: (_) {
                    if (enabled) _enqueue({'t': 'key', 'k': 'enter', 'a': 'press'});
                  },
                ),
                const SizedBox(height: 16),
                Text('Shortcuts', style: Theme.of(context).textTheme.titleMedium),
                const SizedBox(height: 8),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    for (final shortcut in _presetShortcuts)
                      ActionChip(
                        label: Text(shortcut.$1),
                        onPressed: enabled
                            ? () {
                                setState(() {
                                  _sticky.clear();
                                  _locked.clear();
                                });
                                _sendHotkey(shortcut.$2);
                              }
                            : null,
                      ),
                    ActionChip(
                      avatar: const Icon(Icons.swap_horiz, size: 18),
                      label: const Text('Switch app'),
                      onPressed: enabled ? _startAltTab : null,
                    ),
                    ActionChip(
                      avatar: const Icon(Icons.mouse_outlined, size: 18),
                      label: const Text('Middle click'),
                      onPressed: enabled
                          ? () {
                              _haptic();
                              widget.client?.send({'t': 'click', 'b': 'middle', 'n': 1});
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
                                  setState(() {
                                    _sticky.clear();
                                    _locked.clear();
                                  });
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
                const SizedBox(height: 12),
                Text('Keys', style: Theme.of(context).textTheme.titleMedium),
                const SizedBox(height: 8),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    for (final (label, key, repeat) in _visibleKeys)
                      RepeatableKeyButton(
                        label: label,
                        enabled: enabled,
                        repeatable: repeat,
                        onTrigger: () => _sendKey(key),
                      ),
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
                          for (final (label, key, repeat) in _expandableKeys)
                            RepeatableKeyButton(
                              label: label,
                              enabled: enabled,
                              repeatable: repeat,
                              onTrigger: () => _sendKey(key),
                            ),
                        ],
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
          PinnedKeyBar(
            enabled: enabled,
            sticky: _sticky,
            locked: _locked,
            onToggleModifier: _toggleModifier,
            onLockModifier: _lockModifier,
            onSendKey: _sendKey,
          ),
        ],
      ),
    );
  }
}
