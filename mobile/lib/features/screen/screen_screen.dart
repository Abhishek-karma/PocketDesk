import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';

import '../../core/client.dart';
import '../../core/models.dart';
import '../../core/protocol.dart';

class ScreenScreen extends StatefulWidget {
  const ScreenScreen({
    super.key,
    required this.client,
    required this.available,
    this.connected = true,
    this.onFullscreenChanged,
  });

  final DeskClient? client;
  final bool available;
  final bool connected;
  final ValueChanged<bool>? onFullscreenChanged;

  @override
  State<ScreenScreen> createState() => _ScreenScreenState();
}

class _ScreenScreenState extends State<ScreenScreen> {
  static const _quickKeys = <String>[
    'esc',
    'tab',
    'enter',
    'backspace',
    'left',
    'up',
    'down',
    'right',
  ];

  StreamSubscription<Uint8List>? _framesSubscription;
  StreamSubscription<ScreenInfo>? _infoSubscription;
  StreamSubscription<Map<String, dynamic>>? _errorSubscription;
  final TransformationController _transform = TransformationController();
  final TextEditingController _textController = TextEditingController();
  final FocusNode _textFocus = FocusNode();
  Uint8List? _jpeg;
  ScreenInfo? _info;
  int _monitor = 1;
  bool _active = false;
  bool _controlMode = true;
  bool _showKeys = false;
  bool _landscape = false;
  String _statusMessage = '';
  String _sentText = '';
  bool _resettingText = false;
  final Set<String> _stickyKeys = {};

  // Raw pointer state for Control mode drag/tap/long-press.
  final Map<int, Offset> _touches = {};
  int? _primaryPointer;
  Offset? _dragStart;
  Offset? _lastPointer;
  bool _dragMoved = false;
  bool _dragging = false;
  bool _longPressed = false;
  Timer? _longTimer;
  Size _canvasSize = Size.zero;

  bool get _canControl => _active && widget.connected && widget.client != null;

  @override
  void initState() {
    super.initState();
    _textController.addListener(_onTextChanged);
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
    if ((connectionChanged || availabilityChanged) && _landscape) {
      _landscape = false;
      widget.onFullscreenChanged?.call(false);
      _restoreSystemUi();
    }
    if (clientChanged || connectionChanged || availabilityChanged) {
      _cancelPointer();
      _resetStreamState(clearInfo: clientChanged || !widget.connected);
    }
  }

  @override
  void dispose() {
    _textController.removeListener(_onTextChanged);
    _textController.dispose();
    _textFocus.dispose();
    _cancelPointer();
    _longTimer?.cancel();
    unawaited(_framesSubscription?.cancel());
    unawaited(_infoSubscription?.cancel());
    unawaited(_errorSubscription?.cancel());
    if (_active) widget.client?.send({'t': 'screen_stop'});
    if (_landscape) widget.onFullscreenChanged?.call(false);
    _landscape = false;
    _restoreSystemUi();
    _transform.dispose();
    super.dispose();
  }

  void _restoreSystemUi() {
    unawaited(SystemChrome.setEnabledSystemUIMode(SystemUiMode.edgeToEdge));
    unawaited(
      SystemChrome.setPreferredOrientations(const [DeviceOrientation.portraitUp]),
    );
  }

  Future<void> _toggleLandscape() async {
    final next = !_landscape;
    setState(() => _landscape = next);
    widget.onFullscreenChanged?.call(next);
    if (next) {
      await SystemChrome.setPreferredOrientations(const [
        DeviceOrientation.landscapeLeft,
        DeviceOrientation.landscapeRight,
      ]);
      await SystemChrome.setEnabledSystemUIMode(SystemUiMode.immersiveSticky);
    } else {
      await SystemChrome.setEnabledSystemUIMode(SystemUiMode.edgeToEdge);
      await SystemChrome.setPreferredOrientations(const [
        DeviceOrientation.portraitUp,
      ]);
    }
  }

  void _onTextChanged() {
    if (_resettingText) return;
    if (!_textController.value.composing.isCollapsed) return;
    _syncTextFromField();
  }

