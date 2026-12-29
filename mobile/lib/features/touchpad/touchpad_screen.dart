import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/client.dart';
import '../../core/models.dart';
import '../../core/theme.dart';
import 'touchpad_controls.dart';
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
                  Expanded(
                    child: _TouchpadSurface(
                      client: widget.client,
                      settings: widget.settings,
                      connected: widget.connected,
                      scrollMode: _scrollMode,
                    ),
                  ),
                  if (widget.settings.scrollRailVisible) ...[
                    const SizedBox(width: PocketDeskSpacing.s8),
                    SizedBox(
                      width: PocketDeskTargets.standard,
                      child: ScrollRail(
                        client: widget.client,
                        settings: widget.settings,
                        connected: widget.connected,
                      ),
                    ),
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

class _TouchpadSurfaceState extends State<_TouchpadSurface> {
  final Map<int, Offset> _pointers = {};
  int _mode = 0; // 0 idle, 1 one finger, 2 two fingers
  Offset _start = Offset.zero;
  Offset _last = Offset.zero;
  DateTime _started = DateTime.now();
  bool _moved = false;
  bool _down = false;
  Timer? _holdTimer;
  double _scrollAccX = 0;
  double _scrollAccY = 0;
  double _zoomAcc = 0;
  double _lastDistance = 0;
  Offset _lastMid = Offset.zero;

  @override
  void dispose() {
    _holdTimer?.cancel();
    if (_down) widget.client?.send({'t': 'up', 'b': 'left'});
    super.dispose();
  }

  @override
  void didUpdateWidget(covariant _TouchpadSurface oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.connected != widget.connected && !widget.connected) {
      if (_down) {
        widget.client?.send({'t': 'up', 'b': 'left'});
        _down = false;
      }
      _holdTimer?.cancel();
      _pointers.clear();
      _mode = 0;
      _moved = false;
    }
  }

  void _sendMove(double dx, double dy) {
    if (!widget.connected || widget.client == null) return;
    final sensitivity = widget.settings.sensitivity;
    _scrollAccX += dx * sensitivity;
    _scrollAccY += dy * sensitivity;
    final mx = _scrollAccX.truncate();
    final my = _scrollAccY.truncate();
    if (mx != 0 || my != 0) {
      widget.client?.send({'t': 'move', 'dx': mx, 'dy': my});
      _scrollAccX -= mx;
      _scrollAccY -= my;
    }
  }

  void _sendScroll(double dx, double dy) {
    if (!widget.connected || widget.client == null) return;
    final speed = widget.settings.scrollSpeed;
    final natural = widget.settings.naturalScrolling;
    final sx = (dx * speed).round();
    final sy = ((natural ? -dy : dy) * speed).round();
    if (sx != 0 || sy != 0) {
      widget.client?.send({'t': 'scroll', 'dx': sx, 'dy': sy});
      _moved = true;
    }
  }

  void _onDown(PointerDownEvent event) {
    if (!widget.connected || widget.client == null) return;
    _pointers[event.pointer] = event.localPosition;
    if (_pointers.length == 1) {
      _finishTwo(false);
      _beginOne(event.localPosition);
    } else if (_pointers.length == 2) {
      _finishOne(false);
      _beginTwo();
    }
  }

  void _beginOne(Offset position) {
    _mode = 1;
    _start = position;
    _last = position;
    _started = DateTime.now();
    _moved = false;
    _down = false;
    _scrollAccX = 0;
    _scrollAccY = 0;
    _holdTimer?.cancel();
    if (!widget.scrollMode) {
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
    _down = true;
    widget.client?.send({'t': 'down', 'b': 'left'});
    _buzz(widget.settings);
  }

  void _beginTwo() {
    _mode = 2;
    final points = _pointers.values.toList();
    if (points.length < 2) return;
    _lastMid = (points[0] + points[1]) / 2;
    _lastDistance = (points[0] - points[1]).distance;
    _started = DateTime.now();
    _moved = false;
    _zoomAcc = 0;
  }

  void _onMove(PointerMoveEvent event) {
    _pointers[event.pointer] = event.localPosition;
    if (_mode == 1 && _pointers.length == 1) {
      final position = event.localPosition;
      final dx = position.dx - _last.dx;
      final dy = position.dy - _last.dy;
      _last = position;
      if (widget.scrollMode) {
        if (dx.abs() >= 1 || dy.abs() >= 1) _sendScroll(dx, dy);
        return;
      }
      if (!_moved && (position - _start).distance > 6) {
        _moved = true;
        _holdTimer?.cancel();
      }
      if (_moved || _down) _sendMove(dx, dy);
      return;
    }
    if (_mode == 2 && _pointers.length >= 2) {
      final points = _pointers.values.toList();
      final mid = (points[0] + points[1]) / 2;
      final distance = (points[0] - points[1]).distance;
      final dx = mid.dx - _lastMid.dx;
      final dy = mid.dy - _lastMid.dy;
      final previousDistance = math.max(1.0, _lastDistance);
      final distanceDelta = distance - previousDistance;
      _lastMid = mid;
      _lastDistance = distance;

      if (distanceDelta.abs() >= 8 && distanceDelta.abs() >= dy.abs()) {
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
        return;
      }
      if (dx.abs() >= 1 || dy.abs() >= 1) _sendScroll(dx, dy);
    }
  }

  void _onUp(PointerUpEvent event) {
    _pointers.remove(event.pointer);
    if (_mode == 1 && _pointers.isEmpty) {
      _finishOne(true);
    } else if (_mode == 2 && _pointers.length < 2) {
      _finishTwo(true);
    }
  }

  void _finishOne(bool allowTap) {
    if (_mode != 1) return;
    _holdTimer?.cancel();
    if (_down) {
      widget.client?.send({'t': 'up', 'b': 'left'});
    } else if (allowTap &&
        !widget.scrollMode &&
        !_moved &&
        DateTime.now().difference(_started).inMilliseconds < 300) {
      widget.client?.send({'t': 'click', 'b': 'left', 'n': 1});
      _buzz(widget.settings);
    }
    _mode = 0;
    _down = false;
    _moved = false;
  }

  void _finishTwo(bool allowTap) {
    if (_mode != 2) return;
    if (allowTap &&
        !_moved &&
        DateTime.now().difference(_started).inMilliseconds < 300) {
      widget.client?.send({'t': 'click', 'b': 'right', 'n': 1});
      _buzz(widget.settings);
    }
    _mode = 0;
    _moved = false;
  }

  void _cancel() {
    _pointers.clear();
    if (_down) widget.client?.send({'t': 'up', 'b': 'left'});
    _mode = 0;
    _down = false;
    _moved = false;
    _holdTimer?.cancel();
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final colors = PocketDeskColors.of(context);
    final label = !widget.connected
        ? 'Not connected — touchpad paused'
        : widget.scrollMode
        ? 'Scroll mode · drag up or down to scroll'
        : 'Touchpad · drag to move, tap to click';
    return Semantics(
      label: widget.connected
          ? (widget.scrollMode
                ? 'Touchpad in scroll mode. Drag with one finger to scroll.'
                : 'Touchpad surface. Drag to move pointer, tap to click, two-finger tap to right click.')
          : 'Touchpad paused while disconnected',
      child: Listener(
        behavior: HitTestBehavior.opaque,
        onPointerDown: _onDown,
        onPointerMove: _onMove,
        onPointerUp: _onUp,
        onPointerCancel: (_) => _cancel(),
        child: Container(
          decoration: BoxDecoration(
            color: colors.touchpadSurface,
            borderRadius: BorderRadius.circular(12),
            border: Border.all(
              color: widget.scrollMode ? scheme.primary : colors.border,
              width: widget.scrollMode ? 2 : 1,
            ),
          ),
          padding: const EdgeInsets.all(PocketDeskSpacing.s16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              if (widget.scrollMode)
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
                    'Scroll mode on',
                    style: TextStyle(
                      fontSize: 14,
                      fontWeight: FontWeight.w500,
                      color: scheme.onPrimaryContainer,
                    ),
                  ),
                )
              else
                const SizedBox.shrink(),
              Text(
                label,
                style: TextStyle(
                  fontSize: 14,
                  color: scheme.onSurfaceVariant,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

void _buzz(AppSettings settings) {
  if (settings.haptics) unawaited(HapticFeedback.selectionClick());
}
