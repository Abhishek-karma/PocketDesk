import 'dart:async';

/// Minimum text/key messages needed to turn [previousText] into [nextText].
List<Map<String, dynamic>> textDiffMessages(
  String previousText,
  String nextText,
) {
  final previous = previousText.runes.toList();
  final current = nextText.runes.toList();
  var prefix = 0;
  while (prefix < previous.length &&
      prefix < current.length &&
      previous[prefix] == current[prefix]) {
    prefix += 1;
  }
  final messages = <Map<String, dynamic>>[];
  for (var index = 0; index < previous.length - prefix; index += 1) {
    messages.add({'t': 'key', 'k': 'backspace', 'a': 'press'});
  }
  final added = current.sublist(prefix);
  for (var start = 0; start < added.length; start += 256) {
    final end = (start + 256).clamp(0, added.length).toInt();
    messages.add({
      't': 'text',
      's': String.fromCharCodes(added.sublist(start, end)),
    });
  }
  return messages;
}

/// Sends messages in order with a minimum spacing so text/key bursts stay
/// under the server's text bucket (20 msg/s).
class PacedInputQueue {
  PacedInputQueue({
    required this.send,
    required this.canSend,
    required this.onFailed,
    this.interval = const Duration(milliseconds: 55),
  });

  final bool Function(Map<String, dynamic> message) send;
  final bool Function() canSend;
  final void Function() onFailed;
  final Duration interval;
  final List<Map<String, dynamic>> _queue = [];
  Timer? _timer;

  void add(Map<String, dynamic> message) {
    if (!canSend()) return;
    _queue.add(message);
    _pump();
  }

  void addAll(Iterable<Map<String, dynamic>> messages) {
    if (!canSend()) return;
    _queue.addAll(messages);
    _pump();
  }

  void clear() {
    _queue.clear();
    _timer?.cancel();
    _timer = null;
  }

  void _pump() {
    if (_timer != null) return;
    if (!canSend()) {
      _queue.clear();
      return;
    }
    if (_queue.isEmpty) return;
    final message = _queue.removeAt(0);
    if (!send(message)) {
      _queue.clear();
      onFailed();
      return;
    }
    _timer = Timer(interval, () {
      _timer = null;
      _pump();
    });
  }
}
