import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:pocketdesk/core/client.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/core/pinning.dart';
import 'package:pocketdesk/core/uploader.dart';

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
  test('uploader sends only granted credit and completes a hash-verified file',
      () async {
    final certPath = _fixture('test_cert.pem');
    final certPem = File(certPath).readAsStringSync();
    final fingerprint = _pemFingerprint(certPem);
    final context = SecurityContext()
      ..useCertificateChain(certPath)
      ..usePrivateKey(_fixture('test_key.pem'));
    final server = await HttpServer.bindSecure(
      InternetAddress.loopbackIPv4,
      0,
      context,
    );
    final subscriptions = <StreamSubscription<dynamic>>[];
    final data = List<int>.generate(300 * 1024, (index) => index % 251);
    final input = File('${Directory.systemTemp.path}/r10-upload.bin');
    await input.writeAsBytes(data, flush: true);
    final digest = sha256.convert(data).toString();
    var sentBytes = 0;
    var bytesSinceCredit = 0;
    final socketReady = Completer<WebSocket>();
    final serverSub = server.listen((request) async {
      if (request.uri.path != '/ws') {
        request.response.statusCode = HttpStatus.notFound;
        await request.response.close();
        return;
      }
      final ws = await WebSocketTransformer.upgrade(request);
      if (!socketReady.isCompleted) socketReady.complete(ws);
      subscriptions.add(ws.listen((raw) {
        if (raw is! String) {
          final bytes = (raw as List<int>).length - 17;
          sentBytes += bytes;
          bytesSinceCredit += bytes;
          if (bytesSinceCredit > 256 * 1024) {
            throw StateError('chunk exceeded the granted credit window');
          }
          if (bytesSinceCredit == 256 * 1024) bytesSinceCredit = 0;
          return;
        }
        final message = jsonDecode(raw) as Map<String, dynamic>;
        if (message['t'] == 'hello') {
          ws.add(jsonEncode({
            't': 'hello_ok',
            'server': 'test-pc',
            'caps': ['files'],
          }));
        } else if (message['t'] == 'file_begin') {
          expect(message['credit'], isTrue);
          ws.add(jsonEncode({
            't': 'file_credit',
            'id': message['id'],
            'bytes': 256 * 1024,
          }));

        } else if (message['t'] == 'file_credit_request') {
          ws.add(jsonEncode({
            't': 'file_credit',
            'id': message['id'],
            'bytes': 256 * 1024,
          }));
        } else if (message['t'] == 'file_end') {
          expect(message['sha256'], digest);
          ws.add(jsonEncode({'t': 'file_ok', 'id': message['id'], 'size': data.length}));
        }
      }));
    });

    final client = DeskClient(
      credentials: DeviceCredentials(
        host: '127.0.0.1',
        port: server.port,
        fingerprint: fingerprint,
        token: 'token',
        deviceName: 'test-phone',
      ),
      onStatus: (_) {},
      onHello: (_, _) {},
      onCaps: (_) {},
      onRtt: (_) {},
      onError: (_) {},
      onAuthFailed: (_) {},
      onFatal: (_) {},
    );
    final uploader = FileUploader(client);
    try {
      await client.connect();
      await socketReady.future.timeout(const Duration(seconds: 5));
      await Future<void>.delayed(const Duration(milliseconds: 100));
      await uploader.upload(input).timeout(const Duration(seconds: 5));
      expect(sentBytes, data.length);

    } finally {
      await uploader.dispose();
      await client.dispose();
      await input.delete();
      for (final subscription in subscriptions) {
        await subscription.cancel();
      }
      await serverSub.cancel();
      await server.close(force: true);
    }
  });
}
