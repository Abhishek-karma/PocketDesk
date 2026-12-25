import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:pocketdesk/core/client.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/core/pinning.dart';

/// Test-only self-signed certificate and key (CN=127.0.0.1, valid to 2036).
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

void main() {
  test('falls back to the direct LAN endpoint when relay match fails', () async {
    final certPath = _fixture('test_cert.pem');
    final certPem = File(certPath).readAsStringSync();
    final fingerprint = _pemFingerprint(certPem);

    final context = SecurityContext()
      ..useCertificateChain(certPath)
      ..usePrivateKey(_fixture('test_key.pem'));
    final lanServer = await HttpServer.bindSecure(
      InternetAddress.loopbackIPv4,
      0,
      context,
    );
    final lanRequests = <String>[];
    final helloReceived = Completer<void>();
    final wsSubs = <StreamSubscription<dynamic>>[];
    final lanSub = lanServer.listen((request) async {
      lanRequests.add('${request.method} ${request.uri.path}');
      if (request.uri.path == '/ws') {
        final ws = await WebSocketTransformer.upgrade(request);
        wsSubs.add(ws.listen((data) {
          if (data is! String) return;
          final message = jsonDecode(data);
          if (message is Map && message['t'] == 'hello') {
            ws.add(
              jsonEncode({'t': 'hello_ok', 'server': 'lan-pc', 'caps': []}),
            );
            if (!helloReceived.isCompleted) helloReceived.complete();
          }
        }));
      } else {
        request.response.statusCode = HttpStatus.ok;
        await request.response.close();
      }
    });

    final relayServer = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    var matchRequests = 0;
    final relaySub = relayServer.listen((request) async {
      await request.drain<void>();
      matchRequests += 1;
      request.response.statusCode = HttpStatus.notFound;
      request.response.write('{"error":"route_not_found"}');
      await request.response.close();
    });

    final statuses = <LinkStatus>[];
    final connected = Completer<void>();
    final client = DeskClient(
      credentials: DeviceCredentials(
        host: '127.0.0.1',
        port: lanServer.port,
        fingerprint: fingerprint,
        token: 'legacy-token',
        deviceName: 'test-phone',
        relayUrl: 'http://127.0.0.1:${relayServer.port}',
        routeId: 'stale-route',
      ),
      onStatus: (status) {
        statuses.add(status);
        if (status == LinkStatus.connected && !connected.isCompleted) {
          connected.complete();
        }
      },
      onHello: (_, _) {},
      onCaps: (_) {},
      onRtt: (_) {},
      onError: (_) {},
      onAuthFailed: (_) {},
      onFatal: (_) {},
    );

    try {
      await client.connect();
      await connected.future.timeout(const Duration(seconds: 10));
      await helloReceived.future.timeout(const Duration(seconds: 5));

      expect(matchRequests, 1);
      expect(lanRequests, contains('GET /'));
      expect(lanRequests, contains('GET /ws'));
      expect(statuses, contains(LinkStatus.connected));
    } finally {
      await client.dispose();
      await lanSub.cancel();
      await lanServer.close(force: true);
      await relaySub.cancel();
      await relayServer.close(force: true);
      for (final sub in wsSubs) {
        await sub.cancel();
      }
    }
  });
}
