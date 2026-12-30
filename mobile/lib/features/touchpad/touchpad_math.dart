import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

/// Scales a raw pointer delta with optional laptop-style acceleration.
///
/// Slow movements stay close to `sensitivity` for crisp targeting; faster
/// swipes ramp smoothly up to 2.6× so wide/multi-monitor setups are effortless.
(double, double) applyPointerAcceleration(
  double dx,
  double dy, {
  required double sensitivity,
  required bool enabled,
}) {
  if (!enabled) return (dx * sensitivity, dy * sensitivity);
  final speed = math.sqrt(dx * dx + dy * dy);
  if (speed < 1.5) return (dx * sensitivity, dy * sensitivity);
  final factor = (1.0 + (speed - 1.5) * 0.08).clamp(1.0, 2.6);
  final scale = sensitivity * factor;
  return (dx * scale, dy * scale);
}

/// Fractional 2-axis wheel-step accumulator with consistent natural scrolling
/// and light fling momentum matching `ScrollRailController`.
class ScrollStepAccumulator {
  ScrollStepAccumulator({
    this.pixelsPerStep = 14.0,
    this.decayPerFrame = 0.90,
    this.stopVelocity = 24.0,
    this.maxFlingSeconds = 1.0,
  });

  final double pixelsPerStep;
  final double decayPerFrame;
  final double stopVelocity;
  final double maxFlingSeconds;

  double _pendingX = 0;
  double _pendingY = 0;
  double _velX = 0;
  double _velY = 0;
  double _flingSeconds = 0;

  (int, int) addDelta(
    double dx,
    double dy, {
    required double speed,
    required bool natural,
  }) {
    final signX = natural ? -1.0 : 1.0;
    final signY = natural ? -1.0 : 1.0;
    _pendingX += (dx * signX) / pixelsPerStep * speed;
    _pendingY += (dy * signY) / pixelsPerStep * speed;
    final stepX = _pendingX.truncate();
    final stepY = _pendingY.truncate();
    _pendingX -= stepX;
    _pendingY -= stepY;
    return (stepX, stepY);
  }

  void startFling(double vx, double vy) {
    _velX = vx;
    _velY = vy;
    _flingSeconds = 0;
  }

  bool get flinging => math.max(_velX.abs(), _velY.abs()) >= stopVelocity;

  (int, int) flingStep({
    required double speed,
    required bool natural,
    double dt = 0.016,
  }) {
    if (!flinging) {
      stop();
      return (0, 0);
    }
    _flingSeconds += dt;
    final decay = math.pow(decayPerFrame, dt / 0.016).toDouble();
    _velX *= decay;
    _velY *= decay;
    if (_flingSeconds > maxFlingSeconds || !flinging) {
      stop();
      return (0, 0);
    }
    return addDelta(_velX * dt, _velY * dt, speed: speed, natural: natural);
  }

  void resetPending() {
    _pendingX = 0;
    _pendingY = 0;
  }

  void stop() {
    _velX = 0;
    _velY = 0;
    _flingSeconds = 0;
    _pendingX = 0;
    _pendingY = 0;
  }
}

/// Maps a 3-finger swipe vector to a Windows shortcut, or `null` if too short.
List<String>? classifyThreeFingerSwipe(Offset delta, {double threshold = 48.0}) {
  final absX = delta.dx.abs();
  final absY = delta.dy.abs();
  if (math.max(absX, absY) < threshold) return null;
  if (absY >= absX) {
    return delta.dy < 0 ? ['win', 'tab'] : ['win', 'd'];
  }
  return delta.dx < 0 ? ['alt', 'tab'] : ['alt', 'shift', 'tab'];
}
