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

typedef PairingCall = Future<PairingResult> Function({
  required ServerEndpoint endpoint,
  required String code,
  required String device,
  required String deviceKey,
});

class PairingService {
  static const Duration _connectLimit = Duration(seconds: 8);
  static const Duration _replyLimit = Duration(seconds: 8);

  /// Errors that mean the PC does not speak v2 `pair_request`, so the client
  /// should fall back to the universal v1/v2 `POST /pair` route.
  static const Set<String> _legacyFallbackCodes = {
    'unknown_type',
    'unsupported',
    'closed',
    'no_challenge',
  };

  /// Pair using the best route for the source of the code.
  ///
  /// A QR code is always the v1 process-wide code, so `/pair` is tried first:
  /// it works on old v1 servers, older v2 servers, and the current server
  /// (which adds key-pairing fields so the session still upgrades to v2).
  /// Manual codes may come from the tray's v2 flow code, so v2 is tried first
  /// and older v1 servers fall back to `/pair`.
  static Future<PairingResult> pairWithFallback({
    required ServerEndpoint endpoint,
    required String code,
    required String device,
    required String deviceKey,
    required bool fromQr,
    PairingCall? pairV2Call,
    PairingCall? legacyCall,
  }) async {
    final v2 =
        pairV2Call ??
        ({
          required ServerEndpoint endpoint,
          required String code,
          required String device,
          required String deviceKey,
        }) => pairV2(
          endpoint: endpoint,
          code: code,
          device: device,
          deviceKey: deviceKey,
        );
    final legacy =
        legacyCall ??
        ({
          required ServerEndpoint endpoint,
          required String code,
          required String device,
          required String deviceKey,
        }) => pair(
          endpoint: endpoint,
          code: code,
          device: device,
          publicKey: deviceKey,
        );

    if (fromQr) {
      try {
        return _normalizeLegacy(
          await legacy(
            endpoint: endpoint,
            code: code,
            device: device,
            deviceKey: deviceKey,
          ),
        );
      } on PairingException catch (error) {
        if (error.code == 'unknown_type' ||
            error.code == 'unsupported' ||
            error.code == 'closed' ||
            error.code == 'bad_response') {
          return v2(
            endpoint: endpoint,
            code: code,
            device: device,
            deviceKey: deviceKey,
          );
        }
        rethrow;
      }
    }

    try {
      return await v2(
        endpoint: endpoint,
        code: code,
        device: device,
        deviceKey: deviceKey,
      );
    } on PairingException catch (error) {
      if (_legacyFallbackCodes.contains(error.code)) {
        return _normalizeLegacy(
          await legacy(
            endpoint: endpoint,
            code: code,
            device: device,
            deviceKey: deviceKey,
          ),
        );
      }
      rethrow;
    }
  }

  /// When `/pair` returned v2 key-pairing fields, keep the session key-based
  /// and do not retain the legacy bearer token in secure storage. Old v1
  /// servers only return a token; that token is kept for v1 auth.
  static PairingResult _normalizeLegacy(PairingResult result) {
    if (result.deviceId.isEmpty || result.serverIdentityFingerprint.isEmpty) {
      return result;
    }
    return PairingResult(
      token: '',
      deviceId: result.deviceId,
      serverIdentityFingerprint: result.serverIdentityFingerprint,
      relayUrl: result.relayUrl,
      routeId: result.routeId,
      trust: result.trust.isEmpty ? 'trusted_attended' : result.trust,
      permissions: result.permissions,
    );
  }

