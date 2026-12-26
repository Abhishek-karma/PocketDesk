import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/share_target.dart';

final shareTargetServiceProvider = Provider<ShareTargetService>((ref) {
  final service = ShareTargetService();
  ref.onDispose(() => unawaited(service.dispose()));
  return service;
});

class ShareInboxController extends Notifier<List<SharedFileItem>> {
  StreamSubscription<List<SharedFileItem>>? _subscription;

  @override
  List<SharedFileItem> build() {
    final service = ref.watch(shareTargetServiceProvider);
    _subscription?.cancel();
    _subscription = service.incoming.listen(enqueue);
    ref.onDispose(() => unawaited(_subscription?.cancel()));
    unawaited(_loadInitial(service));
    return const [];
  }

  Future<void> _loadInitial(ShareTargetService service) async {
    final pending = await service.consumePending();
    if (pending.isNotEmpty) enqueue(pending);
  }

  void enqueue(List<SharedFileItem> items) {
    if (items.isEmpty) return;
    final existing = state.map((item) => item.path).toSet();
    final added = [
      for (final item in items)
        if (!existing.contains(item.path)) item,
    ];
    if (added.isEmpty) return;
    state = List<SharedFileItem>.unmodifiable([...state, ...added]);
  }

  void removeByPaths(Iterable<String> paths) {
    final toRemove = paths.toSet();
    if (toRemove.isEmpty) return;
    state = List<SharedFileItem>.unmodifiable([
      for (final item in state)
        if (!toRemove.contains(item.path)) item,
    ]);
  }

  Future<void> cleanupFile(String path) async {
    await ref.read(shareTargetServiceProvider).cleanup(path);
  }
}

final shareInboxProvider =
    NotifierProvider<ShareInboxController, List<SharedFileItem>>(
      ShareInboxController.new,
    );
