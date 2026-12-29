import 'dart:convert';

import 'package:cryptography/cryptography.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

class DeviceKeyService {
  DeviceKeyService({FlutterSecureStorage? storage})
      : _storage = storage ?? const FlutterSecureStorage();

  static const _privateKeyKey = 'pocketdesk.device_private_key';
  final FlutterSecureStorage _storage;
  SimpleKeyPair? _keyPair;
  Future<SimpleKeyPair>? _loading;

  Future<SimpleKeyPair> _loadOrCreate() {
    if (_keyPair != null) return Future.value(_keyPair!);
    return _loading ??= _loadOrCreateOnce().whenComplete(() {
      _loading = null;
    });
  }

  Future<SimpleKeyPair> _loadOrCreateOnce() async {
    final raw = await _storage.read(key: _privateKeyKey);
    if (raw != null && raw.isNotEmpty) {
      final bytes = base64Decode(raw);
      if (bytes.length == 32) {
        _keyPair = await Ed25519().newKeyPairFromSeed(bytes);
        return _keyPair!;
      }
      throw const FormatException('Stored device key has invalid length');
    }
    final pair = await Ed25519().newKeyPair();
    final seed = await pair.extractPrivateKeyBytes();
    await _storage.write(key: _privateKeyKey, value: base64Encode(seed));
    _keyPair = pair;
    return pair;
  }

  Future<String> publicKeyBase64() async {
    final pair = await _loadOrCreate();
    final pub = await pair.extractPublicKey();
    return base64Encode(pub.bytes);
  }

  Future<String> signBase64(String message) async {
    final pair = await _loadOrCreate();
    final signature = await Ed25519().sign(
      utf8.encode(message),
      keyPair: pair,
    );
    return base64Encode(signature.bytes);
  }
}