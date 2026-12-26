import 'dart:async';
import 'dart:io';

import 'package:file_picker/file_picker.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/client.dart';
import '../../core/share_target.dart';
import '../../core/uploader.dart';

class FilesScreen extends StatefulWidget {
  const FilesScreen({
    super.key,
    required this.client,
    required this.available,
    this.sharedFiles = const [],
    this.onSharedFilesConsumed,
    this.onCleanupSharedFile,
  });

  final DeskClient? client;
  final bool available;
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
  });

  final File file;
  final String displayName;
  final bool isSharedTemp;
  int received = 0;
  int? total;
  String status = 'Ready';

  double get progress =>
      total == null || total == 0 ? 0 : received / total!;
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
    }
    if (widget.sharedFiles.isNotEmpty) {
      _ingestSharedFiles();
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
    final result = await FilePicker.pickFiles();
    if (!mounted) return;
    setState(() {
      for (final picked in result) {
        final path = picked.path;
        if (path == null) continue;
        final name = path.replaceAll('\\', '/').split('/').last;
        _tasks.add(_UploadTask(File(path), displayName: name));
      }
    });
  }

  void _removeTask(_UploadTask task) {
    if (_uploading) return;
    setState(() => _tasks.remove(task));
    if (task.isSharedTemp) {
      unawaited(widget.onCleanupSharedFile?.call(task.file.path));
    }
  }

  Future<void> _uploadAll() async {
    final uploader = _uploader;
    if (uploader == null || _uploading) return;
    setState(() => _uploading = true);
    for (final task in List<_UploadTask>.from(_tasks)) {
      if (task.status == 'Saved') continue;
      setState(() => task.status = 'Uploading…');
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
        if (mounted) setState(() => task.status = 'Saved');
        if (task.isSharedTemp) {
          unawaited(widget.onCleanupSharedFile?.call(task.file.path));
        }
      } on FileUploadException catch (error) {
        if (mounted) setState(() => task.status = error.message);
      } on Exception catch (error) {
        if (mounted) setState(() => task.status = error.toString());
      }
    }
    if (mounted) setState(() => _uploading = false);
  }

  @override
  Widget build(BuildContext context) {
    if (!widget.available) {
      return const Center(child: Text('File transfer is unavailable.'));
    }
    return SafeArea(
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.all(12),
            child: Row(
              mainAxisAlignment: MainAxisAlignment.end,
              children: [
                if (_tasks.isNotEmpty) ...[
                  OutlinedButton.icon(
                    onPressed: _uploading ? null : _pick,
                    icon: const Icon(Icons.attach_file),
                    label: const Text('Choose files'),
                  ),
                  const SizedBox(width: 12),
                ],
                FilledButton.icon(
                  onPressed: _tasks.isEmpty ||
                          _uploading ||
                          widget.client == null ||
                          _tasks.every((task) => task.status == 'Saved')
                      ? null
                      : _uploadAll,
                  icon: const Icon(Icons.upload),
                  label: const Text('Upload'),
                ),
              ],
            ),
          ),
          Expanded(
            child: _tasks.isEmpty
                ? Center(
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Text(
                          'Choose one or more files to send to the PC.',
                        ),
                        const SizedBox(height: 12),
                        OutlinedButton.icon(
                          onPressed: _uploading ? null : _pick,
                          icon: const Icon(Icons.attach_file),
                          label: const Text('Choose files'),
                        ),
                      ],
                    ),
                  )
                : ListView.builder(
                    padding: const EdgeInsets.symmetric(horizontal: 12),
                    itemCount: _tasks.length,
                    itemBuilder: (context, index) {
                      final task = _tasks[index];
                      return Card(
                        child: Padding(
                          padding: const EdgeInsets.all(12),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                children: [
                                  Expanded(
                                    child: Text(
                                      task.displayName,
                                      overflow: TextOverflow.ellipsis,
                                    ),
                                  ),
                                  Text(
                                    _size(task.total ?? 0),
                                    style:
                                        Theme.of(context).textTheme.labelSmall,
                                  ),
                                  if (!_uploading)
                                    IconButton(
                                      visualDensity: VisualDensity.compact,
                                      tooltip: 'Remove',
                                      onPressed: () => _removeTask(task),
                                      icon: const Icon(Icons.close, size: 18),
                                    ),
                                ],
                              ),
                              const SizedBox(height: 8),
                              LinearProgressIndicator(value: task.progress),
                              const SizedBox(height: 6),
                              Text(
                                task.status,
                                style: Theme.of(context).textTheme.labelSmall,
                              ),
                            ],
                          ),
                        ),
                      );
                    },
                  ),
          ),
        ],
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
