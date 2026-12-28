import 'dart:async';
import 'dart:io';
import 'dart:math' as math;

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
  final Map<String, List<int>> _creditBytes = {};
  final Map<String, Completer<void>> _creditWaiters = {};
  int _counter = 0;
  static const int _chunkBytes = 256 * 1024;

  Future<void> upload(
    File file, {
    String? name,
    void Function(int received, int total)? onProgress,
  }) async {
    final id = _nextId();
    final total = await file.length();
    final completer = Completer<void>();
    completer.future.ignore();
    _pending[id] = completer;
    _progress[id] = onProgress == null
        ? null
        : (received) => onProgress(received, total);
    _creditBytes[id] = <int>[];
    final filename = name ?? file.path.replaceAll('\\', '/').split('/').last;
    try {
      if (client.send({
            't': 'file_begin',
            'id': id,
            'name': filename,
            'size': total,
            'credit': true,
          }) !=
          true) {
        throw const FileUploadException('offline', 'Not connected');
      }
      final digestSink = _DigestSink();
      final hasher = sha256.startChunkedConversion(digestSink);
      final handle = await file.open();
      try {
        var offset = 0;
        var granted = total == 0
            ? 0
            : await _nextCredit(id, completer, request: false);
        while (offset < total) {
          if (completer.isCompleted) break;
          if (granted == 0) {
            granted = await _nextCredit(id, completer, request: true);
          }
          if (granted == 0) {
            throw const FileUploadException(
              'credit_required',
              'The PC did not grant upload credit',
            );
          }
          final wanted = math.min(
            granted,
            math.min(_chunkBytes, total - offset),
          );
          final chunk = await handle.read(wanted);
          if (chunk.isEmpty) {
            throw const FileUploadException(
              'incomplete_file',
              'The file changed during upload',
            );
          }
          if (!client.sendBinary(encodeFileChunk(id, chunk))) {
            throw const FileUploadException('offline', 'Disconnected');
          }
          hasher.add(chunk);
          offset += chunk.length;
          granted -= chunk.length;
          onProgress?.call(offset, total);
        }
        hasher.close();
        if (!completer.isCompleted && offset == total) {
          if (!client.send({
            't': 'file_end',
            'id': id,
            'sha256': digestSink.value?.toString() ?? '',
          })) {
            throw const FileUploadException('offline', 'Disconnected');
          }
        }
      } finally {
        await handle.close();
      }
      await completer.future.timeout(const Duration(minutes: 15));
    } finally {
      _pending.remove(id);
      _progress.remove(id);
      _creditBytes.remove(id);
      _creditWaiters.remove(id);
    }
  }

  Future<int> _nextCredit(
    String id,
    Completer<void> completed, {
    required bool request,
  }) async {
    final queued = _creditBytes[id];
    if (queued == null) {
      throw const FileUploadException('cancelled', 'Upload cancelled');
    }
    if (queued.isEmpty) {
      final waiter = Completer<void>();
      _creditWaiters[id] = waiter;
      if (request && !client.send({'t': 'file_credit_request', 'id': id})) {
        _creditWaiters.remove(id);
        throw const FileUploadException('offline', 'Disconnected');
      }
      try {
        await Future.any<void>([waiter.future, completed.future])
            .timeout(const Duration(seconds: 30));
      } on TimeoutException {
        throw const FileUploadException(
          'credit_required',
          'The PC did not grant upload credit',
        );
      } finally {
        if (identical(_creditWaiters[id], waiter)) {
          _creditWaiters.remove(id);
        }
      }
    }
    if (queued.isEmpty) {
      throw const FileUploadException(
        'credit_required',
        'The PC did not grant upload credit',
      );
    }
    return queued.removeAt(0);
  }

  void cancel(String id) {
    client.send({'t': 'file_cancel', 'id': id});
  }

  /// Fail in-flight uploads immediately when the connection drops.
  void abortPending([String message = 'Disconnected']) {
    final error = FileUploadException('offline', message);
    for (final completer in _pending.values) {
      if (!completer.isCompleted) completer.completeError(error);
    }
    for (final waiter in _creditWaiters.values) {
      if (!waiter.isCompleted) waiter.completeError(error);
    }
    _pending.clear();
    _progress.clear();
    _creditBytes.clear();
    _creditWaiters.clear();
  }

  void _onEvent(Map<String, dynamic> event) {
    final id = event['id'];
    if (id is! String) return;
    final completer = _pending[id];
    if (completer == null) return;
    final type = event['t'];
    if (type == 'file_credit') {
      final bytes = event['bytes'];
      if (bytes is int && bytes > 0) {
        _creditBytes[id]?.add(bytes);
        final waiter = _creditWaiters.remove(id);
        if (waiter != null && !waiter.isCompleted) waiter.complete();
      }
    } else if (type == 'file_progress') {
      final bytes = event['bytes'];
      final callback = _progress[id];
      if (bytes is int && callback != null) callback(bytes);
    } else if (type == 'file_ok') {
      _pending.remove(id);
      if (!completer.isCompleted) completer.complete();
    } else if (type == 'error') {
      final error = FileUploadException(
        event['code'] as String? ?? 'internal',
        event['msg'] as String? ?? 'Upload failed',
      );
      final waiter = _creditWaiters.remove(id);
      if (waiter != null && !waiter.isCompleted) waiter.completeError(error);
      _pending.remove(id);
      if (!completer.isCompleted) completer.completeError(error);
    }
  }

  String _nextId() {
    while (true) {
      _counter += 1;
      final id =
          'u${DateTime.now().millisecondsSinceEpoch.toRadixString(36)}'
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
    for (final waiter in _creditWaiters.values) {
      if (!waiter.isCompleted) {
        waiter.completeError(
          const FileUploadException('cancelled', 'Disconnected'),
        );
      }
    }
    _pending.clear();
    _progress.clear();
    _creditBytes.clear();
    _creditWaiters.clear();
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
