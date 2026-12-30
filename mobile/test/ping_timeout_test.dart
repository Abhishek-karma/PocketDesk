import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:pocketdesk/core/client.dart';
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
  late String fingerprint;
  setUpAll(() {
    fingerprint = _pemFingerprint(
      File(_fixture('test_cert.pem')).readAsStringSync(),
    );
  });

  DeskClient makeClient(
    int port, {
    required void Function(LinkStatus) onStatus,
    void Function(Map<String, dynamic>)? onSend,
  }) {
    return DeskClient(
      credentials: DeviceCredentials(
        host: '127.0.0.1',
        port: port,
        fingerprint: fingerprint,
        token: 'tok',
        deviceName: 'Phone',
      ),
      pingInterval: const Duration(milliseconds: 30),
      pongTimeout: const Duration(milliseconds: 100),
      onStatus: onStatus,
      onHello: (_, _) {},
      onCaps: (_) {},
      onRtt: (_) {},
      onError: (_) {},
      onAuthFailed: (_) {},
      onFatal: (_) {},
    );
  }

  test('missing pongs trigger a reconnect after the timeout', () async {
    var connections = 0;
    final reconnected = Completer<void>();
    final server = await _tlsServer((ws) async {
      connections += 1;
      if (connections > 1) reconnected.complete();
      await for (final data in ws) {
        if (data is! String) continue;
        final message = jsonDecode(data) as Map<String, dynamic>;
        if (message['t'] == 'hello') {
          ws.add(
            jsonEncode({
              't': 'hello_ok',
              'v': 1,
              'server': 'TEST-PC',
              'os': 'windows',
              'caps': const ['mouse', 'keyboard'],
            }),
          );
        }
        // Ignore pings so no pong ever arrives.
      }
    });
    final statuses = <LinkStatus>[];
    final client = makeClient(server.port, onStatus: statuses.add);
    try {
      await client.connect();
      await reconnected.future.timeout(const Duration(seconds: 5));
      expect(statuses, contains(LinkStatus.reconnecting));
      expect(connections, greaterThanOrEqualTo(2));
    } finally {
      await client.dispose();
      await server.close(force: true);
    }
  });

  test('pongs keep the connection alive', () async {
    var connections = 0;
    final server = await _tlsServer((ws) async {
      connections += 1;
      await for (final data in ws) {
        if (data is! String) continue;
        final message = jsonDecode(data) as Map<String, dynamic>;
        if (message['t'] == 'hello') {
          ws.add(
            jsonEncode({
              't': 'hello_ok',
              'v': 1,
              'server': 'TEST-PC',
              'os': 'windows',
              'caps': const ['mouse', 'keyboard'],
            }),
          );
        } else if (message['t'] == 'ping') {
          ws.add(jsonEncode({'t': 'pong', 'n': message['n']}));
        }
      }
    });
    final client = makeClient(server.port, onStatus: (_) {});
    try {
      await client.connect();
      await Future<void>.delayed(const Duration(milliseconds: 350));
      expect(connections, 1);
    } finally {
      await client.dispose();
      await server.close(force: true);
    }
  });
}
