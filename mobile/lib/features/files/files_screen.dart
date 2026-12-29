import 'dart:async';
import 'dart:io';

import 'package:file_picker/file_picker.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/client.dart';
import '../../core/share_target.dart';
import '../../core/theme.dart';
import '../../core/uploader.dart';

class FilesScreen extends StatefulWidget {
  const FilesScreen({
    super.key,
    required this.client,
    required this.available,
    this.connected = true,
    this.sharedFiles = const [],
    this.onSharedFilesConsumed,
    this.onCleanupSharedFile,
  });

  final DeskClient? client;
  final bool available;
  final bool connected;
  final List<SharedFileItem> sharedFiles;
  final ValueChanged<List<String>>? onSharedFilesConsumed;
  final Future<void> Function(String path)? onCleanupSharedFile;

  @override
  State<FilesScreen> createState() => _FilesScreenState();
}

class _UploadTask {
  _UploadTask(
    this.file, {
    required this.displayName,
    this.total,
    this.isSharedTemp = false,
    this.pendingAutoUpload = false,
  });

  final File file;
  final String displayName;
  final bool isSharedTemp;
  bool pendingAutoUpload;
  int received = 0;
  int? total;
  String status = 'Ready';
  bool failed = false;

  double get progress => total == null || total == 0 ? 0 : received / total!;
}

class _FilesScreenState extends State<FilesScreen> {
  FileUploader? _uploader;
  final List<_UploadTask> _tasks = [];
  bool _uploading = false;

  @override
  void initState() {
    super.initState();
    _attach(widget.client);
    _ingestSharedFiles();
  }

