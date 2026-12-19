import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';

import '../../core/client.dart';
import '../../core/models.dart';
import '../../core/protocol.dart';
import 'screen_controls.dart';
import 'screen_input.dart';
import 'screen_pointer.dart';
import 'screen_system_ui.dart';
import 'screen_viewer.dart';

class ScreenScreen extends StatefulWidget {
  const ScreenScreen({
    super.key,
    required this.client,
    required this.available,
    this.connected = true,
    this.haptics = true,
    this.onFullscreenChanged,
  });

  final DeskClient? client;
  final bool available;
  final bool connected;
  final bool haptics;
  final ValueChanged<bool>? onFullscreenChanged;

  @override
  State<ScreenScreen> createState() => _ScreenScreenState();
}

class _ScreenScreenState extends State<ScreenScreen> {
  StreamSubscription<Uint8List>? _framesSubscription;
  StreamSubscription<ScreenInfo>? _infoSubscription;
  StreamSubscription<Map<String, dynamic>>? _errorSubscription;
  final TransformationController _transform = TransformationController();
  final TextEditingController _textController = TextEditingController();
  final FocusNode _textFocus = FocusNode();
  late final PacedInputQueue _input;
  late final ScreenPointerController _pointer;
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

  bool get _canControl => _active && widget.connected && widget.client != null;

  @override
  void initState() {
    super.initState();
    _input = PacedInputQueue(
      send: (message) => widget.client?.send(message) ?? false,
      canSend: () => _canControl,
      onFailed: _resetTextInput,
    );
    _pointer = ScreenPointerController(
      canControl: () => _canControl,
      controlMode: () => _controlMode,
      sendTapAbs: _sendTapAbs,
      sendPointerAbs: _sendPointerAbs,
      buzz: _buzz,
    );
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
      restoreSystemUi();
    }
    if (clientChanged || connectionChanged || availabilityChanged) {
      _pointer.cancel();
      _resetStreamState(clearInfo: clientChanged || !widget.connected);
    }
  }

  @override
  void dispose() {
    _textController.removeListener(_onTextChanged);
    _textController.dispose();
    _textFocus.dispose();
    _input.clear();
    _pointer.dispose();
    unawaited(_framesSubscription?.cancel());
    unawaited(_infoSubscription?.cancel());
    unawaited(_errorSubscription?.cancel());
    if (_active) widget.client?.send({'t': 'screen_stop'});
    if (_landscape) widget.onFullscreenChanged?.call(false);
    _landscape = false;
    restoreSystemUi();
    _transform.dispose();
    super.dispose();
  }

  Future<void> _toggleLandscape() async {
    final next = !_landscape;
    setState(() => _landscape = next);
    widget.onFullscreenChanged?.call(next);
    await setLandscapeFullscreen(next);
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
    final messages = textDiffMessages(_sentText, next);
    _sentText = next;
    _input.addAll(messages);
  }

  void _resetTextInput() {
    _input.clear();
    _resettingText = true;
    _sentText = '';
    _textController.clear();
    _resettingText = false;
    _textFocus.unfocus();
  }

  void _resetStreamState({bool clearInfo = false}) {
    _resetTextInput();
    _stickyKeys.clear();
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
    _pointer.cancel();
    _resetTextInput();
    _stickyKeys.clear();
    if (_active) widget.client?.send({'t': 'screen_stop'});
    setState(() {
      _active = false;
      _jpeg = null;
      _statusMessage = '';
    });
    if (_landscape) unawaited(_toggleLandscape());
  }

  void _buzz() {
    if (widget.haptics) unawaited(HapticFeedback.selectionClick());
  }

  void _sendTapAbs(Offset local, Size size, String button) {
    if (!_canControl) return;
    final p = normalizeOffset(local, size);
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
    final p = normalizeOffset(local, size);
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
        _input.add({'t': 'hotkey', 'keys': keys});
        setState(_stickyKeys.clear);
        return;
      }
    }
    _input.add({'t': 'key', 'k': key, 'a': 'press'});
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

  void _onShowKeysChanged(bool value) {
    setState(() => _showKeys = value);
    if (value) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _textFocus.requestFocus();
      });
    } else {
      _textFocus.unfocus();
    }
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
              ScreenToolbar(
                canStart: widget.client != null && widget.connected,
                active: _active,
                onToggleShare: _active ? _stop : _start,
                info: info,
                monitor: _monitor,
                onMonitorChanged: (value) {
                  setState(() => _monitor = value);
                  widget.client?.send({'t': 'screen_update', 'monitor': value});
                },
                controlMode: _controlMode,
                onModeChanged: (value) => setState(() => _controlMode = value),
                landscape: _landscape,
                onToggleLandscape: () => unawaited(_toggleLandscape()),
                onResetZoom: () => _transform.value = Matrix4.identity(),
                showKeys: _showKeys,
                onShowKeysChanged: _onShowKeysChanged,
              ),
              const SizedBox(height: 6),
              Expanded(
                child: ScreenViewer(
                  jpeg: _jpeg,
                  aspectRatio: aspect,
                  transform: _transform,
                  controlMode: _controlMode,
                  onSizeChanged: _pointer.setCanvasSize,
                  onPointerDown: _pointer.handleDown,
                  onPointerMove: _pointer.handleMove,
                  onPointerUp: _pointer.handleUp,
                  onPointerCancel: _pointer.handleCancel,
                ),
              ),
              const SizedBox(height: 4),
              Text(
                status,
                style: Theme.of(context).textTheme.labelSmall,
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 6),
              ScreenControlBar(
                canControl: _canControl,
                showKeys: _showKeys,
                onClick: _sendClick,
                onScroll: _sendScroll,
                textController: _textController,
                textFocus: _textFocus,
                onSubmitted: () =>
                    _input.add({'t': 'key', 'k': 'enter', 'a': 'press'}),
                onKey: _sendKey,
                stickyKeys: _stickyKeys,
                onToggleSticky: _toggleSticky,
              ),
            ],
          ),
        ),
      ),
    );
  }
}
