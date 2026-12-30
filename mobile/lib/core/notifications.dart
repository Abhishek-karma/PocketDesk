import 'package:flutter/services.dart';

import 'models.dart';

class ConnectionNotificationPayload {
  const ConnectionNotificationPayload({
    required this.title,
    required this.body,
    required this.ongoing,
  });

  final String title;
  final String body;
  final bool ongoing;

  String get key => '$title|$body|$ongoing';
}

/// Maps connection status to a calm, secret-free notification payload.
/// Returns `null` when no connection notification should be displayed.
ConnectionNotificationPayload? connectionNotificationFor(
  LinkStatus status,
  String pcName,
) {
  final name = pcName.trim().isEmpty ? 'your PC' : pcName.trim();
  return switch (status) {
    LinkStatus.connected => ConnectionNotificationPayload(
      title: 'Connected to $name',
      body: 'Tap to return to PocketDesk.',
      ongoing: true,
    ),
    LinkStatus.reconnecting => ConnectionNotificationPayload(
      title: 'Reconnecting to $name…',
      body: 'Waiting for your PC on Wi-Fi.',
      ongoing: true,
    ),
    LinkStatus.error => ConnectionNotificationPayload(
      title: 'Disconnected from $name',
      body: 'Tap to reopen PocketDesk and reconnect.',
      ongoing: false,
    ),
    LinkStatus.booting ||
    LinkStatus.unpaired ||
    LinkStatus.pairing ||
    LinkStatus.connecting => null,
  };
}

/// Lightweight local notification bridge backed by Android NotificationManager.
/// Never carries tokens, pairing codes, typed text, or clipboard contents.
class NotificationService {
  NotificationService({MethodChannel? channel})
    : _channel = channel ?? _defaultChannel;

  static const MethodChannel _defaultChannel = MethodChannel(
    'com.pocketdesk.pocketdesk/notifications',
  );

  final MethodChannel _channel;
  String? _lastConnectionKey;

  Future<bool> requestPermission() async {
    try {
      final granted = await _channel.invokeMethod<bool>('requestPermission');
      return granted ?? false;
    } on MissingPluginException {
      return false;
    } on PlatformException {
      return false;
    }
  }

  Future<void> syncConnection({
    required bool enabled,
    required LinkStatus status,
    required String pcName,
  }) async {
    if (!enabled) {
      await clearConnection();
      return;
    }
    final payload = connectionNotificationFor(status, pcName);
    if (payload == null) {
      await clearConnection();
      return;
    }
    if (_lastConnectionKey == payload.key) return;
    _lastConnectionKey = payload.key;
    try {
      await _channel.invokeMethod<bool>('showConnection', {
        'title': payload.title,
        'body': payload.body,
        'ongoing': payload.ongoing,
      });
    } on MissingPluginException {
      // No-op in headless widget tests / non-Android hosts.
    } on PlatformException {
      // Ignore denied notification errors silently.
    }
  }

  Future<void> clearConnection() async {
    if (_lastConnectionKey == null) return;
    _lastConnectionKey = null;
    try {
      await _channel.invokeMethod<bool>('clearConnection');
    } on MissingPluginException {
      // No-op off Android.
    } on PlatformException {
      // Ignore.
    }
  }

  Future<bool> showUpdate({
    required String version,
    required String releaseUrl,
  }) async {
    final cleanVersion = version.trim();
    if (cleanVersion.isEmpty) return false;
    try {
      final shown = await _channel.invokeMethod<bool>('showUpdate', {
        'title': 'PocketDesk $cleanVersion available',
        'body': 'Tap to open GitHub Releases.',
        'url': releaseUrl,
      });
      return shown ?? false;
    } on MissingPluginException {
      return false;
    } on PlatformException {
      return false;
    }
  }

  Future<void> clearAll() async {
    _lastConnectionKey = null;
    try {
      await _channel.invokeMethod<bool>('clearAll');
    } on MissingPluginException {
      // No-op off Android.
    } on PlatformException {
      // Ignore.
    }
  }
}
