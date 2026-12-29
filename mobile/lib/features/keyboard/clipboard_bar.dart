import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../../core/clipboard_sync.dart';
import '../../core/client.dart';
import '../../core/friendly_errors.dart';
import '../../core/theme.dart';

export '../../core/clipboard_sync.dart'
    show maxClipboardChars, maxClipboardUtf8Bytes, validateOutgoingClipboardText;

typedef ClipboardReader = Future<String?> Function();
typedef ClipboardWriter = Future<void> Function(String text);

class ClipboardBar extends StatefulWidget {
  const ClipboardBar({
    super.key,
    required this.client,
    required this.connected,
    required this.available,
    this.allowed = true,
    this.autoSync = false,
    this.onAutoSyncChanged,
    this.onSyncedText,
    this.readClipboard,
    this.writeClipboard,
  });

  final DeskClient? client;
  final bool connected;
  final bool available;
  final bool allowed;
  final bool autoSync;
  final ValueChanged<bool>? onAutoSyncChanged;
  final ValueChanged<String>? onSyncedText;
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
      widget.connected &&
      widget.available &&
      widget.allowed &&
      widget.client != null &&
      !_busy;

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
    } else if ((!widget.connected || !widget.allowed || !widget.available) &&
        _pending != null &&
        !_pending!.isCompleted) {
      _pending!.complete({'t': 'error', 'code': 'closed', 'msg': 'Disconnected.'});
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
      final code = error['code'];
      if (code is String &&
          code != 'forbidden' &&
          code != 'not_available' &&
          code != 'bad_message' &&
          code != 'rate_limited' &&
          code != 'too_large' &&
          code != 'closed' &&
          code != 'timeout') {
        return;
      }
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
      pending.complete({'t': 'error', 'code': 'closed', 'msg': 'Disconnected.'});
    }
    _pending = null;
  }

  void _showStatus(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(message)));
  }

  Future<ClipboardReadResult> _readLocal() async {
    final reader = widget.readClipboard;
    if (reader != null) return ClipboardReadResult(text: await reader());
    return readPhoneClipboardSafely();
  }

  Future<void> _writeLocal(String text) async {
    final writer = widget.writeClipboard;
    if (writer != null) {
      await writer(text);
      return;
    }
    await writePhoneClipboard(text);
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
        _showStatus(friendlyErrorFor('', code: 'closed').message);
        return null;
      }
      return await completer.future.timeout(const Duration(seconds: 5));
    } on TimeoutException {
      _showStatus(friendlyErrorFor('', code: 'timeout').message);
      return null;
    } finally {
      if (identical(_pending, completer)) _pending = null;
    }
  }

  Future<void> _pasteOnPc() async {
    if (!_enabled) return;
    setState(() => _busy = true);
    try {
      final read = await _readLocal();
      if (read.sensitive) {
        _showStatus('Skipped sensitive clipboard item.');
        return;
      }
      final text = read.text;
      if (text == null || text.isEmpty) {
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
      if (reply['t'] != 'clipboard_ok') {
        final code = reply['code'] is String ? reply['code'] as String : '';
        final raw = reply['msg'] is String ? reply['msg'] as String : '';
        _showStatus(friendlyErrorFor(raw, code: code).message);
        return;
      }
      widget.onSyncedText?.call(text);
      // Only send Ctrl+V after clipboard_ok AND if still connected/permitted.
      if (!mounted ||
          !widget.connected ||
          !widget.allowed ||
          !widget.available ||
          widget.client == null) {
        return;
      }
      final pasted = widget.client!.send({
        't': 'hotkey',
        'keys': ['ctrl', 'v'],
      });
      if (pasted) {
        _showStatus('Pasted ${text.runes.length} chars on PC.');
      } else {
        _showStatus(friendlyErrorFor('', code: 'closed').message);
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _copyFromPc() async {
    if (!_enabled) return;
    setState(() => _busy = true);
    try {
      final reply = await _awaitReply({'t': 'clipboard_get'});
      if (reply == null) return;
      if (reply['t'] == 'clipboard_data' && reply['s'] is String) {
        final text = reply['s'] as String;
        final truncated = reply['truncated'] == true;
        await _writeLocal(text);
        widget.onSyncedText?.call(text);
        final suffix = truncated ? ' (truncated)' : '';
        _showStatus(
          'Copied ${text.runes.length} chars from PC clipboard$suffix.',
        );
      } else {
        final code = reply['code'] is String ? reply['code'] as String : '';
        final raw = reply['msg'] is String ? reply['msg'] as String : '';
        _showStatus(friendlyErrorFor(raw, code: code).message);
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final hint = !widget.available
        ? "Clipboard isn't available on this PC right now."
        : !widget.allowed
        ? 'Clipboard permission is turned off. Enable clipboard.text for this phone under Devices in PocketDesk on your PC.'
        : 'Paste on PC sets the PC clipboard and presses Ctrl+V only after the PC confirms.';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Divider(),
        const SizedBox(height: PocketDeskSpacing.s16),
        Text('Clipboard', style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: PocketDeskSpacing.s8),
        Row(
          children: [
            Expanded(
              child: FilledButton.icon(
                style: FilledButton.styleFrom(
                  minimumSize: const Size(0, PocketDeskTargets.standard),
                ),
                onPressed: _enabled ? _pasteOnPc : null,
                icon: const Icon(Icons.content_paste, size: 18),
                label: const Text('Paste on PC'),
              ),
            ),
            const SizedBox(width: PocketDeskSpacing.s8),
            Expanded(
              child: OutlinedButton.icon(
                style: OutlinedButton.styleFrom(
                  minimumSize: const Size(0, PocketDeskTargets.standard),
                ),
                onPressed: _enabled ? _copyFromPc : null,
                icon: const Icon(Icons.content_copy, size: 18),
                label: const Text('Copy from PC'),
              ),
            ),
          ],
        ),
        const SizedBox(height: PocketDeskSpacing.s8),
        Text(hint, style: Theme.of(context).textTheme.bodySmall),
        if (widget.onAutoSyncChanged != null) ...[
          const SizedBox(height: PocketDeskSpacing.s8),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Auto sync clipboard'),
            subtitle: const Text(
              'Foreground only · skips sensitive text · never saved or logged',
            ),
            value: widget.autoSync,
            onChanged: widget.onAutoSyncChanged,
          ),
        ],
      ],
    );
  }
}
