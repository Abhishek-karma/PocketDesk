import 'dart:async';
import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/client.dart';

const int maxClipboardChars = 16384;
const int maxClipboardUtf8Bytes = 49152;

typedef ClipboardReader = Future<String?> Function();
typedef ClipboardWriter = Future<void> Function(String text);

/// Validates text before sending `clipboard_set`; never echoes contents.
String? validateOutgoingClipboardText(String text) {
  if (text.length > maxClipboardChars) {
    return 'Clipboard text is too long (max $maxClipboardChars characters).';
  }
  for (final unit in text.codeUnits) {
    if (unit >= 0xD800 && unit <= 0xDFFF) {
      // Allow valid UTF-16 surrogate pairs only (validated below via runes).
      continue;
    }
    if (unit != 0x09 &&
        unit != 0x0A &&
        unit != 0x0D &&
        ((unit >= 0x00 && unit <= 0x1F) || (unit >= 0x7F && unit <= 0x9F))) {
      return 'Clipboard contains unsupported control characters.';
    }
  }
  for (var i = 0; i < text.length; i += 1) {
    final unit = text.codeUnitAt(i);
    if (unit >= 0xD800 && unit <= 0xDBFF) {
      if (i + 1 >= text.length) {
        return 'Clipboard contains invalid Unicode text.';
      }
      final next = text.codeUnitAt(i + 1);
      if (next < 0xDC00 || next > 0xDFFF) {
        return 'Clipboard contains invalid Unicode text.';
      }
      i += 1;
    } else if (unit >= 0xDC00 && unit <= 0xDFFF) {
      return 'Clipboard contains invalid Unicode text.';
    }
  }
  if (utf8.encode(text).length > maxClipboardUtf8Bytes) {
    return 'Clipboard text exceeds the $maxClipboardUtf8Bytes byte limit.';
  }
  return null;
}

class ClipboardBar extends StatefulWidget {
  const ClipboardBar({
    super.key,
    required this.client,
    required this.connected,
    required this.available,
    this.readClipboard,
    this.writeClipboard,
  });

  final DeskClient? client;
  final bool connected;
  final bool available;
  final ClipboardReader? readClipboard;
  final ClipboardWriter? writeClipboard;

  @override
  State<ClipboardBar> createState() => _ClipboardBarState();
}

class _ClipboardBarState extends State<ClipboardBar> {
  StreamSubscription<Map<String, dynamic>>? _clipSub;
  StreamSubscription<Map<String, dynamic>>? _errSub;
  Completer<Map<String, dynamic>>? _pending;
  bool _busy = false;

  bool get _enabled =>
      widget.connected && widget.available && widget.client != null && !_busy;

  @override
  void initState() {
    super.initState();
    _attach(widget.client);
  }

  @override
  void didUpdateWidget(covariant ClipboardBar oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.client != widget.client) {
      _detach();
      _attach(widget.client);
    }
  }

  @override
  void dispose() {
    _detach();
    super.dispose();
  }

  void _attach(DeskClient? client) {
    if (client == null) return;
    _clipSub = client.clipboardEvents.listen((event) {
      final pending = _pending;
      if (pending != null && !pending.isCompleted) {
        pending.complete(event);
      }
    });
    _errSub = client.serverErrors.listen((error) {
      final pending = _pending;
      if (pending != null && !pending.isCompleted) {
        pending.complete(error);
      }
    });
  }

  void _detach() {
    unawaited(_clipSub?.cancel());
    unawaited(_errSub?.cancel());
    _clipSub = null;
    _errSub = null;
    final pending = _pending;
    if (pending != null && !pending.isCompleted) {
      pending.complete({'t': 'error', 'msg': 'Disconnected.'});
    }
    _pending = null;
  }

  void _showStatus(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(message)));
  }

  Future<String?> _readLocal() async {
    final reader = widget.readClipboard;
    if (reader != null) return reader();
    final data = await Clipboard.getData(Clipboard.kTextPlain);
    return data?.text;
  }

  Future<void> _writeLocal(String text) async {
    final writer = widget.writeClipboard;
    if (writer != null) {
      await writer(text);
      return;
    }
    await Clipboard.setData(ClipboardData(text: text));
  }

  Future<Map<String, dynamic>?> _awaitReply(
    Map<String, dynamic> payload,
  ) async {
    final client = widget.client;
    if (client == null) return null;
    final completer = Completer<Map<String, dynamic>>();
    _pending = completer;
    try {
      if (!client.send(payload)) {
        _showStatus('Not connected.');
        return null;
      }
      return await completer.future.timeout(const Duration(seconds: 5));
    } on TimeoutException {
      _showStatus('PC did not respond to clipboard request.');
      return null;
    } finally {
      if (identical(_pending, completer)) _pending = null;
    }
  }

  Future<void> _sendClipboard() async {
    if (!_enabled) return;
    setState(() => _busy = true);
    try {
      final text = await _readLocal();
      if (text == null) {
        _showStatus('Phone clipboard has no text.');
        return;
      }
      final validationError = validateOutgoingClipboardText(text);
      if (validationError != null) {
        _showStatus(validationError);
        return;
      }
      final reply = await _awaitReply({'t': 'clipboard_set', 's': text});
      if (reply == null) return;
      if (reply['t'] == 'clipboard_ok') {
        _showStatus('Sent ${text.runes.length} chars to PC clipboard.');
      } else {
        final msg = reply['msg'] is String
            ? reply['msg'] as String
            : 'Could not update PC clipboard.';
        _showStatus(msg);
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _getClipboard() async {
    if (!_enabled) return;
    setState(() => _busy = true);
    try {
      final reply = await _awaitReply({'t': 'clipboard_get'});
      if (reply == null) return;
      if (reply['t'] == 'clipboard_data' && reply['s'] is String) {
        final text = reply['s'] as String;
        final truncated = reply['truncated'] == true;
        await _writeLocal(text);
        final suffix = truncated ? ' (truncated)' : '';
        _showStatus(
          'Copied ${text.runes.length} chars from PC clipboard$suffix.',
        );
      } else {
        final msg = reply['msg'] is String
            ? reply['msg'] as String
            : 'Could not read PC clipboard.';
        _showStatus(msg);
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final hint = !widget.available
        ? 'Clipboard is unavailable on this PC.'
        : 'Manual only — nothing syncs until you tap a button.';
    return Card(
      margin: EdgeInsets.zero,
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('Clipboard text', style: Theme.of(context).textTheme.titleSmall),
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                OutlinedButton.icon(
                  onPressed: _enabled ? _sendClipboard : null,
                  icon: const Icon(Icons.upload),
                  label: const Text('Send clipboard'),
                ),
                OutlinedButton.icon(
                  onPressed: _enabled ? _getClipboard : null,
                  icon: const Icon(Icons.download),
                  label: const Text('Get clipboard'),
                ),
              ],
            ),
            const SizedBox(height: 6),
            Text(hint, style: Theme.of(context).textTheme.labelSmall),
          ],
        ),
      ),
    );
  }
}
