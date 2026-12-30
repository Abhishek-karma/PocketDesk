import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:pocketdesk/core/client.dart';
import 'package:pocketdesk/core/friendly_errors.dart';
import 'package:pocketdesk/core/models.dart';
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
  test('clock_skew error has a clear message and keeps the pairing', () {
    final friendly = friendlyErrorFor('clock skew', code: 'clock_skew');
    expect(friendly.message.toLowerCase(), contains('clock'));
    expect(friendly.actionLabel, 'Retry');
    expect(friendly.message.toLowerCase(), isNot(contains('no longer paired')));
  });

  test('DeskClient reports clock_skew as fatal, never auth_failed', () async {
    final certPem = File(_fixture('test_cert.pem')).readAsStringSync();
    final fingerprint = _pemFingerprint(certPem);
    final server = await _tlsServer((ws) async {
      await for (final data in ws) {
        if (data is String) {
          ws.add(jsonEncode({'t': 'error', 'code': 'clock_skew', 'msg': 'clock skew'}));
          await ws.close(4407);
          break;
        }
      }
    });
    final fatal = Completer<String>();
    final errors = <String>[];
    var authFailed = false;
    final client = DeskClient(
      credentials: DeviceCredentials(
        host: '127.0.0.1',
        port: server.port,
        fingerprint: fingerprint,
        token: 'tok',
        deviceName: 'Phone',
      ),
      onStatus: (_) {},
      onHello: (_, _) {},
      onCaps: (_) {},
      onRtt: (_) {},
      onError: errors.add,
      onAuthFailed: (_) => authFailed = true,
      onFatal: fatal.complete,
    );
    try {
      await client.connect();
      await fatal.future.timeout(const Duration(seconds: 5));
      expect(authFailed, isFalse);
      expect(errors, isEmpty);
    } finally {
      await client.dispose();
      await server.close(force: true);
    }
  });

  test('DeskClient treats close 4407 as clock skew, not auth failure', () async {
    final certPem = File(_fixture('test_cert.pem')).readAsStringSync();
    final fingerprint = _pemFingerprint(certPem);
    final server = await _tlsServer((ws) async {
      await Future<void>.delayed(const Duration(milliseconds: 50));
      await ws.close(4407);
    });
    final fatal = Completer<String>();
    var authFailed = false;
    final client = DeskClient(
      credentials: DeviceCredentials(
        host: '127.0.0.1',
        port: server.port,
        fingerprint: fingerprint,
        token: 'tok',
        deviceName: 'Phone',
      ),
      onStatus: (_) {},
      onHello: (_, _) {},
      onCaps: (_) {},
      onRtt: (_) {},
      onError: (_) {},
      onAuthFailed: (_) => authFailed = true,
      onFatal: fatal.complete,
    );
    try {
      await client.connect();
      await fatal.future.timeout(const Duration(seconds: 5));
      expect(authFailed, isFalse);
    } finally {
      await client.dispose();
      await server.close(force: true);
    }
  });
}
