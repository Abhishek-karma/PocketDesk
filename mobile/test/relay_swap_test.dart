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
  test('relay swap to a fake server key is rejected with 4426', () async {
    final certPath = _fixture('test_cert.pem');
    final certPem = File(certPath).readAsStringSync();
    final fingerprint = _pemFingerprint(certPem);

    // Fake PC: same TLS cert as the pinned one, but a different host identity
    // key in hello_ok (simulates a relay swap to another server).
    final context = SecurityContext()
      ..useCertificateChain(certPath)
      ..usePrivateKey(_fixture('test_key.pem'));
    final pcCloseCode = Completer<int?>();
    final pcServer = await HttpServer.bindSecure(
      InternetAddress.loopbackIPv4,
      0,
      context,
    );
    final pcSub = pcServer.listen((request) async {
      if (request.uri.path != '/ws') {
        request.response.statusCode = HttpStatus.ok;
        await request.response.close();
        return;
      }
      final ws = await WebSocketTransformer.upgrade(request);
      ws.listen(
        (data) {
          if (data is! String) return;
          final message = jsonDecode(data);
          if (message is Map && message['t'] == 'hello') {
            ws.add(
              jsonEncode({
                't': 'hello_ok',
                'v': 1,
                'server': 'fake-pc',
                'caps': <String>[],
                'fingerprint': 'b' * 64,
              }),
            );
          }
        },
        onDone: () {
          if (!pcCloseCode.isCompleted) pcCloseCode.complete(ws.closeCode);
        },
      );
    });

    // Fake relay: matches the phone, then pipes raw bytes to the fake PC.
    final relayServer = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final relayPort = relayServer.port;
    var matchRequests = 0;
    String? seenAuth;
    String? seenQuery;
    final relaySubs = <StreamSubscription<dynamic>>[];
    final relaySub = relayServer.listen((request) async {
      if (request.uri.path == '/match') {
        await request.drain<void>();
        matchRequests += 1;
        request.response.headers.contentType = ContentType.json;
        request.response.write(
          jsonEncode({
            'session_token': 'test-session',
            'relay_url': 'ws://127.0.0.1:$relayPort/relay/phone',
          }),
        );
        await request.response.close();
        return;
      }
      if (request.uri.path != '/relay/phone') {
        request.response.statusCode = HttpStatus.notFound;
        await request.response.close();
        return;
      }
      seenAuth = request.headers.value('authorization');
      seenQuery = request.uri.query;
      final ws = await WebSocketTransformer.upgrade(request);
      final socket = await Socket.connect(
        InternetAddress.loopbackIPv4,
        pcServer.port,
      );
      relaySubs.add(
        ws.listen(
          (data) => socket.add(data),
          onDone: socket.destroy,
          onError: (_) => socket.destroy(),
        ),
      );
      relaySubs.add(
        socket.listen(
          (data) => ws.add(data),
          onDone: ws.close,
          onError: (_) => ws.close(),
        ),
      );
    });

    final errors = <String>[];
    final hellos = <String>[];
    final client = DeskClient(
      credentials: DeviceCredentials(
        host: '127.0.0.1',
        port: pcServer.port,
        fingerprint: fingerprint,
        token: 'legacy-token',
        deviceName: 'test-phone',
        serverIdentityFingerprint: 'a' * 64,
        relayUrl: 'http://127.0.0.1:$relayPort',
        routeId: 'route-under-test',
      ),
      onStatus: (_) {},
      onHello: (server, _) => hellos.add(server),
      onCaps: (_) {},
      onRtt: (_) {},
      onError: errors.add,
      onAuthFailed: (_) {},
      onFatal: (_) {},
    );

    try {
      await client.connect();
      final closeCode = await pcCloseCode.future.timeout(
        const Duration(seconds: 10),
      );

      expect(closeCode, 4426);
      expect(matchRequests, 1);
      expect(seenAuth, 'Bearer test-session');
      expect(seenQuery, isEmpty);
      expect(hellos, isEmpty);
      expect(
        errors.any((message) => message.contains('Server identity key changed')),
        isTrue,
      );
    } finally {
      await client.dispose();
      await relaySub.cancel();
      await relayServer.close(force: true);
      for (final sub in relaySubs) {
        await sub.cancel();
      }
      await pcSub.cancel();
      await pcServer.close(force: true);
    }
  });
}
