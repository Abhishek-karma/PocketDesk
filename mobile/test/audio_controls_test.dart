import 'dart:async';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:pocketdesk/core/audio_stream.dart';
import 'package:pocketdesk/core/client.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/core/theme.dart';
import 'package:pocketdesk/features/media/media_screen.dart';

class _FakeAudioClient extends DeskClient {
  _FakeAudioClient()
    : super(
        credentials: const DeviceCredentials(
          host: '127.0.0.1',
          port: 1,
          fingerprint: '00',
          token: 'token',
          deviceName: 'test',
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
  final StreamController<Map<String, dynamic>> events =
      StreamController<Map<String, dynamic>>.broadcast();
  final StreamController<Uint8List> frames =
      StreamController<Uint8List>.broadcast();
  final StreamController<Map<String, dynamic>> errors =
      StreamController<Map<String, dynamic>>.broadcast();

  @override
  Stream<Map<String, dynamic>> get audioEvents => events.stream;

  @override
  Stream<Uint8List> get audioFrames => frames.stream;

  @override
  Stream<Map<String, dynamic>> get serverErrors => errors.stream;

  @override
  bool send(Map<String, dynamic> message) {
    sent.add(Map<String, dynamic>.from(message));
    return true;
  }

  void emitEvent(Map<String, dynamic> event) => events.add(event);

  void emitFrame(Uint8List frame) => frames.add(frame);

  void emitError(Map<String, dynamic> error) => errors.add(error);

  @override
  Future<void> dispose() async {
    await events.close();
    await frames.close();
    await errors.close();
  }
}

class _FakePlayback implements AudioPlayback {
  final List<(int, int)> started = [];
  final List<Uint8List> fed = [];
  final List<bool> muted = [];
  int stops = 0;

  @override
  Future<void> start({required int sampleRate, required int channels}) async {
    started.add((sampleRate, channels));
  }

  @override
  Future<void> feed(Uint8List packet) async {
    fed.add(Uint8List.fromList(packet));
  }

  @override
  Future<void> setMuted(bool muted) async {
    this.muted.add(muted);
  }

  @override
  Future<void> stop() async {
    stops += 1;
  }
}

Uint8List _audioFrame(int seq, List<int> packet) {
  final frame = Uint8List(5 + packet.length);
  frame[0] = 0x03;
  ByteData.sublistView(frame).setUint32(1, seq, Endian.big);
  frame.setRange(5, frame.length, packet);
  return frame;
}

Widget _screen(
  DeskClient? client,
  _FakePlayback playback, {
  bool connected = true,
  List<String> caps = const ['media', 'audio'],
  List<String> permissions = const ['audio.listen'],
}) {
  return MaterialApp(
    theme: PocketDeskTheme.light(),
    home: Scaffold(
      body: MediaScreen(
        client: client,
        caps: caps,
        connected: connected,
        permissions: permissions,
        audioPlayback: playback,
      ),
    ),
  );
}

void main() {
  test('AudioPacket parses header/sequence and rejects bad frames', () {
    final parsed = AudioPacket.parse(_audioFrame(42, [1, 2, 3]));
    expect(parsed, isNotNull);
    expect(parsed!.sequence, 42);
    expect(parsed.packet, [1, 2, 3]);
    expect(AudioPacket.parse(Uint8List.fromList([0x01, 0, 0, 0, 0, 1])), isNull);
    expect(AudioPacket.parse(Uint8List.fromList([0x03, 0, 0])), isNull);
  });

  testWidgets('start, frame feed, mute, and stop drive local playback', (
    tester,
  ) async {
    final client = _FakeAudioClient();
    final playback = _FakePlayback();
    addTearDown(client.dispose);
    await tester.pumpWidget(_screen(client, playback));

    expect(find.text('Start audio'), findsOneWidget);
    expect(find.text('Mute audio'), findsOneWidget);
    await tester.tap(find.text('Start audio'));
    await tester.pump();
    expect(client.sent.last, {'t': 'audio_start'});

    client.emitEvent({
      't': 'audio_started',
      'codec': 'opus',
      'sample_rate': 48000,
      'channels': 2,
      'frame_ms': 20,
    });
    await tester.pump();
    expect(playback.started, [(48000, 2)]);
    expect(find.text('Stop audio'), findsOneWidget);

    client.emitFrame(_audioFrame(1, [9, 8, 7]));
    await tester.pump();
    expect(playback.fed, [
      [9, 8, 7],
    ]);

    await tester.tap(find.text('Mute audio'));
    await tester.pump();
    expect(playback.muted, [true]);
    expect(find.text('Muted on this phone'), findsOneWidget);

    await tester.tap(find.text('Stop audio'));
    await tester.pump();
    expect(client.sent.last, {'t': 'audio_stop'});
    expect(playback.stops, greaterThanOrEqualTo(1));
    expect(find.text('Start audio'), findsOneWidget);
  });

  testWidgets('audio controls disabled without audio.listen permission', (
    tester,
  ) async {
    final client = _FakeAudioClient();
    final playback = _FakePlayback();
    addTearDown(client.dispose);
    await tester.pumpWidget(_screen(client, playback, permissions: const []));
    expect(
      find.textContaining('Audio permission is off'),
      findsOneWidget,
    );
    await tester.tap(find.text('Start audio'));
    await tester.pump();
    expect(client.sent, isEmpty);
    final button = tester.widget<FilledButton>(
      find.widgetWithText(FilledButton, 'Start audio'),
    );
    expect(button.onPressed, isNull);
  });

  testWidgets('server stop and disconnect stop phone playback', (tester) async {
    final client = _FakeAudioClient();
    final playback = _FakePlayback();
    addTearDown(client.dispose);
    await tester.pumpWidget(_screen(client, playback));
    await tester.tap(find.text('Start audio'));
    await tester.pump();
    client.emitEvent({'t': 'audio_started', 'sample_rate': 48000});
    await tester.pump();
    expect(find.text('Stop audio'), findsOneWidget);

    client.emitEvent({'t': 'audio_stopped', 'reason': 'permission'});
    await tester.pump();
    expect(find.text('Start audio'), findsOneWidget);
    expect(playback.stops, greaterThanOrEqualTo(1));

    await tester.tap(find.text('Start audio'));
    await tester.pump();
    client.emitEvent({'t': 'audio_started'});
    await tester.pump();
    await tester.pumpWidget(_screen(client, playback, connected: false));
    await tester.pump();
    expect(find.text('Start audio'), findsOneWidget);
    expect(playback.stops, greaterThanOrEqualTo(2));
  });
}
