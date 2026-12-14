import 'dart:async';
import 'dart:io';

import 'package:crypto/crypto.dart';

import 'client.dart';
import 'protocol.dart';

class FileUploadException implements Exception {
  const FileUploadException(this.code, this.message);

  final String code;
  final String message;

  @override
  String toString() => message;
}

class FileUploader {
  FileUploader(this.client) {
    _subscription = client.fileEvents.listen(_onEvent);
  }

  final DeskClient client;
  late final StreamSubscription<Map<String, dynamic>> _subscription;
  final Map<String, Completer<void>> _pending = {};
  final Map<String, void Function(int)?> _progress = {};
  int _counter = 0;

  Future<void> upload(
    File file, {
    String? name,
    void Function(int received, int total)? onProgress,
  }) async {
    final id = _nextId();
    final total = await file.length();
    final completer = Completer<void>();
    _pending[id] = completer;
    _progress[id] =
        onProgress == null ? null : (received) => onProgress(received, total);
    final filename = name ??
        file.path.replaceAll('\\', '/').split('/').last;
    try {
      if (client.send({
        't': 'file_begin',
        'id': id,
        'name': filename,
        'size': total,
      }) !=
          true) {
        throw const FileUploadException('offline', 'Not connected');
      }
      final digestSink = _DigestSink();
      final hasher = sha256.startChunkedConversion(digestSink);
      final handle = await file.open();
      try {
        var offset = 0;
        while (offset < total) {
          final chunk = await handle.read(32 * 1024);
          if (chunk.isEmpty) break;
          if (completer.isCompleted) break;
          hasher.add(chunk);
          offset += chunk.length;
          if (!client.sendBinary(encodeFileChunk(id, chunk))) {
            throw const FileUploadException('offline', 'Disconnected');
          }
          onProgress?.call(offset, total);
          await Future<void>.delayed(Duration.zero);
        }
        hasher.close();
        if (!completer.isCompleted) {
          client.send({
            't': 'file_end',
            'id': id,
            'sha256': digestSink.value?.toString() ?? '',
          });
        }
      } finally {
        await handle.close();
      }
      await completer.future.timeout(const Duration(seconds: 60));
    } finally {
      _pending.remove(id);
      _progress.remove(id);
    }
  }

  void cancel(String id) {
    client.send({'t': 'file_cancel', 'id': id});
  }

  void _onEvent(Map<String, dynamic> event) {
    final id = event['id'];
    if (id is! String) return;
    final completer = _pending[id];
    if (completer == null) return;
    final type = event['t'];
    if (type == 'file_progress') {
      final bytes = event['bytes'];
      final callback = _progress[id];
      if (bytes is int && callback != null) callback(bytes);
    } else if (type == 'file_ok') {
      _pending.remove(id);
      if (!completer.isCompleted) completer.complete();
    } else if (type == 'error') {
      _pending.remove(id);
      if (!completer.isCompleted) {
        completer.completeError(
          FileUploadException(
            event['code'] as String? ?? 'internal',
            event['msg'] as String? ?? 'Upload failed',
          ),
        );
      }
    }
  }

  String _nextId() {
    while (true) {
      _counter += 1;
      final id = 'u${DateTime.now().millisecondsSinceEpoch.toRadixString(36)}'
          '${_counter.toRadixString(36)}';
      if (id.length <= 16) return id;
    }
  }

  Future<void> dispose() async {
    await _subscription.cancel();
    for (final completer in _pending.values) {
      if (!completer.isCompleted) {
        completer.completeError(
          const FileUploadException('cancelled', 'Disconnected'),
        );
      }
    }
    _pending.clear();
    _progress.clear();
  }
}

class _DigestSink implements Sink<Digest> {
  Digest? value;

  @override
  void add(Digest data) {
    value = data;
  }

  @override
  void close() {}
}
