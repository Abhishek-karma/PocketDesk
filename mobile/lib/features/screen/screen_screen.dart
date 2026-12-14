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
  });

  final DeskClient? client;
  final bool available;

  @override
  State<ScreenScreen> createState() => _ScreenScreenState();
}

class _ScreenScreenState extends State<ScreenScreen> {
  StreamSubscription<Uint8List>? _framesSubscription;
  StreamSubscription<ScreenInfo>? _infoSubscription;
  Uint8List? _jpeg;
  ScreenInfo? _info;
  int _monitor = 1;
  bool _active = false;

  @override
  void initState() {
    super.initState();
    _attach(widget.client);
  }

  @override
  void didUpdateWidget(covariant ScreenScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.client != widget.client) {
      _attach(widget.client);
      _active = false;
      _jpeg = null;
      _info = null;
    }
  }

  @override
  void dispose() {
    unawaited(_framesSubscription?.cancel());
    unawaited(_infoSubscription?.cancel());
    if (_active) widget.client?.send({'t': 'screen_stop'});
    super.dispose();
  }

  void _attach(DeskClient? client) {
    unawaited(_framesSubscription?.cancel());
    unawaited(_infoSubscription?.cancel());
    _framesSubscription = null;
    _infoSubscription = null;
    if (client == null) return;
    _framesSubscription = client.screenFrames.listen(_onFrame);
    _infoSubscription = client.screenInfos.listen(_onInfo);
  }

  void _onFrame(Uint8List data) {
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

  void _start() {
    final client = widget.client;
    if (client == null) return;
    setState(() {
      _active = true;
      _jpeg = null;
    });
    client.send({
      't': 'screen_start',
      'fps': 15,
      'quality': 60,
      'scale': 0.5,
      'monitor': _monitor,
    });
  }

  void _stop() {
    widget.client?.send({'t': 'screen_stop'});
    setState(() => _active = false);
  }

  void _tap(Offset position, Size size, String button) {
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
                  onPressed: widget.client == null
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
              _active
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