  /// Pair over the end-to-end v2 WebSocket with `pair_request`/`pair_ok`.
  ///
  /// The phone sends its device public key once and stores no bearer token.
  static Future<PairingResult> pairV2({
    required ServerEndpoint endpoint,
    required String code,
    required String device,
    required String deviceKey,
    bool remember = true,
    Duration challengeTimeout = const Duration(seconds: 3),
  }) async {
    final client = pinnedHttpClient(endpoint.fingerprint);
    WebSocket? socket;
    var connected = false;
    var waitingForChallenge = true;
    var finished = false;
    try {
      socket = await WebSocket.connect(
        endpoint.wsUri.toString(),
        customClient: client,
      ).timeout(_connectLimit);
      connected = true;
      final challengeCompleter = Completer<Map<String, dynamic>>();
      final replyCompleter = Completer<Map<String, dynamic>>();
      // A timeout or early close must not surface as an unhandled async error
      // on the completer that is no longer being awaited.
      challengeCompleter.future.ignore();
      replyCompleter.future.ignore();
      socket.listen(
        (data) {
          if (finished || data is! String) return;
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
          if (finished) return;
          const error = PairingException('unreachable', 'PC not reachable');
          if (!challengeCompleter.isCompleted) {
            challengeCompleter.completeError(error);
          }
          if (!replyCompleter.isCompleted) replyCompleter.completeError(error);
        },
        onDone: () {
          if (finished) return;
          const error = PairingException('closed', 'PC closed the connection');
          if (!challengeCompleter.isCompleted) {
            challengeCompleter.completeError(error);
          }
          if (!replyCompleter.isCompleted) replyCompleter.completeError(error);
        },
      );
      final challenge = await challengeCompleter.future.timeout(
        challengeTimeout,
      );
      waitingForChallenge = false;
      final methods = challenge['methods'];
      if (challenge['v'] != 2 ||
          (methods is List && !methods.contains('device_key'))) {
        throw const PairingException(
          'unsupported',
          'PC does not support v2 device pairing',
        );
      }
      final challengeIdentity = challenge['identity'] is String
          ? challenge['identity'] as String
          : '';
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
      final reply = await replyCompleter.future.timeout(_replyLimit);
      if (reply['t'] == 'error') {
        throw PairingException(
          reply['code'] is String ? reply['code'] as String : 'pairing_failed',
          reply['msg'] is String ? reply['msg'] as String : 'Pairing failed',
        );
      }
      if (reply['t'] != 'pair_ok') {
        throw const PairingException(
          'bad_response',
          'Invalid pairing response',
        );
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
      if (!connected) {
        throw const PairingException('timeout', 'PC did not respond');
      }
      if (waitingForChallenge) {
        throw const PairingException(
          'no_challenge',
          'PC does not support v2 device pairing',
        );
      }
      throw const PairingException('timeout', 'PC did not respond');
    } on HandshakeException {
      throw const PairingException(
        'tls',
        'Certificate fingerprint mismatch. Re-scan the QR code.',
      );
    } on WebSocketException {
      throw const PairingException(
        'unsupported',
        'PC does not support v2 device pairing',
      );
    } on SocketException {
      throw const PairingException('unreachable', 'PC not reachable');
    } on FormatException {
      throw const PairingException('bad_response', 'Invalid pairing response');
    } finally {
      finished = true;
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
      final request = await client
          .postUrl(endpoint.baseUri.replace(path: '/pair'))
          .timeout(_connectLimit);
      request.headers.contentType = ContentType.json;
      final body = <String, dynamic>{'code': code, 'device': device};
      if (publicKey != null) body['public_key'] = publicKey;
      request.write(jsonEncode(body));
      final response = await request.close().timeout(_replyLimit);
      final responseBody = await response
          .transform(utf8.decoder)
          .join()
          .timeout(_replyLimit);
      final payload = responseBody.isEmpty ? null : jsonDecode(responseBody);
      if (response.statusCode != 200) {
        final map = payload is Map<String, dynamic> ? payload : null;
        throw PairingException(
          map?['code'] as String? ?? 'pairing_failed',
          map?['msg'] as String? ?? 'Pairing failed',
        );
      }
      if (payload is! Map<String, dynamic>) {
        throw const PairingException(
          'bad_response',
          'Invalid pairing response',
        );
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