  void _syncTextFromField() {
    if (!_canControl) return;
    final next = _textController.text;
    if (next == _sentText) return;
    final previous = _sentText.runes.toList();
    final current = next.runes.toList();
    var prefix = 0;
    while (prefix < previous.length &&
        prefix < current.length &&
        previous[prefix] == current[prefix]) {
      prefix += 1;
    }
    _sentText = next;
    for (var index = 0; index < previous.length - prefix; index += 1) {
      widget.client?.send({'t': 'key', 'k': 'backspace', 'a': 'press'});
    }
    final added = current.sublist(prefix);
    for (var start = 0; start < added.length; start += 256) {
      final end = (start + 256).clamp(0, added.length).toInt();
      widget.client?.send({
        't': 'text',
        's': String.fromCharCodes(added.sublist(start, end)),
      });
    }
  }

  void _resetTextInput() {
    _resettingText = true;
    _sentText = '';
    _textController.clear();
    _resettingText = false;
    _textFocus.unfocus();
  }

  void _resetStreamState({bool clearInfo = false}) {
    _resetTextInput();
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
    _cancelPointer();
    _resetTextInput();
    if (_active) widget.client?.send({'t': 'screen_stop'});
    setState(() {
      _active = false;
      _jpeg = null;
      _statusMessage = '';
    });
    if (_landscape) unawaited(_toggleLandscape());
  }

  void _buzz() {
    unawaited(HapticFeedback.selectionClick());
  }

  Offset? _normalize(Offset local, Size size) {
    if (size.width <= 0 || size.height <= 0) return null;
    return Offset(
      (local.dx / size.width).clamp(0.0, 1.0),
      (local.dy / size.height).clamp(0.0, 1.0),
    );
  }

  void _sendTapAbs(Offset local, Size size, String button) {
    if (!_canControl) return;
    final p = _normalize(local, size);
    if (p == null) return;
    widget.client?.send({'t': 'tap_abs', 'x': p.dx, 'y': p.dy, 'b': button});
  }

  void _sendPointerAbs(
    String action,
    Offset local,
    Size size, {
    String? button,
  }) {
    if (!_canControl) return;
    final p = _normalize(local, size);
    if (p == null) return;
    final message = <String, dynamic>{
      't': 'pointer_abs',
      'a': action,
      'x': p.dx,
      'y': p.dy,
    };
    if (button != null) message['b'] = button;
    widget.client?.send(message);
  }

  void _cancelPointer() {
    _longTimer?.cancel();
    _longTimer = null;
    if (_dragging && _lastPointer != null) {
      _sendPointerAbs('up', _lastPointer!, _canvasSize, button: 'left');
    }
    _dragging = false;
    _dragMoved = false;
    _longPressed = false;
    _primaryPointer = null;
    _dragStart = null;
    _lastPointer = null;
    _touches.clear();
  }

  void _onPointerDown(PointerDownEvent event, Size size) {
    if (!_controlMode || !_canControl) return;
    if (_touches.isNotEmpty) {
      // A second finger starts a pinch: release any drag so no button sticks.
      _cancelPointer();
      return;
    }
    _canvasSize = size;
    _touches[event.pointer] = event.localPosition;
    _primaryPointer = event.pointer;
    _dragStart = event.localPosition;
    _lastPointer = event.localPosition;
    _dragMoved = false;
    _dragging = false;
    _longPressed = false;
    _longTimer?.cancel();
    final pointer = event.pointer;
    final start = event.localPosition;
    _longTimer = Timer(const Duration(milliseconds: 500), () {
      if (_primaryPointer != pointer ||
          _dragMoved ||
          _longPressed ||
          !_canControl) {
        return;
      }
      _longPressed = true;
      _sendTapAbs(start, size, 'right');
      _buzz();
    });
  }

  void _onPointerMove(PointerMoveEvent event, Size size) {
    if (!_controlMode || !_touches.containsKey(event.pointer)) return;
    _touches[event.pointer] = event.localPosition;
    if (_touches.length != 1 || event.pointer != _primaryPointer) return;
    final start = _dragStart;
    if (start == null) return;
    final position = event.localPosition;
    if (!_dragMoved && (position - start).distance > 8) {
      _dragMoved = true;
      _dragging = true;
      _longTimer?.cancel();
      _sendPointerAbs('down', start, size, button: 'left');
      _sendPointerAbs('move', position, size);
    } else if (_dragMoved) {
      _sendPointerAbs('move', position, size);
    }
    _lastPointer = position;
  }

