import 'dart:convert';
import 'dart:typed_data';

import 'models.dart';

Uint8List encodeFileChunk(String transferId, List<int> data) {
  if (transferId.isEmpty ||
      transferId.length > 16 ||
      transferId.codeUnits.any((unit) => unit > 0x7f)) {
    throw ArgumentError('transfer id must be 1-16 ASCII characters');
  }
  final frame = Uint8List(17 + data.length);
  frame[0] = 0x02;
  for (var index = 0; index < transferId.length; index += 1) {
    frame[index + 1] = transferId.codeUnitAt(index);
  }
  frame.setRange(17, frame.length, data);
  return frame;
}

ScreenFrame? decodeScreenFrame(Uint8List data) {
  if (data.length < 9 || data[0] != 0x01) return null;
  final view = ByteData.sublistView(data);
  return ScreenFrame(
    sequence: view.getUint32(1),
    width: view.getUint16(5),
    height: view.getUint16(7),
    jpeg: data.sublist(9),
  );
}

Map<String, dynamic>? parseJsonObject(String raw) {
  try {
    final decoded = jsonDecode(raw);
    return decoded is Map<String, dynamic> ? decoded : null;
  } on FormatException {
    return null;
  }
}
