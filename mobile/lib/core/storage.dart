import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'models.dart';

class SecureStore {
  SecureStore({FlutterSecureStorage? storage})
      : _storage = storage ?? const FlutterSecureStorage();

  static const _credentialsKey = 'pocketdesk.credentials';
  final FlutterSecureStorage _storage;

  Future<DeviceCredentials?> loadCredentials() async {
    try {
      final raw = await _storage.read(key: _credentialsKey);
      return DeviceCredentials.fromJsonString(raw);
    } on Exception {
      return null;
    }
  }

  Future<void> saveCredentials(DeviceCredentials credentials) async {
    await _storage.write(
      key: _credentialsKey,
      value: jsonEncode(credentials.toJson()),
    );
  }

  Future<void> clearCredentials() async {
    await _storage.delete(key: _credentialsKey);
  }
}
