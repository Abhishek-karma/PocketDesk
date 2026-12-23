import 'dart:async';
import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';

import '../../core/client.dart';
import '../../core/models.dart';

/// Pure scroll-rail maths: fractional step accumulation and fling decay.
class ScrollRailController {
  ScrollRailController({
    this.pixelsPerStep = 14.0,
    this.decayPerFrame = 0.92,
    this.stopVelocity = 20.0,
    this.maxFlingSeconds = 1.2,
  });

  final double pixelsPerStep;
  final double decayPerFrame;
  final double stopVelocity;
  final double maxFlingSeconds;

  double _pendingSteps = 0;
  double _velocity = 0;
  double _flingSeconds = 0;

  /// Positive travel means the finger moved down: page down (`dy < 0`).
  int addTravel(double dy, double speed) {
    _pendingSteps += dy / pixelsPerStep * speed;
    final whole = _pendingSteps.truncate();
    _pendingSteps -= whole;
    return whole;
  }

  void startFling(double velocity) {
    _velocity = velocity;
    _flingSeconds = 0;
  }

  void stop() {
    _velocity = 0;
    _flingSeconds = 0;
    _pendingSteps = 0;
  }

  bool get flinging => _velocity.abs() >= stopVelocity;

  /// Advance one 60 Hz frame. Returns wheel steps to send (0 when stopped).
  int flingStep(double speed, {double dt = 0.016}) {
    if (!flinging) {
      stop();
      return 0;
    }
    _flingSeconds += dt;
    _velocity *= math.pow(decayPerFrame, dt / 0.016).toDouble();
    if (_flingSeconds > maxFlingSeconds || !flinging) {
      stop();
      return 0;
    }
    return addTravel(_velocity * dt, speed);
  }
}

/// A relative vertical scroll rail on the touchpad's right edge.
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
  static const double _maxThumbTravel = 36.0;

  final ScrollRailController _controller = ScrollRailController();
  double _thumbOffset = 0;
  double _hapticSteps = 0;
  Timer? _flingTimer;
  bool _flinging = false;

  @override
  void dispose() {
    _flingTimer?.cancel();
    super.dispose();
  }

  @override
  void didUpdateWidget(covariant ScrollRail oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!widget.settings.scrollRailInertia) _stopFling();
  }

  void _buzz() {
    if (widget.settings.haptics) {
      unawaited(HapticFeedback.selectionClick());
    }
  }

  void _sendSteps(int steps) {
    if (steps == 0) return;
    widget.client?.send({'t': 'scroll', 'dx': 0, 'dy': -steps});
    _hapticSteps += steps.abs();
    if (_hapticSteps >= 3) {
      _hapticSteps %= 3;
      _buzz();
    }
  }

  void _stopFling() {
    _flingTimer?.cancel();
    _flingTimer = null;
    _flinging = false;
    _controller.stop();
  }

  void _startFling(double velocity) {
    if (!widget.settings.scrollRailInertia || velocity.abs() < 60) return;
    _stopFling();
    _controller.startFling(velocity);
    if (!_controller.flinging) return;
    _flinging = true;
    _flingTimer = Timer.periodic(const Duration(milliseconds: 16), (timer) {
      final steps = _controller.flingStep(widget.settings.scrollRailSpeed);
      _sendSteps(steps);
      if (!_controller.flinging) {
        timer.cancel();
        _flingTimer = null;
        _flinging = false;
      }
    });
  }

  void _onDragStart(DragStartDetails details) {
    _stopFling();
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
    _sendSteps(
      _controller.addTravel(dy, widget.settings.scrollRailSpeed),
    );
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
      hint: 'Drag up or down to scroll',
      slider: true,
      onIncrease: () => _sendSteps(3),
      onDecrease: () => _sendSteps(-3),
      child: FocusableActionDetector(
        shortcuts: const <ShortcutActivator, Intent>{
          SingleActivator(LogicalKeyboardKey.arrowDown): _ScrollIntent(3),
          SingleActivator(LogicalKeyboardKey.arrowUp): _ScrollIntent(-3),
        },
        actions: <Type, Action<Intent>>{
          _ScrollIntent: CallbackAction<_ScrollIntent>(
            onInvoke: (intent) {
              _sendSteps(intent.steps);
              return null;
            },
          ),
        },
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
            width: 48,
            child: Stack(
              alignment: Alignment.center,
              children: [
                Positioned(
                  left: 19,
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
                    width: 34,
                    height: 72,
                    decoration: BoxDecoration(
                      color: _flinging ? scheme.secondary : scheme.primary,
                      borderRadius: BorderRadius.circular(18),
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
      ),
    );
  }
}

class _ScrollIntent extends Intent {
  const _ScrollIntent(this.steps);
  final int steps;
}
