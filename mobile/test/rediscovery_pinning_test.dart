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

Future<int> _closedPort() async {
  final socket = await ServerSocket.bind(InternetAddress.loopbackIPv4, 0);
  final port = socket.port;
  await socket.close();
  return port;
}

void main() {
  late String fingerprint;
  setUpAll(() {
    fingerprint = _pemFingerprint(
      File(_fixture('test_cert.pem')).readAsStringSync(),
    );
  });

  test('changed PC IP is rediscovered over mDNS with pins kept', () async {
    final server = await _tlsServer((ws) async {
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
      }
    });
    final oldPort = await _closedPort();
    final hello = Completer<List<String>>();
    final changed = Completer<ServerEndpoint>();
    var rediscoveryCalls = 0;
    final client = DeskClient(
      credentials: DeviceCredentials(
        host: '127.0.0.1',
        port: oldPort,
        fingerprint: fingerprint,
        token: 'tok',
        deviceName: 'Phone',
      ),
      rediscover: (credentials) async {
        rediscoveryCalls += 1;
        return [
          ServerEndpoint(
            host: '127.0.0.1',
            port: server.port,
            fingerprint: credentials.fingerprint,
          ),
        ];
      },
      onEndpointChanged: changed.complete,
      onStatus: (_) {},
      onHello: (name, caps) => hello.complete([name, ...caps]),
      onCaps: (_) {},
      onRtt: (_) {},
      onError: (_) {},
      onAuthFailed: (_) {},
      onFatal: (_) {},
    );
    try {
      await client.connect();
      expect(
        await hello.future.timeout(const Duration(seconds: 5)),
        ['TEST-PC', 'mouse', 'keyboard'],
      );
      expect(rediscoveryCalls, greaterThanOrEqualTo(1));
      final endpoint = await changed.future.timeout(const Duration(seconds: 1));
      expect(endpoint.port, server.port);
      expect(endpoint.fingerprint, fingerprint);
    } finally {
      await client.dispose();
      await server.close(force: true);
    }
  });

  test('rediscovery rejects a candidate with the wrong certificate pin', () async {
    final server = await _tlsServer((ws) async {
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
              'caps': const ['mouse'],
            }),
          );
        }
      }
    });
    final oldPort = await _closedPort();
    var connected = false;
    final client = DeskClient(
      credentials: DeviceCredentials(
        host: '127.0.0.1',
        port: oldPort,
        // Deliberately not the test certificate fingerprint.
        fingerprint: '0' * 64,
        token: 'tok',
        deviceName: 'Phone',
      ),
      rediscover: (credentials) async => [
        ServerEndpoint(
          host: '127.0.0.1',
          port: server.port,
          fingerprint: credentials.fingerprint,
        ),
      ],
      onStatus: (_) {},
      onHello: (_, _) => connected = true,
      onCaps: (_) {},
      onRtt: (_) {},
      onError: (_) {},
      onAuthFailed: (_) {},
      onFatal: (_) {},
    );
    try {
      await client.connect();
      await Future<void>.delayed(const Duration(milliseconds: 300));
      expect(connected, isFalse);
    } finally {
      await client.dispose();
      await server.close(force: true);
    }
  });

  test('rediscovery still enforces the server identity pin', () async {
    final server = await _tlsServer((ws) async {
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
              'caps': const ['mouse'],
              'fingerprint': 'b' * 64,
            }),
          );
        }
      }
    });
    final oldPort = await _closedPort();
    final errored = Completer<String>();
    final statuses = <LinkStatus>[];
    var connected = false;
    final client = DeskClient(
      credentials: DeviceCredentials(
        host: '127.0.0.1',
        port: oldPort,
        fingerprint: fingerprint,
        token: 'tok',
        deviceName: 'Phone',
        serverIdentityFingerprint: 'a' * 64,
      ),
      rediscover: (credentials) async => [
        ServerEndpoint(
          host: '127.0.0.1',
          port: server.port,
          fingerprint: credentials.fingerprint,
        ),
      ],
      onStatus: statuses.add,
      onHello: (_, _) => connected = true,
      onCaps: (_) {},
      onRtt: (_) {},
      onError: errored.complete,
      onAuthFailed: (_) {},
      onFatal: (_) {},
    );
    try {
      await client.connect();
      final message = await errored.future.timeout(const Duration(seconds: 5));
      expect(message, contains('identity'));
      expect(statuses, contains(LinkStatus.error));
      expect(connected, isFalse);
    } finally {
      await client.dispose();
      await server.close(force: true);
    }
  });
}
