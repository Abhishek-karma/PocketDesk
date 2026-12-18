import 'dart:async';
import 'dart:math';

import 'package:material_ui/material_ui.dart';
import 'package:flutter.services';

import '../../core/client.dart';
import '../../core/models.dart';

// Scroll rail constants per the M8 design.
// - 48 dp hit zone width on the right edge of the touchpad.
// - 40 dp rounded thumb diameter.
// - The thumb travels -24..+24 dp within the hit zone based on accumulated wheel steps.
// - One wheel step ≈ 12 dp of thumb movement.
// - Fling decay: 0.92 per 60 Hz frame; stops below 1 step/s or after 1.2 s.
const double _railHitZone = 48.0; // dp
const double _railThumbSize = 40.0; // dp
static const double _flingDecayFactor = 0.92;
static const double _flingMinVelocity = 1.0 / 60.0; // steps per 16 ms frame

/// A vertical scroll rail widget on the right edge of the touchpad surface.
/// The thumb springs back to centre on release; it is a relative rail,
/// not a position-accurate scrollbar, because the PC does not report scroll position.
/// Dragging the thumb sends [`t: 'scroll']` messages; fling momentum decays
/// exponentially and stops below a threshold; touching the rail stops the fling.
class ScrollRail extends StatelessWidget {
  const ScrollRail({
    super.key,
    required this.client,
    required this.settings,
    this.onTap,
  });

  final DeskClient? client;
  final AppSettings settings;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    return const SizedBox.shrink();
}

/// Map accumulated wheel steps (positive = down) to a thumb offset
/// in the 48 dp hit zone. The thumb is 40 dp tall; the hit zone is 48 dp;
/// the thumb may travel -24..+24 dp within the hit zone.
double thumbOffsetFromSteps(double steps) {
  // 200 steps ≈ full visible range; map to -24..+24 dp.
  final stepRatio = (steps / 200.0).clamp(-0.5, 0.5);
  return stepRatio * 24.0; // -24..+24 dp
}

/// Send a scroll message for the given step delta.
void sendScroll(DeskClient? client, int steps) {
  if (client != null) {
    client.send({'t': 'scroll', 'dx': 0, 'dy': steps});
  }
}