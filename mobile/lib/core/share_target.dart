import 'dart:async';
import 'dart:io';

import 'package:flutter/services.dart';

const String shareChannelName = 'com.pocketdesk.pocketdesk/share';
const int maxSharedFileBytes = 2 * 1024 * 1024 * 1024;

class SharedFileItem {
  const SharedFileItem({
    required this.path,
    required this.name,
    required this.size,
  });

  final String path;
  final String name;
  final int size;
}

/// Validates and parses shared-file metadata received from Android.
List<SharedFileItem> parseSharedFileItems(dynamic raw) {
  if (raw is! List) return const [];
  final items = <SharedFileItem>[];
  for (final entry in raw) {
    if (entry is! Map) continue;
    final path = entry['path'];
    final name = entry['name'];
    final size = entry['size'];
    if (path is! String || path.trim().isEmpty) continue;
    if (name is! String || name.trim().isEmpty) continue;
    if (size is! int || size < 0 || size > maxSharedFileBytes) continue;
    items.add(SharedFileItem(path: path, name: name.trim(), size: size));
  }
  return List<SharedFileItem>.unmodifiable(items);
}

class ShareTargetService {
  ShareTargetService({MethodChannel? channel})
    : _channel = channel ?? const MethodChannel(shareChannelName) {
    if (Platform.isAndroid) {
      _channel.setMethodCallHandler(_handleCall);
    }
  }

  final MethodChannel _channel;
  final StreamController<List<SharedFileItem>> _incoming =
      StreamController<List<SharedFileItem>>.broadcast();

  Stream<List<SharedFileItem>> get incoming => _incoming.stream;

  Future<dynamic> _handleCall(MethodCall call) async {
    if (call.method == 'onSharedFiles') {
      final items = parseSharedFileItems(call.arguments);
      if (items.isNotEmpty) _incoming.add(items);
    }
    return null;
  }

  Future<List<SharedFileItem>> consumePending() async {
    if (!Platform.isAndroid) return const [];
    try {
      final raw = await _channel.invokeMethod<dynamic>('consumePendingFiles');
      return parseSharedFileItems(raw);
    } on MissingPluginException {
      return const [];
    } on PlatformException {
      return const [];
    }
  }

  Future<void> cleanup(String path) async {
    if (!Platform.isAndroid) return;
    try {
      await _channel.invokeMethod<bool>('cleanupSharedFile', {'path': path});
    } on MissingPluginException {
      // Ignore on unsupported hosts/tests.
    } on PlatformException {
      // Ignore cleanup failures; OS reclaims app cache.
    }
  }

  Future<void> dispose() async {
    if (Platform.isAndroid) {
      _channel.setMethodCallHandler(null);
    }
    await _incoming.close();
  }
}
