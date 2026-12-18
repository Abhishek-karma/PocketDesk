import 'dart:async';
import 'dart:typed_data';

import 'package:material_ui/material_ui.dart';

import '../../core/client.dart';
import '../../core/models.dart';
import '../../core/protocol.dart';

class ScreenScreen extends StatefulWidget {
  const ScreenScreen({
    super.key,
    required this.client,
    required this.available,
    this.connected = true,
  });

  final DeskClient? client;
  final bool available;
  final bool connected;

  @override
  State<ScreenScreen> createState() => _ScreenScreenState();
}

class _ScreenScreenState extends State<ScreenScreen> {
  StreamSubscription<Uint8List>? _framesSubscription;
  StreamSubscription<ScreenInfo>? _infoSubscription;
  StreamSubscription<Map<String, dynamic>>? _errorSubscription;
  Uint8List? _jpeg;
  ScreenInfo? _info;
  int _monitor = 1;
  bool _active = false;
  String _statusMessage = '';

  @override
  void initState() {
    super.initState();
    _attach(widget.client);
  }

  @override
  void didUpdateWidget(covariant ScreenScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    final clientChanged = oldWidget.client != widget.client;
    final connectionChanged = oldWidget.connected != widget.connected;
    final availabilityChanged = oldWidget.available != widget.available;
    if (clientChanged) {
      _attach(widget.client);
    }
    if (clientChanged || connectionChanged || availabilityChanged) {
      // Reset after a reconnect or stream error: the new server connection has
      // no streamer, so the UI must go back to "Share screen" and stop sending
      // tap_abs until the user starts a fresh stream.
      _resetStreamState(clearInfo: clientChanged || !widget.connected);
    }
  }

  @override
  void dispose() {
    unawaited(_framesSubscription?.cancel());
    unawaited(_infoSubscription?.cancel());
    unawaited(_errorSubscription?.cancel());
    if (_active) widget.client?.send({'t': 'screen_stop'});
    super.dispose();
  }

  void _resetStreamState({bool clearInfo = false}) {
    _active = false;
    _jpeg = null;
    _statusMessage = '';
    if (clearInfo) {
      _info = null;
      _monitor = 1;
    }
  }

  void _attach(DeskClient? client) {
    unawaited(_framesSubscription?.cancel());
    unawaited(_infoSubscription?.cancel());
    unawaited(_errorSubscription?.cancel());
    _framesSubscription = null;
    _infoSubscription = null;
    _errorSubscription = null;
    if (client == null) return;
    _framesSubscription = client.screenFrames.listen(_onFrame);
    _infoSubscription = client.screenInfos.listen(_onInfo);
    _errorSubscription = client.serverErrors.listen(_onServerError);
  }

  void _onFrame(Uint8List data) {
    if (!_active || !widget.connected) return;
    final frame = decodeScreenFrame(data);
    if (frame == null) return;
    if (!mounted) return;
    setState(() => _jpeg = Uint8List.fromList(frame.jpeg));
    widget.client?.ackScreen(frame.sequence);
  }

  void _onInfo(ScreenInfo info) {
    if (!mounted) return;
    setState(() {
      _info = info;
      if (_monitor > info.monitors) _monitor = 1;
    });
  }

  void _onServerError(Map<String, dynamic> message) {
    final code = message['code'];
    if (code != 'not_available' && code != 'internal') return;
    if (!mounted) return;
    setState(() {
      _resetStreamState();
      _statusMessage = message['msg'] is String
          ? message['msg'] as String
          : 'Screen view stopped';
    });
  }

  void _start() {
    final client = widget.client;
    if (client == null || !widget.connected) return;
    final sent = client.send({
      't': 'screen_start',
      'fps': 15,
      'quality': 60,
      'scale': 0.5,
      'monitor': _monitor,
    });
    if (!sent) return;
    setState(() {
      _active = true;
      _jpeg = null;
      _statusMessage = '';
    });
  }

  void _stop() {
    if (_active) widget.client?.send({'t': 'screen_stop'});
    setState(() {
      _active = false;
      _jpeg = null;
      _statusMessage = '';
    });
  }

  void _tap(Offset position, Size size, String button) {
    if (!_active || !widget.connected) return;
    if (size.width <= 0 || size.height <= 0) return;
    final x = (position.dx / size.width).clamp(0.0, 1.0);
    final y = (position.dy / size.height).clamp(0.0, 1.0);
    widget.client?.send({
      't': 'tap_abs',
      'x': x,
      'y': y,
      'b': button,
    });
  }

  @override
  Widget build(BuildContext context) {
    if (!widget.available) {
      return const Center(
        child: Padding(
          padding: EdgeInsets.all(24),
          child: Text('Screen capture is not available on this PC.'),
        ),
      );
    }
    final info = _info;
    final aspect = info != null && info.sh > 0 ? info.sw / info.sh : 16 / 9;
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.all(8),
        child: Column(
          children: [
            Row(
              children: [
                FilledButton.icon(
                  onPressed: widget.client == null || !widget.connected
                      ? null
                      : (_active ? _stop : _start),
                  icon: Icon(_active ? Icons.stop : Icons.play_arrow),
                  label: Text(_active ? 'Stop' : 'Share screen'),
                ),
                const SizedBox(width: 12),
                if (info != null && info.monitors > 1)
                  DropdownButton<int>(
                    value: _monitor,
                    items: [
                      for (var index = 1; index <= info.monitors; index += 1)
                        DropdownMenuItem(
                          value: index,
                          child: Text('Monitor $index'),
                        ),
                    ],
                    onChanged: (value) {
                      if (value == null) return;
                      setState(() => _monitor = value);
                      widget.client?.send({
                        't': 'screen_update',
                        'monitor': value,
                      });
                    },
                  ),
                const Spacer(),
                if (info != null)
                  Text('${info.mw}×${info.mh}',
                      style: Theme.of(context).textTheme.labelSmall),
              ],
            ),
            const SizedBox(height: 6),
            Expanded(
              child: Container(
                decoration: BoxDecoration(
                  color: Colors.black,
                  borderRadius: BorderRadius.circular(12),
                ),
                clipBehavior: Clip.antiAlias,
                child: InteractiveViewer(
                  minScale: 1,
                  maxScale: 4,
                  child: AspectRatio(
                    aspectRatio: aspect,
                    child: LayoutBuilder(
                      builder: (context, constraints) {
                        return GestureDetector(
                          behavior: HitTestBehavior.opaque,
                          onTapDown: (details) => _tap(
                            details.localPosition,
                            constraints.biggest,
                            'left',
                          ),
                          onLongPressStart: (details) => _tap(
                            details.localPosition,
                            constraints.biggest,
                            'right',
                          ),
                          child: _jpeg == null
                              ? const Center(
                                  child: Text(
                                    'Press Share screen',
                                    style: TextStyle(color: Colors.white70),
                                  ),
                                )
                              : Image.memory(
                                  _jpeg!,
                                  fit: BoxFit.fill,
                                  gaplessPlayback: true,
                                  filterQuality: FilterQuality.low,
                                ),
                        );
                      },
                    ),
                  ),
                ),
              ),
            ),
            const SizedBox(height: 4),
            Text(
              _statusMessage.isNotEmpty
                  ? _statusMessage
                  : _active
                      ? 'Tap to click · long-press for right click · pinch to zoom locally'
                      : 'Screen is not being shared',
              style: Theme.of(context).textTheme.labelSmall,
              textAlign: TextAlign.center,
            ),
          ],
        ),
      ),
    );
  }
}
