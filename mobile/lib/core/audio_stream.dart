import 'dart:typed_data';

import 'package:flutter/services.dart';

const int audioFrameType = 0x03;
const int _audioHeaderSize = 5;
const int _maxAudioPacketBytes = 4096;

/// One raw Opus packet from a `0x03` audio binary frame.
class AudioPacket {
  const AudioPacket(this.sequence, this.packet);

  final int sequence;
  final Uint8List packet;

  static AudioPacket? parse(Uint8List frame) {
    if (frame.length <= _audioHeaderSize ||
        frame.length > _audioHeaderSize + _maxAudioPacketBytes ||
        frame[0] != audioFrameType) {
      return null;
    }
    final view = ByteData.sublistView(frame);
    final sequence = view.getUint32(1, Endian.big);
    return AudioPacket(
      sequence,
      Uint8List.sublistView(frame, _audioHeaderSize),
    );
  }
}

/// Low-latency phone playback seam (implemented by the Android channel).
abstract class AudioPlayback {
  Future<void> start({required int sampleRate, required int channels});

  Future<void> feed(Uint8List packet);

  Future<void> setMuted(bool muted);

  Future<void> stop();
}

class MethodChannelAudioPlayback implements AudioPlayback {
  static const MethodChannel _channel = MethodChannel(
    'com.pocketdesk.pocketdesk/audio',
  );

  @override
  Future<void> start({required int sampleRate, required int channels}) async {
    try {
      await _channel.invokeMethod<void>('start', {
        'sampleRate': sampleRate,
        'channels': channels,
      });
    } on MissingPluginException {
      // Non-Android test or unsupported platform: keep protocol state working.
    } on PlatformException {
      // Playback is best-effort; the stream still stops cleanly on Stop.
    }
  }

  @override
  Future<void> feed(Uint8List packet) async {
    try {
      await _channel.invokeMethod<void>('feed', {'packet': packet});
    } on MissingPluginException {
      // Ignore.
    } on PlatformException {
      // Ignore a dropped packet; newer audio follows.
    }
  }

  @override
  Future<void> setMuted(bool muted) async {
    try {
      await _channel.invokeMethod<void>('setMuted', {'muted': muted});
    } on MissingPluginException {
      // Ignore.
    } on PlatformException {
      // Ignore.
    }
  }

  @override
  Future<void> stop() async {
    try {
      await _channel.invokeMethod<void>('stop');
    } on MissingPluginException {
      // Ignore.
    } on PlatformException {
      // Ignore.
    }
  }
}
