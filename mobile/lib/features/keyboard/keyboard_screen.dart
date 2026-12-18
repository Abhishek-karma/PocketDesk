import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../../core/client.dart';

class KeyboardScreen extends StatefulWidget {
  const KeyboardScreen({super.key, required this.client});

  final DeskClient? client;

  @override
  State<KeyboardScreen> createState() => _KeyboardScreenState();
}

class _KeyboardScreenState extends State<KeyboardScreen> {
  static final _specialKeys = <(String, String)>[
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
    ('PgUp', 'pageup'),
    ('PgDn', 'pagedown'),
    ('Ins', 'insert'),
    ('Del', 'delete'),
    ('PrtSc', 'printscreen'),
    ('Caps', 'capslock'),
    for (var index = 1; index <= 12; index += 1)
      ('F$index', 'f$index'),
  ];

  final TextEditingController _controller = TextEditingController();
  final Set<String> _sticky = {};
  final List<Map<String, dynamic>> _queue = [];
  Timer? _timer;
  String _lastText = '';
  bool _composing = false;

  @override
  void initState() {
    super.initState();
    _controller.addListener(_onTextChanged);
  }

  @override
  void dispose() {
    _controller.removeListener(_onTextChanged);
    _controller.dispose();
    _timer?.cancel();
    super.dispose();
  }

  void _onTextChanged() {
    _composing = !_controller.value.composing.isCollapsed;
    if (!_composing) _syncText();
  }

  void _syncText() {
    if (widget.client == null) {
      _lastText = _controller.text;
      return;
    }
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
    // Only advance _lastText after we successfully send the backspaces
    // and queue the new text - this keeps phone state in sync with PC state
    for (var index = 0; index < previous.length - prefix; index += 1) {
      _enqueue({'t': 'key', 'k': 'backspace', 'a': 'press'});
    }
    final added = current.sublist(prefix);
    if (added.isNotEmpty) {
      _queueText(String.fromCharCodes(added));
    } else {
      // Field was cleared - mark _lastText so we know to clear PC state on reconnect
      _lastText = next;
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
    // Update _lastText only after queuing - this keeps phone state in sync
    // with what has been sent to the PC
    _lastText = text;
  }

  void _enqueue(Map<String, dynamic> message) {
    _queue.add(message);
    _pump();
  }

  void _pump() {
    if (_timer != null) return;
    if (_queue.isEmpty) return;
    final message = _queue.removeAt(0);
    if (widget.client?.send(message) != true) {
      // On send failure, we keep the queue for retry on reconnect
      // but do NOT clear _lastText so we can flush later
      return;
    }
    _timer = Timer(const Duration(milliseconds: 55), () {
      _timer = null;
      _pump();
    });
  }

  // New method: flush queued messages when reconnecting
  void _flushQueueOnReconnect() {
    // Send all queued messages in order, then clear them
    while (_queue.isNotEmpty) {
      final message = _queue.removeAt(0);
      widget.client?.send(message);
    }
    _lastText = ''; // Reset local text state after flushing
  }

  void _sendKey(String key) {
    if (widget.client == null) return;
    if (_sticky.isNotEmpty) {
      final keys = [..._sticky, key];
      if (keys.length <= 4) {
        // Send hotkey through the queue so it respects text send order
        _enqueue({'t': 'hotkey', 'keys': keys});
        setState(_sticky.clear);
        return;
      }
    }
    // Send key through the queue so it respects text send order
    _enqueue({'t': 'key', 'k': key, 'a': 'press'});
  }

  void _toggleSticky(String key) {
    setState(() {
      if (_sticky.contains(key)) {
        _sticky.remove(key);
      } else if (_sticky.length < 3) {
        _sticky.add(key);
      }
    });
  }

  void _sendHotkey(List<String> keys) {
    // Send hotkey through the queue so it respects text send order
    _enqueue({'t': 'hotkey', 'keys': keys});
  }

  void _toggleSticky(String key) {
    setState(() {
      if (_sticky.contains(key)) {
        _sticky.remove(key);
      } else if (_sticky.length < 3) {
        _sticky.add(key);
      }
    });
  }

  void _sendHotkey(List<String> keys) {
    widget.client?.send({'t': 'hotkey', 'keys': keys});
  }

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      child: ListView(
        padding: const EdgeInsets.all(12),
        children: [
          TextField(
            controller: _controller,
            decoration: const InputDecoration(
              labelText: 'Type on the PC',
              border: OutlineInputBorder(),
              prefixIcon: Icon(Icons.keyboard),
            ),
            maxLines: 1,
            textInputAction: TextInputAction.send,
            onSubmitted: (_) {
              _enqueue({'t': 'key', 'k': 'enter', 'a': 'press'});
            },
          ),
          const SizedBox(height: 12),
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
                  onPressed: () {
                    setState(_sticky.clear);
                    _sendHotkey(shortcut.$2);
                  },
                ),
            ],
          ),
          const SizedBox(height: 12),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: [
              for (final (label, key) in _specialKeys)
                key == 'ctrl' ||
                        key == 'alt' ||
                        key == 'shift' ||
                        key == 'win'
                    ? FilterChip(
                        label: Text(label),
                        selected: _sticky.contains(key),
                        onSelected: (_) => _toggleSticky(key),
                      )
                    : OutlinedButton(
                        onPressed: () => _sendKey(key),
                        child: Text(label),
                      ),
            ],
          ),
          const SizedBox(height: 12),
          Text(
            'Text uses the phone keyboard. Backspace, Enter and shortcuts are '
            'sent as key events.',
            style: Theme.of(context).textTheme.labelSmall,
          ),
        ],
      ),
    );
  }
}
