import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';

import '../../core/client.dart';
import '../../core/models.dart';

/// A relative vertical scroll rail overlaid on the touchpad's right edge.
///
/// Drag down to scroll the page down (wire `scroll.dy < 0`), drag up to scroll
/// up; direct manipulation is independent of the natural-scrolling setting.
/// Fling momentum decays quickly; touching the rail stops it. The rail never
/// sends `move`, so the PC cursor stays where it is.
class ScrollRail extends StatefulWidget {
  const ScrollRail({
    super.key,
    required this.client,
    required this.settings,
  });

  final DeskClient? client;
  final AppSettings settings;

  @override
  State<ScrollRail> createState() => _ScrollRailState();
}

class _ScrollRailState extends State<ScrollRail> {
  static const double _pixelsPerStep = 14.0;
  static const double _maxThumbTravel = 36.0;

  double _thumbOffset = 0;
  double _pendingSteps = 0;
  double _hapticSteps = 0;
  double _flingVelocity = 0;
  Timer? _flingTimer;

  @override
  void dispose() {
    _flingTimer?.cancel();
    super.dispose();
  }

  void _buzz() {
    if (widget.settings.haptics) {
      unawaited(HapticFeedback.selectionClick());
    }
  }

  /// Positive [steps] means finger moved down => page down => wire `dy < 0`.
  void _sendSteps(double steps) {
    if (steps == 0) return;
    _pendingSteps += steps;
    final whole = _pendingSteps.truncate();
    _pendingSteps -= whole;
    if (whole == 0) return;
    widget.client?.send({'t': 'scroll', 'dx': 0, 'dy': -whole});
    _hapticSteps += whole.abs();
    if (_hapticSteps >= 3) {
      _hapticSteps %= 3;
      _buzz();
    }
  }

  void _stopFling() {
    _flingTimer?.cancel();
    _flingTimer = null;
    _flingVelocity = 0;
  }

  void _startFling(double velocity) {
    if (velocity.abs() < 60) return;
    _stopFling();
    _flingVelocity = velocity;
    _flingTimer = Timer.periodic(const Duration(milliseconds: 16), (timer) {
      _flingVelocity *= 0.92;
      if (_flingVelocity.abs() < 20) {
        timer.cancel();
        _flingTimer = null;
        return;
      }
      final speed = widget.settings.scrollSpeed;
      _sendSteps(_flingVelocity * 0.016 / _pixelsPerStep * speed);
    });
  }

  void _onDragStart(DragStartDetails details) {
    _stopFling();
    _pendingSteps = 0;
    setState(() => _thumbOffset = 0);
  }

  void _onDragUpdate(DragUpdateDetails details) {
    final dy = details.delta.dy;
    setState(() {
      _thumbOffset = (_thumbOffset + dy).clamp(
        -_maxThumbTravel,
        _maxThumbTravel,
      );
    });
    _sendSteps(dy / _pixelsPerStep * widget.settings.scrollSpeed);
  }

  void _onDragEnd(DragEndDetails details) {
    setState(() => _thumbOffset = 0);
    _startFling(details.primaryVelocity ?? 0);
  }

  void _onTap() {
    _stopFling();
    setState(() => _thumbOffset = 0);
    _buzz();
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Semantics(
      label: 'Vertical scroll',
      slider: true,
      onIncrease: () => _sendSteps(3),
      onDecrease: () => _sendSteps(-3),
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: _onTap,
        onVerticalDragStart: _onDragStart,
        onVerticalDragUpdate: _onDragUpdate,
        onVerticalDragEnd: _onDragEnd,
        onVerticalDragCancel: () {
          _stopFling();
          setState(() => _thumbOffset = 0);
        },
        child: SizedBox(
          width: 44,
          child: Stack(
            alignment: Alignment.center,
            children: [
              Positioned(
                left: 17,
                top: 4,
                bottom: 4,
                width: 10,
                child: DecoratedBox(
                  decoration: BoxDecoration(
                    color: Colors.white.withValues(alpha: 0.22),
                    borderRadius: BorderRadius.circular(8),
                  ),
                ),
              ),
              Transform.translate(
                offset: Offset(0, _thumbOffset),
                child: Container(
                  width: 30,
                  height: 68,
                  decoration: BoxDecoration(
                    color: scheme.primary,
                    borderRadius: BorderRadius.circular(16),
                    boxShadow: [
                      BoxShadow(
                        color: Colors.black.withValues(alpha: 0.35),
                        blurRadius: 6,
                        offset: const Offset(0, 2),
                      ),
                    ],
                  ),
                  child: Icon(
                    Icons.unfold_more,
                    size: 20,
                    color: scheme.onPrimary,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