  void _onPointerUp(PointerUpEvent event, Size size) {
    _longTimer?.cancel();
    final wasPrimary = event.pointer == _primaryPointer;
    _touches.remove(event.pointer);
    if (!_controlMode) return;
    if (wasPrimary && _touches.isEmpty) {
      if (_dragging) {
        _sendPointerAbs('up', event.localPosition, size, button: 'left');
      } else if (!_dragMoved && !_longPressed && _canControl) {
        _sendTapAbs(event.localPosition, size, 'left');
        _buzz();
      }
      _dragging = false;
      _dragMoved = false;
      _longPressed = false;
      _primaryPointer = null;
      _dragStart = null;
      _lastPointer = null;
    } else if (_touches.isEmpty) {
      _dragging = false;
      _dragMoved = false;
      _primaryPointer = null;
      _dragStart = null;
      _lastPointer = null;
    }
  }

  void _onPointerCancel(PointerCancelEvent event) {
    _longTimer?.cancel();
    _touches.remove(event.pointer);
    if (_touches.isEmpty) _cancelPointer();
  }

  void _sendClick(String button) {
    if (!_canControl) return;
    widget.client?.send({'t': 'click', 'b': button, 'n': 1});
    _buzz();
  }

  void _sendScroll(int dy) {
    if (!_canControl) return;
    widget.client?.send({'t': 'scroll', 'dx': 0, 'dy': dy});
    _buzz();
  }

  void _sendKey(String key) {
    if (!_canControl) return;
    if (_stickyKeys.isNotEmpty) {
      final keys = [..._stickyKeys, key];
      if (keys.length <= 4) {
        widget.client?.send({'t': 'hotkey', 'keys': keys});
        setState(_stickyKeys.clear);
        return;
      }
    }
    widget.client?.send({'t': 'key', 'k': key, 'a': 'press'});
  }

  void _toggleSticky(String key) {
    if (!_canControl) return;
    setState(() {
      if (_stickyKeys.contains(key)) {
        _stickyKeys.remove(key);
      } else if (_stickyKeys.length < 3) {
        _stickyKeys.add(key);
      }
    });
  }

