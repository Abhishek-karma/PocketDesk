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

class PairingService {
  static Future<String> pair({
    required ServerEndpoint endpoint,
    required String code,
    required String device,
  }) async {
    final client = pinnedHttpClient(endpoint.fingerprint);
    try {
      const limit = Duration(seconds: 8);
      final request = await client
          .postUrl(endpoint.baseUri.replace(path: '/pair'))
          .timeout(limit);
      request.headers.contentType = ContentType.json;
      request.write(jsonEncode({'code': code, 'device': device}));
      final response = await request.close().timeout(limit);
      final body =
          await response.transform(utf8.decoder).join().timeout(limit);
      final payload = body.isEmpty ? null : jsonDecode(body);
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
      return token;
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
