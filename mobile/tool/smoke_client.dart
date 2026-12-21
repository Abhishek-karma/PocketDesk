import 'dart:async';
import 'dart:io';

import 'package:pocketdesk/core/client.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/core/pairing.dart';
import 'package:pocketdesk/core/protocol.dart';
import 'package:pocketdesk/core/uploader.dart';

/// Development smoke test: `dart run tool/smoke_client.dart <qr-url>`.
Future<void> main(List<String> arguments) async {
  if (arguments.isEmpty) {
    stderr.writeln('usage: dart run tool/smoke_client.dart <pairing-url>');
    exit(2);
  }
  final source = File(arguments.first).existsSync()
      ? File(arguments.first).readAsStringSync().trim()
      : arguments.first;
  final payload = QrPayload.parse(source);
  if (payload == null) {
    stderr.writeln('invalid pairing URL');
    exit(2);
  }

  try {
    await PairingService.pair(
      endpoint: ServerEndpoint(
        host: payload.endpoint.host,
        port: payload.endpoint.port,
        fingerprint: '0' * 64,
      ),
      code: payload.code,
      device: 'Dart smoke',
    );
    stderr.writeln('wrong fingerprint was accepted');
    exit(1);
  } on PairingException catch (error) {
    stdout.writeln('wrong-pin rejected: ${error.code}');
  }

  final result = await PairingService.pair(
    endpoint: payload.endpoint,
    code: payload.code,
    device: 'Dart smoke',
  );
  final token = result.token;
  stdout.writeln('paired');

  final connected = Completer<void>();
  late final DeskClient client;
  client = DeskClient(
    credentials: DeviceCredentials(
      host: payload.endpoint.host,
      port: payload.endpoint.port,
      fingerprint: payload.endpoint.fingerprint,
      token: token,
      deviceName: 'Dart smoke',
    ),
    onStatus: (status) {
      stdout.writeln('status: ${status.name}');
      if (status == LinkStatus.connected && !connected.isCompleted) {
        connected.complete();
      }
    },
    onHello: (server, caps) {
      stdout.writeln('hello: $server caps=$caps');
    },
    onCaps: (caps) {
      stdout.writeln('caps: $caps');
    },
    onRtt: (rtt) {
      stdout.writeln('rtt: $rtt ms');
    },
    onError: (message) {
      stdout.writeln('error: $message');
    },
    onAuthFailed: (message) {
      stderr.writeln('auth failed: $message');
      if (!connected.isCompleted) connected.completeError(message);
    },
    onFatal: (message) {
      stderr.writeln('fatal: $message');
      if (!connected.isCompleted) connected.completeError(message);
    },
  );

  await client.connect();
  await connected.future.timeout(const Duration(seconds: 10));
  client.send({'t': 'click', 'b': 'left', 'n': 1});
  client.send({'t': 'text', 's': 'hello from Dart'});

  final frameReceived = Completer<void>();
  final frames = client.screenFrames.listen((data) {
    final frame = decodeScreenFrame(data);
    if (frame == null) return;
    stdout.writeln('frame: ${frame.width}x${frame.height} seq=${frame.sequence}');
    client.ackScreen(frame.sequence);
    if (!frameReceived.isCompleted) frameReceived.complete();
  });
  client.send({
    't': 'screen_start',
    'fps': 15,
    'quality': 60,
    'scale': 0.5,
    'monitor': 1,
  });
  await frameReceived.future.timeout(const Duration(seconds: 10));
  client.send({'t': 'tap_abs', 'x': 0.5, 'y': 0.5, 'b': 'left'});
  client.send({'t': 'screen_stop'});
  await frames.cancel();
  client.send({'t': 'media', 'a': 'playpause'});
  client.send({'t': 'present', 'a': 'next'});

  final uploadFile = File(
    '${Directory.systemTemp.path}${Platform.pathSeparator}pocketdesk-smoke.txt',
  );
  await uploadFile.writeAsString('dart upload smoke ✓');
  final uploader = FileUploader(client);
  try {
    await uploader.upload(
      uploadFile,
      onProgress: (received, total) {
        if (received == total) stdout.writeln('uploaded: $received bytes');
      },
    );
    stdout.writeln('file upload: ok');
  } finally {
    await uploader.dispose();
    await uploadFile.delete();
  }
  await Future<void>.delayed(const Duration(milliseconds: 200));
  await client.dispose();
  stdout.writeln('DONE');
}
