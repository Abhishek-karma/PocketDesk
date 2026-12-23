import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:wakelock_plus/wakelock_plus.dart';

import '../../core/client.dart';
import '../../core/models.dart';
import '../../core/protocol.dart';
import 'screen_controls.dart';
import 'screen_input.dart';
import 'screen_loupe.dart';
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
    this.settings = const AppSettings(),
    this.rttMs,
    this.onFullscreenChanged,
    this.onSettingsChanged,
  });

  final DeskClient? client;
  final bool available;
  final bool connected;
  final bool haptics;
  final AppSettings settings;
  final int? rttMs;
  final ValueChanged<bool>? onFullscreenChanged;
  final ValueChanged<AppSettings>? onSettingsChanged;

  @override
  State<ScreenScreen> createState() => _ScreenScreenState();
}

class _ScreenScreenState extends State<ScreenScreen>
    with WidgetsBindingObserver {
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
  bool _manualStop = false;
  bool _resumeOnReconnect = false;
  bool _resumeOnForeground = false;
  Offset? _loupePoint;
  final List<(DateTime, int)> _recentFrames = [];
  DateTime? _lastFrameAt;
  int _droppedFrames = 0;
  int _frameWidth = 0;
  int _frameHeight = 0;
  Timer? _statsTimer;

  bool get _canControl => _active && widget.connected && widget.client != null;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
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
      mapPosition: (local, size) =>
          widget.settings.screenPrecisionLoupe && _controlMode
              ? loupeTarget(local, size)
              : local,
    );
    _textController.addListener(_onTextChanged);
    _attach(widget.client);
    if (widget.settings.screenShowStats) _startStatsTimer();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.hidden ||
        state == AppLifecycleState.detached) {
      if (_active) {
        _resumeOnForeground = true;
        _stopStream(manual: false, keepConnection: true);
      }
    } else if (state == AppLifecycleState.resumed) {
      if (_resumeOnForeground &&
          widget.connected &&
          widget.available &&
          widget.client != null) {
        _resumeOnForeground = false;
        _start();
      }
    }
  }

  @override
  void didUpdateWidget(covariant ScreenScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    final clientChanged = oldWidget.client != widget.client;
    final connectionChanged = oldWidget.connected != widget.connected;
    final availabilityChanged = oldWidget.available != widget.available;
    final settingsChanged = oldWidget.settings.screenShowStats !=
            widget.settings.screenShowStats ||
        oldWidget.settings.screenPrecisionLoupe !=
            widget.settings.screenPrecisionLoupe;
    if (settingsChanged) {
      if (widget.settings.screenShowStats) {
        _startStatsTimer();
      } else {
        _stopStatsTimer();
      }
      if (!widget.settings.screenPrecisionLoupe) _loupePoint = null;
    }
    final streamConfigChanged = oldWidget.settings.screenFps !=
            widget.settings.screenFps ||
        oldWidget.settings.screenQuality != widget.settings.screenQuality ||
        oldWidget.settings.screenScale != widget.settings.screenScale;
    if (clientChanged) {
      _attach(widget.client);
    }
    if (streamConfigChanged && _active && widget.connected) {
      widget.client?.send({
        't': 'screen_update',
        'fps': widget.settings.screenFps,
        'quality': widget.settings.screenQuality,
        'scale': widget.settings.screenScale,
      });
    }
    if (clientChanged || connectionChanged || availabilityChanged) {
      final shouldResume = _active || _resumeOnReconnect;
      if (!widget.connected || !widget.available) {
        if (_active) _resumeOnReconnect = widget.available && !_manualStop;
        _pointer.cancel();
        _stopStream(manual: false, keepConnection: false, sendStop: false);
        if (!widget.available) _resumeOnReconnect = false;
        if (_landscape) {
          _landscape = false;
          widget.onFullscreenChanged?.call(false);
          restoreSystemUi();
        }
        if (clientChanged || !widget.connected) {
          _resetStreamState(clearInfo: clientChanged || !widget.connected);
        }
      } else if (shouldResume && !_manualStop && widget.client != null) {
        _pointer.cancel();
        _resetStreamState(clearInfo: clientChanged);
        _resumeOnReconnect = false;
        _start();
      } else {
        _pointer.cancel();
        _resetStreamState(clearInfo: clientChanged);
      }
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _stopStatsTimer();
    _textController.removeListener(_onTextChanged);
    _textController.dispose();
    _textFocus.dispose();
    _input.clear();
    _pointer.dispose();
    unawaited(_framesSubscription?.cancel());
    unawaited(_infoSubscription?.cancel());
    unawaited(_errorSubscription?.cancel());
    if (_active) widget.client?.send({'t': 'screen_stop'});
    _setWakeLock(false);
    if (_landscape) widget.onFullscreenChanged?.call(false);
    _landscape = false;
    restoreSystemUi();
    _transform.dispose();
    super.dispose();
  }

  void _setWakeLock(bool enabled) {
    unawaited(() async {
      try {
        if (enabled) {
          await WakelockPlus.enable();
        } else {
          await WakelockPlus.disable();
        }
      } catch (_) {
        // Platform may not support the wake lock; streaming still works.
      }
    }());
  }

  void _startStatsTimer() {
    _statsTimer?.cancel();
    _statsTimer = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted && widget.settings.screenShowStats) setState(() {});
    });
  }

  void _stopStatsTimer() {
    _statsTimer?.cancel();
    _statsTimer = null;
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
    _loupePoint = null;
    _recentFrames.clear();
    _lastFrameAt = null;
    _droppedFrames = 0;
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
    if (frame == null) {
      _droppedFrames += 1;
      return;
    }
    final now = DateTime.now();
    _recentFrames.add((now, frame.jpeg.length));
    _recentFrames.removeWhere(
      (entry) => now.difference(entry.$1) > const Duration(seconds: 1),
    );
    _lastFrameAt = now;
    _frameWidth = frame.width;
    _frameHeight = frame.height;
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
      _pointer.cancel();
      _stopStream(manual: false, keepConnection: true, sendStop: false);
      _resetStreamState();
      _statusMessage = message['msg'] is String
          ? message['msg'] as String
          : 'Screen view stopped';
    });
  }

  void _start() {
    final client = widget.client;
    if (client == null || !widget.connected) return;
    final settings = widget.settings;
    final sent = client.send({
      't': 'screen_start',
      'fps': settings.screenFps,
      'quality': settings.screenQuality,
      'scale': settings.screenScale,
      'monitor': _monitor,
    });
    if (!sent) return;
    _manualStop = false;
    _resumeOnReconnect = false;
    _resumeOnForeground = false;
    _setWakeLock(true);
    if (!(_statsTimer?.isActive ?? false) && widget.settings.screenShowStats) {
      _startStatsTimer();
    }
    setState(() {
      _active = true;
      _jpeg = null;
      _statusMessage = '';
      _loupePoint = null;
      _recentFrames.clear();
      _lastFrameAt = null;
      _droppedFrames = 0;
    });
  }

  void _stopStream({
    required bool manual,
    required bool keepConnection,
    bool sendStop = true,
  }) {
    _pointer.cancel();
    _resetTextInput();
    _stickyKeys.clear();
    if (sendStop && _active && keepConnection) {
      widget.client?.send({'t': 'screen_stop'});
    }
    _setWakeLock(false);
    if (manual) {
      _manualStop = true;
      _resumeOnReconnect = false;
      _resumeOnForeground = false;
    }
    if (mounted) {
      setState(() {
        _active = false;
        _jpeg = null;
        _statusMessage = '';
        _loupePoint = null;
        _recentFrames.clear();
        _lastFrameAt = null;
      });
    } else {
      _active = false;
    }
  }

  void _stop() {
    _stopStream(manual: true, keepConnection: true);
    if (_landscape) unawaited(_toggleLandscape());
  }

  void _buzz() {
    if (widget.haptics) unawaited(HapticFeedback.selectionClick());
  }

  void _updateLoupe(Offset local, Size size) {
    if (!widget.settings.screenPrecisionLoupe || !_controlMode) return;
    final point = loupeTarget(local, size);
    if (_loupePoint != point) setState(() => _loupePoint = point);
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

  void _updateSettings(AppSettings next) {
    widget.onSettingsChanged?.call(next);
  }

  void _onPresetChanged(String preset) {
    final next = widget.settings.applyPreset(preset);
    _updateSettings(next);
    if (_active && widget.connected) {
      widget.client?.send({
        't': 'screen_update',
        'fps': next.screenFps,
        'quality': next.screenQuality,
        'scale': next.screenScale,
      });
    }
  }

  String _statsText() {
    final now = DateTime.now();
    final idle = _lastFrameAt == null ||
        now.difference(_lastFrameAt!) > const Duration(seconds: 1);
    final info = _info;
    final width = _frameWidth > 0 ? _frameWidth : (info?.sw ?? 0);
    final height = _frameHeight > 0 ? _frameHeight : (info?.sh ?? 0);
    final rtt = widget.rttMs == null ? '—' : '${widget.rttMs} ms';
    if (idle) {
      return 'idle · $width×$height · $rtt · dropped $_droppedFrames';
    }
    final bytes = _recentFrames.fold<int>(0, (sum, e) => sum + e.$2);
    final fps = _recentFrames.length;
    final kbps = (bytes * 8 / 1000).round();
    return '$fps fps · $kbps kbps · $width×$height · $rtt'
        ' · dropped $_droppedFrames';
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
    final status = _statusMessage;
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
                onModeChanged: (value) => setState(() {
                  _controlMode = value;
                  _loupePoint = null;
                }),
                landscape: _landscape,
                onToggleLandscape: () => unawaited(_toggleLandscape()),
                onResetZoom: () => _transform.value = Matrix4.identity(),
                showKeys: _showKeys,
                onShowKeysChanged: _onShowKeysChanged,
                preset: widget.settings.screenPreset,
                onPresetChanged: _onPresetChanged,
                loupe: widget.settings.screenPrecisionLoupe,
                onLoupeChanged: (value) => _updateSettings(
                  widget.settings.copyWith(screenPrecisionLoupe: value),
                ),
                stats: widget.settings.screenShowStats,
                onStatsChanged: (value) => _updateSettings(
                  widget.settings.copyWith(screenShowStats: value),
                ),
              ),
              if (widget.settings.screenShowStats && _active) ...[
                const SizedBox(height: 4),
                Text(
                  _statsText(),
                  style: Theme.of(context).textTheme.labelSmall,
                ),
              ],
              const SizedBox(height: 6),
              Expanded(
                child: ScreenViewer(
                  jpeg: _jpeg,
                  aspectRatio: aspect,
                  transform: _transform,
                  controlMode: _controlMode,
                  loupeEnabled:
                      widget.settings.screenPrecisionLoupe && _active,
                  loupePoint: _loupePoint,
                  onSizeChanged: _pointer.setCanvasSize,
                  onPointerDown: (event, size) {
                    _updateLoupe(event.localPosition, size);
                    _pointer.handleDown(event, size);
                  },
                  onPointerMove: (event, size) {
                    _updateLoupe(event.localPosition, size);
                    _pointer.handleMove(event, size);
                  },
                  onPointerUp: (event, size) {
                    _pointer.handleUp(event, size);
                    if (!widget.settings.screenPrecisionLoupe) {
                      _loupePoint = null;
                    }
                  },
                  onPointerCancel: _pointer.handleCancel,
                ),
              ),
              if (status.isNotEmpty) ...[
                const SizedBox(height: 4),
                Text(
                  status,
                  style: Theme.of(context).textTheme.labelSmall,
                  textAlign: TextAlign.center,
                ),
              ],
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
