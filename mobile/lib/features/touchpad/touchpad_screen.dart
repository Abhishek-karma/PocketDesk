import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/client.dart';
import '../../core/models.dart';
import '../../core/theme.dart';
import 'touchpad_controls.dart';
import 'touchpad_math.dart';
import 'touchpad_rail.dart';

class TouchpadScreen extends StatefulWidget {
  const TouchpadScreen({
    super.key,
    required this.client,
    required this.settings,
    this.connected = true,
    this.onOpenKeys,
  });

  final DeskClient? client;
  final AppSettings settings;
  final bool connected;
  final VoidCallback? onOpenKeys;

  @override
  State<TouchpadScreen> createState() => _TouchpadScreenState();
}

class _TouchpadScreenState extends State<TouchpadScreen> {
  bool _scrollMode = false;

  void _click(String button) {
    if (!widget.connected || widget.client == null) return;
    widget.client?.send({'t': 'click', 'b': button, 'n': 1});
    _buzz(widget.settings);
  }

  void _sendHotkey(List<String> keys) {
    if (!widget.connected || widget.client == null) return;
    widget.client?.send({'t': 'hotkey', 'keys': keys});
    _buzz(widget.settings);
  }

  @override
  Widget build(BuildContext context) {
    final enabled = widget.connected && widget.client != null;
    final rail = widget.settings.scrollRailVisible
        ? SizedBox(
            width: PocketDeskTargets.standard,
            child: ScrollRail(
              client: widget.client,
              settings: widget.settings,
              connected: widget.connected,
            ),
          )
        : null;
    final surface = Expanded(
      child: _TouchpadSurface(
        client: widget.client,
        settings: widget.settings,
        connected: widget.connected,
        scrollMode: _scrollMode,
      ),
    );
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(
          PocketDeskSpacing.s8,
          PocketDeskSpacing.s8,
          PocketDeskSpacing.s8,
          PocketDeskSpacing.s16,
        ),
        child: Column(
          children: [
            Expanded(
              child: Row(
                children: [
                  if (rail != null && widget.settings.scrollRailOnLeft) ...[
                    rail,
                    const SizedBox(width: PocketDeskSpacing.s8),
                  ],
                  surface,
                  if (rail != null && !widget.settings.scrollRailOnLeft) ...[
                    const SizedBox(width: PocketDeskSpacing.s8),
                    rail,
                  ],
                ],
              ),
            ),
            const SizedBox(height: PocketDeskSpacing.s8),
            ControlQuickActionsRow(enabled: enabled, onHotkey: _sendHotkey),
            const SizedBox(height: PocketDeskSpacing.s8),
            IntrinsicHeight(
              child: ControlPrimaryRow(
                enabled: enabled,
                scrollMode: _scrollMode,
                onLeftClick: () => _click('left'),
                onRightClick: () => _click('right'),
                onOpenKeyboard: widget.onOpenKeys,
                onToggleScroll: () {
                  setState(() => _scrollMode = !_scrollMode);
                  _buzz(widget.settings);
                },
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _TouchpadSurface extends StatefulWidget {
  const _TouchpadSurface({
    required this.client,
    required this.settings,
    this.connected = true,
    this.scrollMode = false,
  });

  final DeskClient? client;
  final AppSettings settings;
  final bool connected;
  final bool scrollMode;

  @override
  State<_TouchpadSurface> createState() => _TouchpadSurfaceState();
}

class _TouchpadSurfaceState extends State<_TouchpadSurface>
    with WidgetsBindingObserver {
  static const _doubleTapWindow = Duration(milliseconds: 210);
  static const _doubleTapSlop = 28.0;
  // Coalesce pointer moves to at most 100 messages/s (within 60-120/s).
  static const _moveFlushInterval = Duration(milliseconds: 10);

  final Map<int, Offset> _pointers = {};
  final Set<int> _ignoredPointers = {};
  final ScrollStepAccumulator _scroller = ScrollStepAccumulator();
  int _mode = 0; // 0 idle, 1 one finger, 2 two fingers, 3 three fingers
  int _twoIntent = 0; // 0 undecided, 1 scroll, 2 pinch-zoom
  Offset _start = Offset.zero;
  Offset _last = Offset.zero;
  Offset _lastMid = Offset.zero;
  Offset _twoStartMid = Offset.zero;
  Offset _threeStartMid = Offset.zero;
  Offset _lastTapPos = Offset.zero;
  DateTime _started = DateTime.now();
  DateTime _lastMoveTime = DateTime.now();
  bool _moved = false;
  bool _down = false;
  bool _dragLocked = false;
  bool _threeFired = false;
  double _moveAccX = 0;
  double _moveAccY = 0;
  int _queuedMoveX = 0;
  int _queuedMoveY = 0;
  double _zoomAcc = 0;
  double _lastDistance = 0;
  double _twoStartDistance = 0;
  double _scrollVelX = 0;
  double _scrollVelY = 0;
  Timer? _holdTimer;
  Timer? _tapTimer;
  Timer? _flingTimer;
  Timer? _moveTimer;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state != AppLifecycleState.resumed) {
      _flushPendingTap();
      _stopFling();
      _releaseDrag();
      _resetGesture();
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _flushMove();
    _flushPendingTap();
    _holdTimer?.cancel();
    _stopFling();
    if (_down || _dragLocked) widget.client?.send({'t': 'up', 'b': 'left'});
    super.dispose();
  }

  @override
  void didUpdateWidget(covariant _TouchpadSurface oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.connected != widget.connected && !widget.connected) {
      _clearPendingMove();
      _tapTimer?.cancel();
      _tapTimer = null;
      _stopFling();
      _releaseDrag();
      _resetGesture();
    }
  }

  void _releaseDrag() {
    final wasHeld = _down || _dragLocked;
    if (wasHeld) _flushMove();
    _down = false;
    _dragLocked = false;
    if (wasHeld) widget.client?.send({'t': 'up', 'b': 'left'});
    if (mounted) setState(() {});
  }

  void _resetGesture() {
    _holdTimer?.cancel();
    _clearPendingMove();
    _pointers.clear();
    _ignoredPointers.clear();
    _mode = 0;
    _twoIntent = 0;
    _moved = false;
    _threeFired = false;
  }

  void _stopFling() {
    _flingTimer?.cancel();
    _flingTimer = null;
    _scroller.stop();
    _scrollVelX = 0;
    _scrollVelY = 0;
  }

  void _flushPendingTap() {
    if (_tapTimer == null) return;
    _tapTimer!.cancel();
    _tapTimer = null;
    if (widget.connected && widget.client != null) {
      _flushMove();
      widget.client!.send({'t': 'click', 'b': 'left', 'n': 1});
      _buzz(widget.settings);
    }
  }

  void _toggleDragLock() {
    if (!widget.connected || widget.client == null) return;
    _flushPendingTap();
    if (_dragLocked || _down) {
      _releaseDrag();
    } else {
      _flushMove();
      setState(() => _dragLocked = true);
      widget.client!.send({'t': 'down', 'b': 'left'});
    }
    _buzz(widget.settings);
  }

  void _sendMove(double dx, double dy) {
    if (!widget.connected || widget.client == null) return;
    final (ax, ay) = applyPointerAcceleration(
      dx,
      dy,
      sensitivity: widget.settings.sensitivity,
      enabled: widget.settings.pointerAcceleration,
    );
    _moveAccX += ax;
    _moveAccY += ay;
    final mx = _moveAccX.truncate();
    final my = _moveAccY.truncate();
    if (mx != 0 || my != 0) {
      _moveAccX -= mx;
      _moveAccY -= my;
      _queuedMoveX += mx;
      _queuedMoveY += my;
      _scheduleMoveFlush();
    }
  }

  void _scheduleMoveFlush() {
    if (_moveTimer != null) return;
    _moveTimer = Timer(_moveFlushInterval, _flushMove);
  }

  void _flushMove() {
    _moveTimer?.cancel();
    _moveTimer = null;
    final dx = _queuedMoveX;
    final dy = _queuedMoveY;
    _queuedMoveX = 0;
    _queuedMoveY = 0;
    if (dx == 0 && dy == 0) return;
    if (!widget.connected || widget.client == null) return;
    widget.client!.send({
      't': 'move',
      'dx': dx.clamp(-32768, 32767),
      'dy': dy.clamp(-32768, 32767),
    });
  }

  void _clearPendingMove() {
    _moveTimer?.cancel();
    _moveTimer = null;
    _queuedMoveX = 0;
    _queuedMoveY = 0;
  }

  void _sendScroll(double dx, double dy) {
    if (!widget.connected || widget.client == null) return;
    final now = DateTime.now();
    final dt = math.max(
      0.008,
      now.difference(_lastMoveTime).inMicroseconds / 1e6,
    );
    _lastMoveTime = now;
    _scrollVelX = _scrollVelX * 0.5 + (dx / dt) * 0.5;
    _scrollVelY = _scrollVelY * 0.5 + (dy / dt) * 0.5;
    final (sx, sy) = _scroller.addDelta(
      dx,
      dy,
      speed: widget.settings.scrollSpeed,
      natural: widget.settings.naturalScrolling,
    );
    if (sx != 0 || sy != 0) {
      _flushMove();
      widget.client!.send({'t': 'scroll', 'dx': sx, 'dy': sy});
      _moved = true;
    }
  }

  void _startFling() {
    if (!widget.settings.scrollRailInertia) return;
    _scroller.startFling(_scrollVelX, _scrollVelY);
    if (!_scroller.flinging) return;
    _flingTimer?.cancel();
    _flingTimer = Timer.periodic(const Duration(milliseconds: 16), (timer) {
      if (!widget.connected || widget.client == null || !_scroller.flinging) {
        _stopFling();
        return;
      }
      final (sx, sy) = _scroller.flingStep(
        speed: widget.settings.scrollSpeed,
        natural: widget.settings.naturalScrolling,
      );
      if (sx != 0 || sy != 0) {
        widget.client!.send({'t': 'scroll', 'dx': sx, 'dy': sy});
      }
    });
  }

  Offset _midpoint(List<Offset> points) {
    var x = 0.0;
    var y = 0.0;
    for (final p in points) {
      x += p.dx;
      y += p.dy;
    }
    return Offset(x / points.length, y / points.length);
  }

  void _onDown(PointerDownEvent event) {
    if (!widget.connected || widget.client == null) return;
    _flushMove();
    _stopFling();
    // Palm rejection: extra fingers never drop an active hold/drag lock.
    if ((_down || _dragLocked) && _pointers.isNotEmpty) {
      _ignoredPointers.add(event.pointer);
      return;
    }
    _pointers[event.pointer] = event.localPosition;
    if (_pointers.length == 1) {
      _beginOne(event.localPosition);
    } else if (_pointers.length == 2) {
      _flushPendingTap();
      _holdTimer?.cancel();
      _beginTwo();
    } else if (_pointers.length == 3) {
      _flushPendingTap();
      _holdTimer?.cancel();
      _mode = 3;
      _threeFired = false;
      _threeStartMid = _midpoint(_pointers.values.toList());
      _started = DateTime.now();
    }
  }

  void _beginOne(Offset position) {
    _mode = 1;
    _start = position;
    _last = position;
    _started = DateTime.now();
    _lastMoveTime = _started;
    _moved = false;
    _down = false;
    _moveAccX = 0;
    _moveAccY = 0;
    _scrollVelX = 0;
    _scrollVelY = 0;
    _scroller.resetPending();
    _holdTimer?.cancel();
    if (!widget.scrollMode && !_dragLocked) {
      _holdTimer = Timer(const Duration(milliseconds: 350), _beginHold);
    }
  }

  void _beginHold() {
    if (!widget.connected ||
        widget.client == null ||
        _mode != 1 ||
        _moved ||
        _down ||
        widget.scrollMode) {
      return;
    }
    _flushPendingTap();
    _flushMove();
    setState(() => _down = true);
    widget.client!.send({'t': 'down', 'b': 'left'});
    _buzz(widget.settings);
  }

  void _beginTwo() {
    _mode = 2;
    _twoIntent = 0;
    final points = _pointers.values.toList();
    if (points.length < 2) return;
    _lastMid = _midpoint(points);
    _twoStartMid = _lastMid;
    _lastDistance = (points[0] - points[1]).distance;
    _twoStartDistance = _lastDistance;
    _started = DateTime.now();
    _lastMoveTime = _started;
    _moved = false;
    _zoomAcc = 0;
    _scrollVelX = 0;
    _scrollVelY = 0;
    _scroller.resetPending();
  }

  void _onMove(PointerMoveEvent event) {
    if (_ignoredPointers.contains(event.pointer)) return;
    _pointers[event.pointer] = event.localPosition;
    if (_mode == 1 && _pointers.length == 1) {
      final position = event.localPosition;
      final dx = position.dx - _last.dx;
      final dy = position.dy - _last.dy;
      _last = position;
      if (widget.scrollMode) {
        if (dx.abs() >= 0.5 || dy.abs() >= 0.5) _sendScroll(dx, dy);
        return;
      }
      if (!_moved && (position - _start).distance > 6) {
        _moved = true;
        _holdTimer?.cancel();
      }
      if (_moved || _down || _dragLocked) _sendMove(dx, dy);
      return;
    }
    if (_mode == 2 && _pointers.length >= 2) {
      final points = _pointers.values.take(2).toList();
      final mid = _midpoint(points);
      final distance = (points[0] - points[1]).distance;
      final dx = mid.dx - _lastMid.dx;
      final dy = mid.dy - _lastMid.dy;
      final previousDistance = math.max(1.0, _lastDistance);
      _lastMid = mid;
      _lastDistance = distance;

      if (_twoIntent == 0) {
        final totalDistDelta = (distance - _twoStartDistance).abs();
        final totalScrollMag = math.max(
          (mid.dx - _twoStartMid.dx).abs(),
          (mid.dy - _twoStartMid.dy).abs(),
        );
        if (totalDistDelta >= 14 && totalDistDelta > totalScrollMag * 1.2) {
          _twoIntent = 2;
        } else if (totalScrollMag >= 8) {
          _twoIntent = 1;
        }
      }
      if (_twoIntent == 2) {
        _moved = true;
        _zoomAcc += math.log(distance / previousDistance);
        if (_zoomAcc.abs() >= 0.12) {
          final steps = (_zoomAcc / 0.12).truncate().clamp(-10, 10).toInt();
          if (steps != 0) {
            widget.client?.send({'t': 'zoom', 'd': steps});
            _zoomAcc -= steps * 0.12;
            _buzz(widget.settings);
          }
        }
      } else if (_twoIntent == 1 && (dx.abs() >= 0.5 || dy.abs() >= 0.5)) {
        _sendScroll(dx, dy);
      }
      return;
    }
    if (_mode == 3 && !_threeFired && _pointers.length >= 3) {
      final delta = _midpoint(_pointers.values.toList()) - _threeStartMid;
      final hotkey = classifyThreeFingerSwipe(delta);
      if (hotkey != null) {
        _threeFired = true;
        _moved = true;
        _flushMove();
        widget.client?.send({'t': 'hotkey', 'keys': hotkey});
        _buzz(widget.settings);
      }
    }
  }

  void _onUp(PointerUpEvent event) {
    if (_ignoredPointers.remove(event.pointer)) return;
    _pointers.remove(event.pointer);
    if (_mode == 1 && _pointers.isEmpty) {
      _finishOne(true);
    } else if (_mode == 2 && _pointers.length < 2) {
      _finishTwo(true);
    } else if (_mode == 3 && _pointers.isEmpty) {
      if (!_threeFired &&
          DateTime.now().difference(_started).inMilliseconds < 350) {
        _flushMove();
        widget.client?.send({'t': 'click', 'b': 'middle', 'n': 1});
        _buzz(widget.settings);
      }
      _mode = 0;
      _moved = false;
      _threeFired = false;
    }
  }

  void _finishOne(bool allowTap) {
    if (_mode != 1) return;
    _holdTimer?.cancel();
    _flushMove();
    final elapsed = DateTime.now().difference(_started).inMilliseconds;
    if (_down) {
      setState(() => _down = false);
      if (!_dragLocked) widget.client?.send({'t': 'up', 'b': 'left'});
    } else if (allowTap && _dragLocked && !_moved && elapsed < 300) {
      _releaseDrag();
    } else if (allowTap && widget.scrollMode && _moved) {
      _startFling();
    } else if (allowTap && !widget.scrollMode && !_moved && elapsed < 300) {
      if (_tapTimer != null && (_start - _lastTapPos).distance <= _doubleTapSlop) {
        _tapTimer!.cancel();
        _tapTimer = null;
        widget.client?.send({'t': 'click', 'b': 'left', 'n': 2});
        _buzz(widget.settings);
      } else {
        _flushPendingTap();
        _lastTapPos = _start;
        _tapTimer = Timer(_doubleTapWindow, () {
          _tapTimer = null;
          if (widget.connected && widget.client != null) {
            widget.client!.send({'t': 'click', 'b': 'left', 'n': 1});
            _buzz(widget.settings);
          }
        });
      }
    }
    _mode = 0;
    _moved = false;
  }

  void _finishTwo(bool allowTap) {
    if (_mode != 2) return;
    _flushMove();
    if (allowTap && _twoIntent == 1) {
      _startFling();
    } else if (allowTap &&
        !_moved &&
        DateTime.now().difference(_started).inMilliseconds < 300) {
      widget.client?.send({'t': 'click', 'b': 'right', 'n': 1});
      _buzz(widget.settings);
    }
    _mode = 0;
    _twoIntent = 0;
    _moved = false;
  }

  void _cancel() {
    _stopFling();
    _releaseDrag();
    _resetGesture();
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final colors = PocketDeskColors.of(context);
    final dragging = _down || _dragLocked;
    final label = !widget.connected
        ? 'Not connected — touchpad paused'
        : _dragLocked
        ? 'Drag locked · tap to drop'
        : _down
        ? 'Dragging · lift to drop'
        : widget.scrollMode
        ? 'Scroll mode · drag to scroll'
        : 'Touchpad · drag, tap, double-tap, 2-finger scroll, 3-finger switch';
    return Semantics(
      label: widget.connected
          ? 'Touchpad surface. Drag to move, tap to click, double-tap to double-click, two-finger scroll or pinch, three-finger tap for middle click or swipe to switch apps.'
          : 'Touchpad paused while disconnected',
      child: Container(
        decoration: BoxDecoration(
          color: colors.touchpadSurface,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(
            color: (widget.scrollMode || dragging)
                ? scheme.primary
                : colors.border,
            width: (widget.scrollMode || dragging) ? 2 : 1,
          ),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(
                PocketDeskSpacing.s16,
                PocketDeskSpacing.s8,
                PocketDeskSpacing.s8,
                0,
              ),
              child: Wrap(
                alignment: WrapAlignment.spaceBetween,
                crossAxisAlignment: WrapCrossAlignment.center,
                spacing: PocketDeskSpacing.s8,
                runSpacing: PocketDeskSpacing.s4,
                children: [
                  if (widget.scrollMode || dragging)
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: PocketDeskSpacing.s8,
                        vertical: PocketDeskSpacing.s4,
                      ),
                      decoration: BoxDecoration(
                        color: scheme.primaryContainer,
                        borderRadius: BorderRadius.circular(6),
                      ),
                      child: Text(
                        _dragLocked
                            ? 'Drag locked'
                            : _down
                            ? 'Dragging'
                            : 'Scroll mode on',
                        style: TextStyle(
                          fontSize: 14,
                          fontWeight: FontWeight.w500,
                          color: scheme.onPrimaryContainer,
                        ),
                      ),
                    ),
                  FilterChip(
                    avatar: Icon(
                      _dragLocked ? Icons.lock : Icons.pan_tool_outlined,
                      size: 16,
                    ),
                    label: const Text('Drag lock'),
                    selected: _dragLocked,
                    onSelected: widget.connected
                        ? (_) => _toggleDragLock()
                        : null,
                  ),
                ],
              ),
            ),
            Expanded(
              child: Listener(
                behavior: HitTestBehavior.opaque,
                onPointerDown: _onDown,
                onPointerMove: _onMove,
                onPointerUp: _onUp,
                onPointerCancel: (_) => _cancel(),
                child: Padding(
                  padding: const EdgeInsets.all(PocketDeskSpacing.s16),
                  child: Align(
                    alignment: Alignment.bottomLeft,
                    child: Text(
                      label,
                      style: TextStyle(
                        fontSize: 14,
                        color: scheme.onSurfaceVariant,
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

void _buzz(AppSettings settings) {
  if (settings.haptics) unawaited(HapticFeedback.selectionClick());
}
