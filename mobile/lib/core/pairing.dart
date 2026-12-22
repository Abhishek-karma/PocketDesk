import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'models.dart';
import 'pinning.dart';

class PairingException implements Exception {
  const PairingException(this.code, this.message);

  final String code;
  final String message;

  @override
  String toString() => message;
}

class PairingResult {
  const PairingResult({
    required this.token,
    required this.deviceId,
    this.serverIdentityFingerprint = '',
    this.relayUrl = '',
    this.routeId = '',
  });

  final String token;
  final String deviceId;
  final String serverIdentityFingerprint;
  final String relayUrl;
  final String routeId;
}

class PairingService {
  static Future<PairingResult> pair({
    required ServerEndpoint endpoint,
    required String code,
    required String device,
    String? publicKey,
  }) async {
    final client = pinnedHttpClient(endpoint.fingerprint);
    try {
      const limit = Duration(seconds: 8);
      final request = await client
          .postUrl(endpoint.baseUri.replace(path: '/pair'))
          .timeout(limit);
      request.headers.contentType = ContentType.json;
      final body = <String, dynamic>{'code': code, 'device': device};
      if (publicKey != null) body['public_key'] = publicKey;
      request.write(jsonEncode(body));
      final response = await request.close().timeout(limit);
      final responseBody =
          await response.transform(utf8.decoder).join().timeout(limit);
      final payload = responseBody.isEmpty ? null : jsonDecode(responseBody);
      if (response.statusCode != 200) {
        final map = payload is Map<String, dynamic> ? payload : null;
        throw PairingException(
          map?['code'] as String? ?? 'pairing_failed',
          map?['msg'] as String? ?? 'Pairing failed',
        );
      }
      if (payload is! Map<String, dynamic>) {
        throw const PairingException('bad_response', 'Invalid pairing response');
      }
      final token = payload['token'];
      if (token is! String || token.isEmpty) {
        throw const PairingException('bad_response', 'Missing device token');
      }
      final deviceId = payload['device_id'] is String
          ? payload['device_id'] as String
          : '';
      final serverIdentityFingerprint = payload['fingerprint'] is String
          ? payload['fingerprint'] as String
          : '';
      final relayUrl = payload['relay_url'] is String
          ? payload['relay_url'] as String
          : '';
      final routeId = payload['route_id'] is String
          ? payload['route_id'] as String
          : '';
      return PairingResult(
        token: token,
        deviceId: deviceId,
        serverIdentityFingerprint: serverIdentityFingerprint,
        relayUrl: relayUrl,
        routeId: routeId,
      );
    } on TimeoutException {
      throw const PairingException('timeout', 'PC did not respond');
    } on HandshakeException {
      throw const PairingException(
        'tls',
        'Certificate fingerprint mismatch. Re-scan the QR code.',
      );
    } on SocketException {
      throw const PairingException('unreachable', 'PC not reachable');
    } on FormatException {
      throw const PairingException('bad_response', 'Invalid pairing response');
    } finally {
      client.close(force: true);
    }
  }
}
