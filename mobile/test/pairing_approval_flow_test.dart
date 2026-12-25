import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/core/pairing.dart';
import 'package:pocketdesk/core/pinning.dart';

String _fixture(String name) =>
    '${Directory.current.path}${Platform.pathSeparator}test'
    '${Platform.pathSeparator}fixtures${Platform.pathSeparator}$name';

String _pemFingerprint(String pem) {
  final body = pem
      .split(RegExp(r'\r?\n'))
      .where((line) => !line.startsWith('-----'))
      .join()
      .trim();
  return CertificatePin.fingerprint(base64Decode(body));
}

Future<HttpServer> _tlsServer(
  Future<void> Function(WebSocket ws) onSocket,
) async {
  final certPath = _fixture('test_cert.pem');
  final context = SecurityContext()
    ..useCertificateChain(certPath)
    ..usePrivateKey(_fixture('test_key.pem'));
  final server = await HttpServer.bindSecure(
    InternetAddress.loopbackIPv4,
    0,
    context,
  );
  server.listen((request) async {
    if (request.uri.path != '/ws') {
      request.response.statusCode = HttpStatus.ok;
      await request.response.close();
      return;
    }
    final ws = await WebSocketTransformer.upgrade(request);
    unawaited(onSocket(ws));
  });
  return server;
}

