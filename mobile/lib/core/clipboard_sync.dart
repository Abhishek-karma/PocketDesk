import 'dart:convert';

import 'package:crypto/crypto.dart';
import 'package:flutter/services.dart';

const int maxClipboardChars = 16384;
const int maxClipboardUtf8Bytes = 49152;

const MethodChannel _clipboardChannel = MethodChannel(
  'com.pocketdesk.pocketdesk/clipboard',
);

/// Result of reading the phone clipboard safely (never logged or stored).
class ClipboardReadResult {
  const ClipboardReadResult({this.text, this.sensitive = false});

  final String? text;
  final bool sensitive;
}

typedef ClipboardSafeReader = Future<ClipboardReadResult> Function();
typedef ClipboardTextWriter = Future<void> Function(String text);
typedef ClipboardSender = bool Function(Map<String, dynamic> message);

/// Validates text before sending `clipboard_set`; never echoes contents.
String? validateOutgoingClipboardText(String text) {
  if (text.length > maxClipboardChars) {
    return 'Clipboard text is too long (max $maxClipboardChars characters).';
  }
  for (final unit in text.codeUnits) {
    if (unit >= 0xD800 && unit <= 0xDFFF) {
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

/// Reads clipboard text via the Android sensitivity-aware channel.
/// Falls back to Flutter's Clipboard only when the platform channel is absent.
Future<ClipboardReadResult> readPhoneClipboardSafely() async {
  try {
    final raw = await _clipboardChannel.invokeMapMethod<String, dynamic>(
      'readText',
    );
    if (raw == null) return const ClipboardReadResult();
    if (raw['sensitive'] == true) {
      return const ClipboardReadResult(sensitive: true);
    }
    final text = raw['text'];
    return ClipboardReadResult(text: text is String ? text : null);
  } on MissingPluginException {
    final data = await Clipboard.getData(Clipboard.kTextPlain);
    return ClipboardReadResult(text: data?.text);
  } on PlatformException {
    return const ClipboardReadResult();
  }
}

Future<void> writePhoneClipboard(String text) async {
  await Clipboard.setData(ClipboardData(text: text));
}

String _sha256Hex(String text) => sha256.convert(utf8.encode(text)).toString();

enum ClipboardSyncOutcome {
  sent,
  appliedRemote,
  skippedDisabled,
  skippedSensitive,
  skippedInvalid,
  skippedDuplicate,
  skippedEmpty,
  sendFailed,
}

/// Coordinates opt-in foreground-only clipboard sync with SHA-256 loop guards.
///
/// Stores only a single in-memory SHA-256 hash — never plaintext, never saved
/// to disk, and cleared when disabled, disconnected, or permission is revoked.
class ClipboardSyncController {
  ClipboardSyncController({
    ClipboardSafeReader? reader,
    ClipboardTextWriter? writer,
  }) : _reader = reader ?? readPhoneClipboardSafely,
       _writer = writer ?? writePhoneClipboard;

  final ClipboardSafeReader _reader;
  final ClipboardTextWriter _writer;

  String? _lastSyncedHash;
  bool _watching = false;

  bool get isWatching => _watching;

  void noteSyncedText(String text) {
    _lastSyncedHash = _sha256Hex(text);
  }

  void clear({ClipboardSender? send}) {
    if (_watching && send != null) {
      send({'t': 'clipboard_watch', 'enabled': false});
    }
    _watching = false;
    _lastSyncedHash = null;
  }

  void updateWatch({
    required bool foreground,
    required bool enabled,
    required bool connected,
    required bool allowed,
    required ClipboardSender send,
  }) {
    final shouldWatch = foreground && enabled && connected && allowed;
    if (shouldWatch == _watching) {
      if (!shouldWatch && !enabled) _lastSyncedHash = null;
      return;
    }
    if (shouldWatch) {
      if (send({'t': 'clipboard_watch', 'enabled': true})) {
        _watching = true;
      }
    } else {
      send({'t': 'clipboard_watch', 'enabled': false});
      _watching = false;
      if (!enabled || !connected || !allowed) {
        _lastSyncedHash = null;
      }
    }
  }

  Future<ClipboardSyncOutcome> handleRemoteChanged(
    String text, {
    required bool foreground,
    required bool enabled,
    required bool allowed,
  }) async {
    if (!foreground || !enabled || !allowed) {
      return ClipboardSyncOutcome.skippedDisabled;
    }
    if (text.isEmpty) {
      return ClipboardSyncOutcome.skippedEmpty;
    }
    if (validateOutgoingClipboardText(text) != null) {
      return ClipboardSyncOutcome.skippedInvalid;
    }
    final hash = _sha256Hex(text);
    if (hash == _lastSyncedHash) {
      return ClipboardSyncOutcome.skippedDuplicate;
    }
    final previous = _lastSyncedHash;
    _lastSyncedHash = hash;
    try {
      await _writer(text);
    } catch (_) {
      _lastSyncedHash = previous;
      return ClipboardSyncOutcome.sendFailed;
    }
    return ClipboardSyncOutcome.appliedRemote;
  }

  Future<ClipboardSyncOutcome> checkPhoneOnResume({
    required bool foreground,
    required bool enabled,
    required bool connected,
    required bool allowed,
    required ClipboardSender send,
  }) async {
    if (!foreground || !enabled || !connected || !allowed) {
      return ClipboardSyncOutcome.skippedDisabled;
    }
    final ClipboardReadResult result;
    try {
      result = await _reader();
    } catch (_) {
      return ClipboardSyncOutcome.sendFailed;
    }
    if (result.sensitive) {
      return ClipboardSyncOutcome.skippedSensitive;
    }
    final text = result.text;
    if (text == null || text.isEmpty) {
      return ClipboardSyncOutcome.skippedEmpty;
    }
    if (validateOutgoingClipboardText(text) != null) {
      return ClipboardSyncOutcome.skippedInvalid;
    }
    final hash = _sha256Hex(text);
    if (hash == _lastSyncedHash) {
      return ClipboardSyncOutcome.skippedDuplicate;
    }
    final previous = _lastSyncedHash;
    _lastSyncedHash = hash;
    if (!send({'t': 'clipboard_set', 's': text})) {
      _lastSyncedHash = previous;
      return ClipboardSyncOutcome.sendFailed;
    }
    return ClipboardSyncOutcome.sent;
  }
}
