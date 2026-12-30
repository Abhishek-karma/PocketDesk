import 'package:flutter/services.dart';

/// Reads the user-facing Android device name without extra dependencies.
class DeviceNameService {
  static const MethodChannel _channel = MethodChannel(
    'com.pocketdesk.pocketdesk/device',
  );

  static const String fallbackName = 'PocketDesk phone';

  static Future<String> getDeviceName() async {
    try {
      final raw = await _channel.invokeMethod<String>('getDeviceName');
      return cleanDeviceName(raw);
    } on MissingPluginException {
      return fallbackName;
    } on PlatformException {
      return fallbackName;
    }
  }

  static String cleanDeviceName(String? raw) {
    if (raw == null) return fallbackName;
    final cleaned = raw
        .replaceAll(RegExp(r'[\x00-\x1f\x7f]'), '')
        .trim();
    if (cleaned.isEmpty) return fallbackName;
    return cleaned.length > 64 ? cleaned.substring(0, 64).trim() : cleaned;
  }

  static Future<bool> openReleaseUrl(String url) async {
    try {
      final ok = await _channel.invokeMethod<bool>(
        'openReleaseUrl',
        {'url': url},
      );
      return ok ?? false;
    } on MissingPluginException {
      return false;
    } on PlatformException {
      return false;
    }
  }
}