void main() {
  test('pairV2 sends pair_request and stores no bearer token', () async {
    final certPem = File(_fixture('test_cert.pem')).readAsStringSync();
    final fingerprint = _pemFingerprint(certPem);
    final received = Completer<Map<String, dynamic>>();
    final server = await _tlsServer((ws) async {
      ws.add(
        jsonEncode({
          't': 'challenge',
          'v': 2,
          'nonce': 'nonce-1',
          'server': 'TEST-PC',
          'identity': 'a' * 64,
          'methods': ['device_key'],
        }),
      );
      await for (final data in ws) {
        if (data is! String) continue;
        final message = jsonDecode(data) as Map<String, dynamic>;
        if (message['t'] == 'pair_request') {
          received.complete(message);
          ws.add(
            jsonEncode({
              't': 'pair_ok',
              'device_id': 'dev-1',
              'server_identity': 'a' * 64,
              'trust': 'trusted_attended',
              'permissions': [
                'input.pointer',
                'input.keyboard',
                'screen.view',
                'files.upload',
              ],
            }),
          );
        }
      }
    });
    try {
      final result = await PairingService.pairV2(
        endpoint: ServerEndpoint(
          host: '127.0.0.1',
          port: server.port,
          fingerprint: fingerprint,
        ),
        code: '123456',
        device: 'Pixel 8',
        deviceKey: 'device-public-key',
      );
      final request = await received.future.timeout(const Duration(seconds: 5));
      expect(request['code'], '123456');
      expect(request['device'], 'Pixel 8');
      expect(request['device_key'], 'device-public-key');
      expect(request['alg'], 'ed25519');
      expect(result.token, isEmpty);
      expect(result.deviceId, 'dev-1');
      expect(result.serverIdentityFingerprint, 'a' * 64);
      expect(result.trust, 'trusted_attended');
      expect(result.permissions, contains('input.pointer'));
    } finally {
      await server.close(force: true);
    }
  });

  test(
    'pairV2 reports no_challenge when a v1 server sends no challenge',
    () async {
      final certPem = File(_fixture('test_cert.pem')).readAsStringSync();
      final fingerprint = _pemFingerprint(certPem);
      final server = await _tlsServer((ws) async {
        await ws.drain<void>();
      });
      try {
        await expectLater(
          PairingService.pairV2(
            endpoint: ServerEndpoint(
              host: '127.0.0.1',
              port: server.port,
              fingerprint: fingerprint,
            ),
            code: '123456',
            device: 'Pixel 8',
            deviceKey: 'device-public-key',
            challengeTimeout: const Duration(milliseconds: 200),
          ),
          throwsA(
            isA<PairingException>().having(
              (error) => error.code,
              'code',
              'no_challenge',
            ),
          ),
        );
      } finally {
        await server.close(force: true);
      }
    },
  );

  group('pairWithFallback', () {
    final endpoint = ServerEndpoint(
      host: '127.0.0.1',
      port: 8765,
      fingerprint: 'a' * 64,
    );

    test(
      'QR pairing uses /pair first and keeps a key-based v2 session',
      () async {
        var v2Calls = 0;
        var legacyCalls = 0;
        final result = await PairingService.pairWithFallback(
          endpoint: endpoint,
          code: '123456',
          device: 'Pixel 8',
          deviceKey: 'device-public-key',
          fromQr: true,
          legacyCall:
              ({
                required endpoint,
                required code,
                required device,
                required deviceKey,
              }) async {
                legacyCalls += 1;
                return PairingResult(
                  token: 'legacy-token',
                  deviceId: 'dev-1',
                  serverIdentityFingerprint: 'b' * 64,
                );
              },
          pairV2Call:
              ({
                required endpoint,
                required code,
                required device,
                required deviceKey,
              }) async {
                v2Calls += 1;
                return const PairingResult(token: '', deviceId: 'unused');
              },
        );
        expect(legacyCalls, 1);
        expect(v2Calls, 0);
        expect(result.token, isEmpty);
        expect(result.deviceId, 'dev-1');
        expect(result.serverIdentityFingerprint, 'b' * 64);
        expect(result.trust, 'trusted_attended');
      },
    );

    test('QR pairing keeps the token from an old v1 server', () async {
      final result = await PairingService.pairWithFallback(
        endpoint: endpoint,
        code: '123456',
        device: 'Pixel 8',
        deviceKey: 'device-public-key',
        fromQr: true,
        legacyCall: ({
          required endpoint,
          required code,
          required device,
          required deviceKey,
        }) async => const PairingResult(token: 'v1-token', deviceId: ''),
        pairV2Call: ({
          required endpoint,
          required code,
          required device,
          required deviceKey,
        }) async => throw StateError('v2 should not be called'),
      );
      expect(result.token, 'v1-token');
      expect(result.deviceId, isEmpty);
    });

    test('QR pairing surfaces a bad code without trying v2', () async {
      var v2Calls = 0;
      await expectLater(
        PairingService.pairWithFallback(
          endpoint: endpoint,
          code: '000000',
          device: 'Pixel 8',
          deviceKey: 'device-public-key',
          fromQr: true,
          legacyCall:
              ({
                required endpoint,
                required code,
                required device,
                required deviceKey,
              }) async => throw const PairingException(
                'auth_failed',
                'wrong pairing code',
              ),
          pairV2Call:
              ({
                required endpoint,
                required code,
                required device,
                required deviceKey,
              }) async {
                v2Calls += 1;
                return const PairingResult(token: '', deviceId: 'unused');
              },
        ),
        throwsA(
          isA<PairingException>().having(
            (error) => error.code,
            'code',
            'auth_failed',
          ),
        ),
      );
      expect(v2Calls, 0);
    });

    test(
      'manual pairing tries v2 first and succeeds with a flow code',
      () async {
        var legacyCalls = 0;
        final result = await PairingService.pairWithFallback(
          endpoint: endpoint,
          code: '123456',
          device: 'Pixel 8',
          deviceKey: 'device-public-key',
          fromQr: false,
          pairV2Call:
              ({
                required endpoint,
                required code,
                required device,
                required deviceKey,
              }) async => const PairingResult(
                token: '',
                deviceId: 'dev-2',
                serverIdentityFingerprint: 'server-fp',
                trust: 'trusted_attended',
              ),
          legacyCall:
              ({
                required endpoint,
                required code,
                required device,
                required deviceKey,
              }) async {
                legacyCalls += 1;
                return const PairingResult(token: 'unused', deviceId: '');
              },
        );
        expect(legacyCalls, 0);
        expect(result.deviceId, 'dev-2');
        expect(result.token, isEmpty);
      },
    );

    test('manual pairing falls back to /pair for an old v1 server', () async {
      for (final errorCode in ['no_challenge', 'closed', 'unsupported']) {
        var legacyCalls = 0;
        final result = await PairingService.pairWithFallback(
          endpoint: endpoint,
          code: '123456',
          device: 'Pixel 8',
          deviceKey: 'device-public-key',
          fromQr: false,
          pairV2Call: ({
            required endpoint,
            required code,
            required device,
            required deviceKey,
          }) async => throw PairingException(errorCode, 'v2 unavailable'),
          legacyCall:
              ({
                required endpoint,
                required code,
                required device,
                required deviceKey,
              }) async {
                legacyCalls += 1;
                return const PairingResult(token: 'v1-token', deviceId: '');
              },
        );
        expect(legacyCalls, 1, reason: errorCode);
        expect(result.token, 'v1-token', reason: errorCode);
      }
    });

    test('manual pairing does not retry a wrong code on /pair', () async {
      var legacyCalls = 0;
      await expectLater(
        PairingService.pairWithFallback(
          endpoint: endpoint,
          code: '000000',
          device: 'Pixel 8',
          deviceKey: 'device-public-key',
          fromQr: false,
          pairV2Call:
              ({
                required endpoint,
                required code,
                required device,
                required deviceKey,
              }) async => throw const PairingException(
                'auth_failed',
                'wrong pairing code',
              ),
          legacyCall:
              ({
                required endpoint,
                required code,
                required device,
                required deviceKey,
              }) async {
                legacyCalls += 1;
                return const PairingResult(token: 'unused', deviceId: '');
              },
        ),
        throwsA(
          isA<PairingException>().having(
            (error) => error.code,
            'code',
            'auth_failed',
          ),
        ),
      );
      expect(legacyCalls, 0);
    });

    test('manual pairing does not retry /pair after a v2 timeout', () async {
      var legacyCalls = 0;
      await expectLater(
        PairingService.pairWithFallback(
          endpoint: endpoint,
          code: '123456',
          device: 'Pixel 8',
          deviceKey: 'device-public-key',
          fromQr: false,
          pairV2Call:
              ({
                required endpoint,
                required code,
                required device,
                required deviceKey,
              }) async =>
                  throw const PairingException('timeout', 'PC did not respond'),
          legacyCall:
              ({
                required endpoint,
                required code,
                required device,
                required deviceKey,
              }) async {
                legacyCalls += 1;
                return const PairingResult(token: 'unused', deviceId: '');
              },
        ),
        throwsA(
          isA<PairingException>().having(
            (error) => error.code,
            'code',
            'timeout',
          ),
        ),
      );
      expect(legacyCalls, 0);
    });
  });
}
