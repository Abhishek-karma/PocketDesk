import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'models.dart';
import 'pinning.dart';
import 'protocol.dart';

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
    this.trust = '',
    this.permissions = const [],
  });

  final String token;
  final String deviceId;
  final String serverIdentityFingerprint;
  final String relayUrl;
  final String routeId;
  final String trust;
  final List<String> permissions;
}

class PairingService {
  /// Pair over the end-to-end v2 WebSocket with `pair_request`/`pair_ok`.
  ///
  /// The phone sends its device public key once and stores no bearer token.
  static Future<PairingResult> pairV2({
    required ServerEndpoint endpoint,
    required String code,
    required String device,
    required String deviceKey,
    bool remember = true,
  }) async {
    final client = pinnedHttpClient(endpoint.fingerprint);
    WebSocket? socket;
    try {
      const limit = Duration(seconds: 8);
      socket = await WebSocket.connect(
        endpoint.wsUri.toString(),
        customClient: client,
      ).timeout(limit);
      final challengeCompleter = Completer<Map<String, dynamic>>();
      final replyCompleter = Completer<Map<String, dynamic>>();
      socket.listen(
        (data) {
          if (data is! String) return;
          final message = parseJsonObject(data);
          if (message == null) return;
          final type = message['t'];
          if (type == 'challenge' && !challengeCompleter.isCompleted) {
            challengeCompleter.complete(message);
          } else if ((type == 'pair_ok' || type == 'error') &&
              !replyCompleter.isCompleted) {
            replyCompleter.complete(message);
          }
        },
        onError: (_) {
          const error = PairingException('unreachable', 'PC not reachable');
          if (!challengeCompleter.isCompleted) {
            challengeCompleter.completeError(error);
          }
          if (!replyCompleter.isCompleted) replyCompleter.completeError(error);
        },
        onDone: () {
          const error = PairingException('closed', 'PC closed the connection');
          if (!challengeCompleter.isCompleted) {
            challengeCompleter.completeError(error);
          }
          if (!replyCompleter.isCompleted) replyCompleter.completeError(error);
        },
      );
      final challenge = await challengeCompleter.future.timeout(limit);
      final methods = challenge['methods'];
      if (challenge['v'] != 2 ||
          (methods is List && !methods.contains('device_key'))) {
        throw const PairingException(
          'unsupported',
          'PC does not support v2 device pairing',
        );
      }
      final challengeIdentity =
          challenge['identity'] is String ? challenge['identity'] as String : '';
      socket.add(
        jsonEncode({
          't': 'pair_request',
          'code': code,
          'device': device,
          'device_key': deviceKey,
          'alg': 'ed25519',
          'remember': remember,
        }),
      );
      final reply = await replyCompleter.future.timeout(limit);
      if (reply['t'] == 'error') {
        throw PairingException(
          reply['code'] is String ? reply['code'] as String : 'pairing_failed',
          reply['msg'] is String ? reply['msg'] as String : 'Pairing failed',
        );
      }
      if (reply['t'] != 'pair_ok') {
        throw const PairingException('bad_response', 'Invalid pairing response');
      }
      final deviceId = reply['device_id'];
      final serverIdentity = reply['server_identity'];
      if (deviceId is! String || deviceId.isEmpty) {
        throw const PairingException('bad_response', 'Missing device id');
      }
      if (serverIdentity is! String || serverIdentity.isEmpty) {
        throw const PairingException('bad_response', 'Missing server identity');
      }
      if (challengeIdentity.isNotEmpty &&
          challengeIdentity.toLowerCase() != serverIdentity.toLowerCase()) {
        throw const PairingException(
          'identity',
          'Server identity does not match the challenge',
        );
      }
      final permissions = reply['permissions'] is List
          ? (reply['permissions'] as List).whereType<String>().toList()
          : <String>[];
      return PairingResult(
        token: '',
        deviceId: deviceId,
        serverIdentityFingerprint: serverIdentity,
        trust: reply['trust'] is String ? reply['trust'] as String : '',
        permissions: permissions,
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
      await socket?.close();
      client.close(force: true);
    }
  }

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
