import 'dart:async';

import 'package:material_ui/material_ui.dart';

Offset? normalizeOffset(Offset local, Size size) {
  if (size.width <= 0 || size.height <= 0) return null;
  return Offset(
    (local.dx / size.width).clamp(0.0, 1.0),
    (local.dy / size.height).clamp(0.0, 1.0),
  );
}

/// Turns raw Control-mode pointer events into tap_abs/pointer_abs messages.
class ScreenPointerController {
  ScreenPointerController({
    required this.canControl,
    required this.controlMode,
    required this.sendTapAbs,
    required this.sendPointerAbs,
    required this.buzz,
    this.mapPosition,
  });

  final bool Function() canControl;
  final bool Function() controlMode;
  final void Function(Offset local, Size size, String button) sendTapAbs;
  final void Function(
    String action,
    Offset local,
    Size size, {
    String? button,
  }) sendPointerAbs;
  final VoidCallback buzz;

  /// Optional crosshair mapping (precision loupe) applied to every pointer.
  final Offset Function(Offset local, Size size)? mapPosition;

  Offset _map(Offset local, Size size) =>
      mapPosition?.call(local, size) ?? local;

  final Map<int, Offset> _touches = {};
  int? _primaryPointer;
  Offset? _dragStart;
  Offset? _lastPointer;
  bool _dragMoved = false;
  bool _dragging = false;
  bool _longPressed = false;
  Timer? _longTimer;
  Size _canvasSize = Size.zero;

  void setCanvasSize(Size size) => _canvasSize = size;

  void cancel() {
    _longTimer?.cancel();
    _longTimer = null;
    if (_dragging && _lastPointer != null) {
      sendPointerAbs('up', _lastPointer!, _canvasSize, button: 'left');
    }
    _dragging = false;
    _dragMoved = false;
    _longPressed = false;
    _primaryPointer = null;
    _dragStart = null;
    _lastPointer = null;
    _touches.clear();
  }

  void handleDown(PointerDownEvent event, Size size) {
    if (!controlMode() || !canControl()) return;
    if (_touches.isNotEmpty) {
      // A second finger starts a pinch: release any drag so no button sticks.
      cancel();
      return;
    }
    _canvasSize = size;
    final local = _map(event.localPosition, size);
    _touches[event.pointer] = local;
    _primaryPointer = event.pointer;
    _dragStart = local;
    _lastPointer = local;
    _dragMoved = false;
    _dragging = false;
    _longPressed = false;
    _longTimer?.cancel();
    final pointer = event.pointer;
    final start = local;
    _longTimer = Timer(const Duration(milliseconds: 500), () {
      if (_primaryPointer != pointer ||
          _dragMoved ||
          _longPressed ||
          !canControl()) {
        return;
      }
      _longPressed = true;
      sendTapAbs(start, size, 'right');
      buzz();
    });
  }

  void handleMove(PointerMoveEvent event, Size size) {
    if (!controlMode() || !_touches.containsKey(event.pointer)) return;
    final position = _map(event.localPosition, size);
    _touches[event.pointer] = position;
    if (_touches.length != 1 || event.pointer != _primaryPointer) return;
    final start = _dragStart;
    if (start == null) return;
    if (!_dragMoved && (position - start).distance > 8) {
      _dragMoved = true;
      _dragging = true;
      _longTimer?.cancel();
      sendPointerAbs('down', start, size, button: 'left');
      sendPointerAbs('move', position, size);
    } else if (_dragMoved) {
      sendPointerAbs('move', position, size);
    }
    _lastPointer = position;
  }

  void handleUp(PointerUpEvent event, Size size) {
    _longTimer?.cancel();
    final wasPrimary = event.pointer == _primaryPointer;
    _touches.remove(event.pointer);
    if (!controlMode()) return;
    if (wasPrimary && _touches.isEmpty) {
      final local = _map(event.localPosition, size);
      if (_dragging) {
        sendPointerAbs('up', local, size, button: 'left');
      } else if (!_dragMoved && !_longPressed && canControl()) {
        sendTapAbs(local, size, 'left');
        buzz();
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

  void handleCancel(PointerCancelEvent event) {
    _longTimer?.cancel();
    _touches.remove(event.pointer);
    if (_touches.isEmpty) cancel();
  }

  void dispose() {
    cancel();
    _longTimer?.cancel();
    _longTimer = null;
  }
}