  Widget _toolbar(BuildContext context, ScreenInfo? info) {
    final canStart = widget.client != null && widget.connected;
    return Wrap(
      spacing: 6,
      runSpacing: 4,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        FilledButton.icon(
          onPressed: canStart ? (_active ? _stop : _start) : null,
          icon: Icon(_active ? Icons.stop : Icons.play_arrow, size: 18),
          label: Text(_active ? 'Stop' : 'Share screen'),
        ),
        if (info != null && info.monitors > 1)
          DropdownButton<int>(
            value: _monitor,
            items: [
              for (var index = 1; index <= info.monitors; index += 1)
                DropdownMenuItem(value: index, child: Text('M$index')),
            ],
            onChanged: (value) {
              if (value == null) return;
              setState(() => _monitor = value);
              widget.client?.send({'t': 'screen_update', 'monitor': value});
            },
          ),
        ChoiceChip(
          label: const Text('Control'),
          selected: _controlMode,
          onSelected: (_) => setState(() => _controlMode = true),
        ),
        ChoiceChip(
          label: const Text('View'),
          selected: !_controlMode,
          onSelected: (_) => setState(() => _controlMode = false),
        ),
        IconButton(
          tooltip: _landscape ? 'Portrait' : 'Rotate to landscape',
          onPressed: _active ? _toggleLandscape : null,
          icon: Icon(_landscape ? Icons.screen_lock_portrait : Icons.screen_rotation),
        ),
        IconButton(
          tooltip: 'Reset zoom',
          onPressed: () => _transform.value = Matrix4.identity(),
          icon: const Icon(Icons.fit_screen),
        ),
        FilterChip(
          label: const Text('Keys'),
          selected: _showKeys,
          onSelected: (value) {
            setState(() => _showKeys = value);
            if (value) {
              WidgetsBinding.instance.addPostFrameCallback((_) {
                if (mounted) _textFocus.requestFocus();
              });
            } else {
              _textFocus.unfocus();
            }
          },
        ),
        if (info != null)
          Text(
            '${info.mw}×${info.mh}',
            style: Theme.of(context).textTheme.labelSmall,
          ),
      ],
    );
  }

  Widget _controlBar(BuildContext context) {
    return Column(
      children: [
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceEvenly,
          children: [
            for (final (label, button) in const [
              ('Left', 'left'),
              ('Middle', 'middle'),
              ('Right', 'right'),
            ])
              Expanded(
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 3),
                  child: FilledButton.tonal(
                    onPressed: _canControl ? () => _sendClick(button) : null,
                    child: Text(label),
                  ),
                ),
              ),
            IconButton(
              tooltip: 'Scroll up',
              onPressed: _canControl ? () => _sendScroll(3) : null,
              icon: const Icon(Icons.keyboard_arrow_up),
            ),
            IconButton(
              tooltip: 'Scroll down',
              onPressed: _canControl ? () => _sendScroll(-3) : null,
              icon: const Icon(Icons.keyboard_arrow_down),
            ),
          ],
        ),
        if (_showKeys) ...[
          const SizedBox(height: 6),
          TextField(
            controller: _textController,
            focusNode: _textFocus,
            enabled: _canControl,
            maxLines: 1,
            textInputAction: TextInputAction.send,
            onSubmitted: (_) {
              if (_canControl) {
                widget.client?.send({'t': 'key', 'k': 'enter', 'a': 'press'});
              }
            },
            decoration: const InputDecoration(
              hintText: 'Tap to open phone keyboard',
              prefixIcon: Icon(Icons.keyboard, size: 20),
              isDense: true,
              border: OutlineInputBorder(),
              contentPadding: EdgeInsets.symmetric(horizontal: 8, vertical: 8),
            ),
          ),
          const SizedBox(height: 4),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: [
                for (final key in _quickKeys)
                  Padding(
                    padding: const EdgeInsets.only(right: 4),
                    child: OutlinedButton(
                      style: OutlinedButton.styleFrom(
                        padding: const EdgeInsets.symmetric(horizontal: 8),
                        minimumSize: const Size(0, 34),
                        tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                      ),
                      onPressed: _canControl ? () => _sendKey(key) : null,
                      child: Text(key == 'backspace' ? 'Bksp' : key),
                    ),
                  ),
                for (final mod in const ['ctrl', 'alt', 'shift', 'win'])
                  Padding(
                    padding: const EdgeInsets.only(right: 4),
                    child: FilterChip(
                      label: Text(mod),
                      selected: _stickyKeys.contains(mod),
                      onSelected: (_) => _toggleSticky(mod),
                    ),
                  ),
              ],
            ),
          ),
        ],
      ],
    );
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
    final status = _statusMessage.isNotEmpty
        ? _statusMessage
        : _active
            ? (_controlMode
                ? 'Tap = click · drag = select/move · long-press = right click'
                : 'View mode: pan/pinch the image only')
            : 'Screen is not being shared';
    return PopScope(
      canPop: !_landscape,
      onPopInvokedWithResult: (didPop, result) {
        if (!didPop && _landscape) unawaited(_toggleLandscape());
      },
      child: SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(8),
          child: Column(
            children: [
              _toolbar(context, info),
              const SizedBox(height: 6),
              Expanded(
                child: Container(
                  decoration: BoxDecoration(
                    color: Colors.black,
                    borderRadius: BorderRadius.circular(12),
                  ),
                  clipBehavior: Clip.antiAlias,
                  child: InteractiveViewer(
                    transformationController: _transform,
                    minScale: 1,
                    maxScale: 4,
                    panEnabled: !_controlMode,
                    scaleEnabled: true,
                    child: Center(
                      child: AspectRatio(
                        aspectRatio: aspect,
                        child: LayoutBuilder(
                          builder: (context, constraints) {
                            final size = constraints.biggest;
                            _canvasSize = size;
                            return Listener(
                              behavior: HitTestBehavior.opaque,
                              onPointerDown: (event) =>
                                  _onPointerDown(event, size),
                              onPointerMove: (event) =>
                                  _onPointerMove(event, size),
                              onPointerUp: (event) => _onPointerUp(event, size),
                              onPointerCancel: _onPointerCancel,
                              child: _jpeg == null
                                  ? const Center(
                                      child: Text(
                                        'Press Share screen',
                                        style:
                                            TextStyle(color: Colors.white70),
                                      ),
                                    )
                                  : ClipRect(
                                      child: Image.memory(
                                        _jpeg!,
                                        fit: BoxFit.contain,
                                        gaplessPlayback: true,
                                        filterQuality: FilterQuality.low,
                                      ),
                                    ),
                            );
                          },
                        ),
                      ),
                    ),
                  ),
                ),
              ),
              const SizedBox(height: 4),
              Text(
                status,
                style: Theme.of(context).textTheme.labelSmall,
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 6),
              _controlBar(context),
            ],
          ),
        ),
      ),
    );
  }
}
