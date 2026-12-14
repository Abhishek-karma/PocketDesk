import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:pocketdesk/core/protocol.dart';

void main() {
  test('encodes the 0x02 file chunk header', () {
    final data = Uint8List.fromList([1, 2, 3, 4]);
    final frame = encodeFileChunk('u1', data);
    expect(frame.length, 17 + data.length);
    expect(frame[0], 0x02);
    expect(String.fromCharCodes(frame.sublist(1, 3)), 'u1');
    expect(frame.sublist(3, 17), everyElement(0));
    expect(frame.sublist(17), data);
  });

  test('rejects invalid transfer ids', () {
    expect(() => encodeFileChunk('', [1]), throwsArgumentError);
    expect(() => encodeFileChunk('x' * 17, [1]), throwsArgumentError);
  });

  test('decodes a 0x01 screen frame', () {
    final jpeg = Uint8List.fromList([0xff, 0xd8, 0xff, 0xd9]);
    final frame = Uint8List(9 + jpeg.length);
    final view = ByteData.sublistView(frame);
    view.setUint8(0, 0x01);
    view.setUint32(1, 42);
    view.setUint16(5, 960);
    view.setUint16(7, 540);
    frame.setRange(9, frame.length, jpeg);

    final decoded = decodeScreenFrame(frame);
    expect(decoded, isNotNull);
    expect(decoded!.sequence, 42);
    expect(decoded.width, 960);
    expect(decoded.height, 540);
    expect(decoded.jpeg, jpeg);
    expect(decodeScreenFrame(Uint8List.fromList([2, 0, 0, 0, 0])), isNull);
  });

  test('parses JSON objects only', () {
    expect(parseJsonObject('{"t":"pong"}'), {'t': 'pong'});
    expect(parseJsonObject('[1,2]'), isNull);
    expect(parseJsonObject('not json'), isNull);
  });
}
