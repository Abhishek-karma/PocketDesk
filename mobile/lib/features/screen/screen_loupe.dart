import 'dart:typed_data';

import 'package:material_ui/material_ui.dart';

/// Clamp the loupe crosshair so the 120 dp magnifier stays inside the view.
Offset clampLoupePoint(Offset raw, Size size) {
  const margin = 64.0;
  if (size.width <= margin * 2 || size.height <= margin * 2) {
    return Offset(
      raw.dx.clamp(0.0, size.width),
      raw.dy.clamp(0.0, size.height),
    );
  }
  return Offset(
    raw.dx.clamp(margin, size.width - margin),
    raw.dy.clamp(margin, size.height - margin),
  );
}

/// Tap and drag position under the loupe crosshair.
Offset loupeTarget(Offset finger, Size size) {
  return clampLoupePoint(finger - const Offset(0, 72), size);
}

/// A 120 dp, 2× magnifier with a crosshair centered on [point].
class PrecisionLoupe extends StatelessWidget {
  const PrecisionLoupe({
    super.key,
    required this.jpeg,
    required this.point,
    required this.displaySize,
  });

  final Uint8List? jpeg;
  final Offset point;
  final Size displaySize;

  @override
  Widget build(BuildContext context) {
    final nx = displaySize.width > 0
        ? (point.dx / displaySize.width * 2 - 1).clamp(-1.0, 1.0)
        : 0.0;
    final ny = displaySize.height > 0
        ? (point.dy / displaySize.height * 2 - 1).clamp(-1.0, 1.0)
        : 0.0;
    return IgnorePointer(
      child: SizedBox(
        width: 120,
        height: 120,
        child: ClipRRect(
          borderRadius: BorderRadius.circular(60),
          child: Stack(
            fit: StackFit.expand,
            children: [
              ColoredBox(
                color: Colors.black,
                child: jpeg == null
                    ? null
                    : OverflowBox(
                        maxWidth: 240,
                        maxHeight: 240,
                        child: Image.memory(
                          jpeg!,
                          width: 240,
                          height: 240,
                          fit: BoxFit.fill,
                          alignment: Alignment(nx, ny),
                          filterQuality: FilterQuality.low,
                          gaplessPlayback: true,
                        ),
                      ),
              ),
              CustomPaint(painter: _CrosshairPainter()),
            ],
          ),
        ),
      ),
    );
  }
}

class _CrosshairPainter extends CustomPainter {
  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()
      ..color = const Color(0xE6FFFFFF)
      ..strokeWidth = 1.5;
    final center = Offset(size.width / 2, size.height / 2);
    canvas.drawLine(
      Offset(center.dx - 14, center.dy),
      Offset(center.dx + 14, center.dy),
      paint,
    );
    canvas.drawLine(
      Offset(center.dx, center.dy - 14),
      Offset(center.dx, center.dy + 14),
      paint,
    );
    final ring = Paint()
      ..color = const Color(0x99FFFFFF)
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.2;
    canvas.drawCircle(center, 5, ring);
  }

  @override
  bool shouldRepaint(covariant CustomPainter oldDelegate) => false;
}
