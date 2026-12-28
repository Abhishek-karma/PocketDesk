import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:pocketdesk/core/client.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/core/share_target.dart';
import 'package:pocketdesk/core/uploader.dart';
import 'package:pocketdesk/features/files/files_screen.dart';

class _FakeDeskClient extends DeskClient {
  _FakeDeskClient()
    : super(
        credentials: const DeviceCredentials(
          host: '127.0.0.1',
          port: 8765,
          fingerprint:
              '0000000000000000000000000000000000000000000000000000000000000000',
          token: 'test-token',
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

  final List<Map<String, dynamic>> sent = [];
  bool allowSend = true;

  @override
  bool send(Map<String, dynamic> message) {
    if (!allowSend) return false;
    sent.add(message);
    return true;
  }
}

void main() {
  testWidgets(
    'FilesScreen disables upload while disconnected and never auto-uploads shared files',
    (tester) async {
      final client = _FakeDeskClient();
      addTearDown(client.dispose);
      const shared = SharedFileItem(
        path: '/cache/shared/sample.txt',
        name: 'sample.txt',
        size: 16,
      );

      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: FilesScreen(
              client: client,
              available: true,
              connected: false,
              sharedFiles: const [shared],
            ),
          ),
        ),
      );
      await tester.pump();

      expect(find.text('Waiting to reconnect…'), findsOneWidget);
      final button = tester.widget<OutlinedButton>(
        find.widgetWithText(OutlinedButton, 'Waiting to reconnect…'),
      );
      expect(button.onPressed, isNull);

      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: FilesScreen(
              client: client,
              available: true,
              connected: true,
              sharedFiles: const [shared],
            ),
          ),
        ),
      );
      await tester.pump();

      expect(find.text('Upload queued files'), findsOneWidget);
      expect(find.text('Ready'), findsOneWidget);
      expect(client.sent, isEmpty);
    },
  );

  test('FileUploader.abortPending fails in-flight upload immediately', () async {
    final client = _FakeDeskClient();
    final uploader = FileUploader(client);
    final dir = await Directory.systemTemp.createTemp('pocketdesk_abort_');
    final file = File('${dir.path}/payload.bin');
    await file.writeAsBytes(List<int>.filled(1024, 7), flush: true);
    try {
      final future = uploader.upload(file);
      // Let file_begin fire and enter _nextCredit wait.
      await Future<void>.delayed(const Duration(milliseconds: 20));
      uploader.abortPending();
      await expectLater(
        future,
        throwsA(
          isA<FileUploadException>().having((e) => e.code, 'code', 'offline'),
        ),
      );
    } finally {
      await uploader.dispose();
      await client.dispose();
      await dir.delete(recursive: true);
    }
  });
}