  @override
  void didUpdateWidget(covariant FilesScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.client != widget.client) {
      unawaited(_uploader?.dispose());
      _attach(widget.client);
    } else if (oldWidget.connected && !widget.connected && _uploading) {
      _uploader?.abortPending();
    }
    if (widget.sharedFiles.isNotEmpty) {
      _ingestSharedFiles();
    }
    if (!oldWidget.connected &&
        widget.connected &&
        widget.available &&
        !_uploading &&
        widget.client != null &&
        _tasks.any((task) => task.pendingAutoUpload && task.status != 'Saved')) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) unawaited(_uploadAll(autoOnly: true));
      });
    }
  }

  @override
  void dispose() {
    unawaited(_uploader?.dispose());
    super.dispose();
  }

  void _attach(DeskClient? client) {
    _uploader = client == null ? null : FileUploader(client);
  }

  void _ingestSharedFiles() {
    final incoming = widget.sharedFiles;
    if (incoming.isEmpty) return;
    final known = _tasks.map((task) => task.file.path).toSet();
    final consumedPaths = <String>[];
    for (final item in incoming) {
      consumedPaths.add(item.path);
      if (known.contains(item.path)) continue;
      _tasks.add(
        _UploadTask(
          File(item.path),
          displayName: item.name,
          total: item.size,
          isSharedTemp: true,
        ),
      );
      known.add(item.path);
    }
    final callback = widget.onSharedFilesConsumed;
    if (callback != null && consumedPaths.isNotEmpty) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) callback(consumedPaths);
      });
    }
  }

  Future<void> _pick() async {
    List<PlatformFile> result;
    try {
      result = await FilePicker.pickFiles();
    } catch (_) {
      return;
    }
    if (!mounted || result.isEmpty) return;
    final startNow = widget.connected && widget.client != null && !_uploading;
    setState(() {
      for (final picked in result) {
        final path = picked.path;
        if (path == null) continue;
        final name = path.replaceAll('\\', '/').split('/').last;
        final task = _UploadTask(
          File(path),
          displayName: name,
          pendingAutoUpload: true,
        );
        if (!widget.connected) {
          task.status = 'Waiting to reconnect…';
        }
        _tasks.add(task);
      }
    });
    if (startNow) {
      await _uploadAll(autoOnly: true);
    }
  }

  void _removeTask(_UploadTask task) {
    if (_uploading) return;
    setState(() => _tasks.remove(task));
    if (task.isSharedTemp) {
      unawaited(widget.onCleanupSharedFile?.call(task.file.path));
    }
  }

  String _readableError(FileUploadException error) {
    return switch (error.code) {
      'forbidden' => 'Blocked file type. Enable executable uploads on the PC to allow it.',
      'too_large' => 'File is too large for the PC limit or remaining disk space.',
      'checksum_mismatch' => 'File did not match checksum. Try sending it again.',
      'offline' => 'Not connected to your PC. Reconnect and try again.',
      _ => error.message,
    };
  }

  Future<void> _uploadAll({bool autoOnly = false}) async {
    final uploader = _uploader;
    if (uploader == null || _uploading || !widget.connected) return;
    setState(() => _uploading = true);
    for (final task in List<_UploadTask>.from(_tasks)) {
      if (task.status == 'Saved') continue;
      if (autoOnly && !task.pendingAutoUpload) continue;
      task.pendingAutoUpload = false;
      setState(() {
        task.status = 'Uploading…';
        task.failed = false;
      });
      try {
        await uploader.upload(
          task.file,
          name: task.displayName,
          onProgress: (received, total) {
            if (!mounted) return;
            setState(() {
              task.received = received;
              task.total = total;
            });
          },
        );
        if (mounted) {
          setState(() {
            task.status = 'Saved';
            task.failed = false;
          });
        }
        if (task.isSharedTemp) {
          unawaited(widget.onCleanupSharedFile?.call(task.file.path));
        }
      } on FileUploadException catch (error) {
        if (mounted) {
          setState(() {
            task.status = _readableError(error);
            task.failed = true;
          });
        }
      } on Exception catch (error) {
        if (mounted) {
          setState(() {
            task.status = 'Upload failed. $error';
            task.failed = true;
          });
        }
      }
    }
    if (mounted) setState(() => _uploading = false);
  }

  @override
  Widget build(BuildContext context) {
    if (!widget.available) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(PocketDeskSpacing.s24),
          child: Text(
            'File transfer is unavailable on this PC.',
            style: Theme.of(context).textTheme.bodyMedium,
            textAlign: TextAlign.center,
          ),
        ),
      );
    }

    final colors = PocketDeskColors.of(context);
    final hasReady = _tasks.any((task) => task.status != 'Saved');
    final canUpload =
        hasReady && !_uploading && widget.client != null && widget.connected;

    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.all(PocketDeskSpacing.s16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            FilledButton.icon(
              style: FilledButton.styleFrom(
                minimumSize: const Size(
                  double.infinity,
                  PocketDeskTargets.remote,
                ),
              ),
              onPressed: _uploading ? null : _pick,
              icon: const Icon(Icons.upload_file_outlined, size: 22),
              label: const Text('Send files'),
            ),
            if (hasReady) ...[
              const SizedBox(height: PocketDeskSpacing.s8),
              OutlinedButton.icon(
                style: OutlinedButton.styleFrom(
                  minimumSize: const Size(
                    double.infinity,
                    PocketDeskTargets.standard,
                  ),
                ),
                onPressed: canUpload ? _uploadAll : null,
                icon: const Icon(Icons.arrow_upward, size: 20),
                label: Text(
                  _uploading
                      ? 'Uploading…'
                      : widget.connected
                      ? 'Upload queued files'
                      : 'Waiting to reconnect…',
                ),
              ),
            ],
            const SizedBox(height: PocketDeskSpacing.s24),
            Text('Transfers', style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: PocketDeskSpacing.s8),
            const Divider(),
            Expanded(
              child: _tasks.isEmpty
                  ? Center(
                      child: Padding(
                        padding: const EdgeInsets.all(PocketDeskSpacing.s24),
                        child: Text(
                          'No files yet. Files are saved to Received on your PC.',
                          style: Theme.of(context).textTheme.bodySmall,
                          textAlign: TextAlign.center,
                        ),
                      ),
                    )
                  : ListView.separated(
                      itemCount: _tasks.length,
                      separatorBuilder: (_, _) => const Divider(),
                      itemBuilder: (context, index) {
                        final task = _tasks[index];
                        final statusColor = task.failed
                            ? colors.statusDangerFg
                            : task.status == 'Saved'
                            ? colors.statusOkFg
                            : Theme.of(context).colorScheme.onSurfaceVariant;
                        return Padding(
                          padding: const EdgeInsets.symmetric(
                            vertical: PocketDeskSpacing.s16,
                          ),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                children: [
                                  Expanded(
                                    child: Text(
                                      task.displayName,
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: Theme.of(
                                        context,
                                      ).textTheme.bodyMedium,
                                    ),
                                  ),
                                  if ((task.total ?? 0) > 0) ...[
                                    const SizedBox(
                                      width: PocketDeskSpacing.s8,
                                    ),
                                    Text(
                                      _size(task.total!),
                                      style: Theme.of(
                                        context,
                                      ).textTheme.bodySmall,
                                    ),
                                  ],
                                  if (!_uploading)
                                    IconButton(
                                      tooltip: 'Remove',
                                      onPressed: () => _removeTask(task),
                                      icon: const Icon(Icons.close, size: 20),
                                    ),
                                ],
                              ),
                              const SizedBox(height: PocketDeskSpacing.s8),
                              LinearProgressIndicator(
                                value: task.progress,
                                minHeight: 6,
                                borderRadius: BorderRadius.circular(3),
                              ),
                              const SizedBox(height: PocketDeskSpacing.s8),
                              Text(
                                task.status,
                                style: TextStyle(
                                  fontSize: 14,
                                  fontWeight: task.failed
                                      ? FontWeight.w500
                                      : FontWeight.w400,
                                  color: statusColor,
                                ),
                              ),
                            ],
                          ),
                        );
                      },
                    ),
            ),
          ],
        ),
      ),
    );
  }

  String _size(int bytes) {
    if (bytes <= 0) return '';
    var value = bytes.toDouble();
    for (final unit in ['B', 'KB', 'MB', 'GB']) {
      if (value < 1024 || unit == 'GB') {
        return unit == 'B'
            ? '${value.toStringAsFixed(0)} $unit'
            : '${value.toStringAsFixed(1)} $unit';
      }
      value /= 1024;
    }
    return '';
  }
}
