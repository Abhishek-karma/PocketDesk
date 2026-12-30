import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:pocketdesk/core/friendly_errors.dart';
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

Future<HttpServer> _tlsServer(Future<void> Function(WebSocket ws) onSocket) async {
  final context = SecurityContext()
    ..useCertificateChain(_fixture('test_cert.pem'))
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
  test('pairing_denied has a clear message', () {
    final friendly = friendlyErrorFor(
      'pairing denied on PC',
      code: 'pairing_denied',
    );
    expect(friendly.message, contains('denied'));
    expect(friendly.message, contains('PC'));
    expect(friendly.actionLabel, 'Try again');
  });

  test('pairV2 surfaces pairing_denied from the PC', () async {
    final fingerprint = _pemFingerprint(
      File(_fixture('test_cert.pem')).readAsStringSync(),
    );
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
          ws.add(
            jsonEncode({
              't': 'error',
              'code': 'pairing_denied',
              'msg': 'pairing denied on PC',
            }),
          );
          break;
        }
      }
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
        ),
        throwsA(
          isA<PairingException>().having(
            (error) => error.code,
            'code',
            'pairing_denied',
          ),
        ),
      );
    } finally {
      await server.close(force: true);
    }
  });
}
