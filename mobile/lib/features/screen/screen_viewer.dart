import 'dart:typed_data';

import 'package:material_ui/material_ui.dart';

class ScreenViewer extends StatelessWidget {
  const ScreenViewer({
    super.key,
    required this.jpeg,
    required this.aspectRatio,
    required this.transform,
    required this.controlMode,
    required this.onSizeChanged,
    required this.onPointerDown,
    required this.onPointerMove,
    required this.onPointerUp,
    required this.onPointerCancel,
  });

  final Uint8List? jpeg;
  final double aspectRatio;
  final TransformationController transform;
  final bool controlMode;
  final ValueChanged<Size> onSizeChanged;
  final void Function(PointerDownEvent event, Size size) onPointerDown;
  final void Function(PointerMoveEvent event, Size size) onPointerMove;
  final void Function(PointerUpEvent event, Size size) onPointerUp;
  final void Function(PointerCancelEvent event) onPointerCancel;

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: BoxDecoration(
        color: Colors.black,
        borderRadius: BorderRadius.circular(12),
      ),
      clipBehavior: Clip.antiAlias,
      child: InteractiveViewer(
        transformationController: transform,
        minScale: 1,
        maxScale: 4,
        panEnabled: !controlMode,
        scaleEnabled: true,
        child: Center(
          child: AspectRatio(
            aspectRatio: aspectRatio,
            child: LayoutBuilder(
              builder: (context, constraints) {
                final size = constraints.biggest;
                onSizeChanged(size);
                return Listener(
                  behavior: HitTestBehavior.opaque,
                  onPointerDown: (event) => onPointerDown(event, size),
                  onPointerMove: (event) => onPointerMove(event, size),
                  onPointerUp: (event) => onPointerUp(event, size),
                  onPointerCancel: onPointerCancel,
                  child: jpeg == null
                      ? const Center(
                          child: Text(
                            'Press Share screen',
                            style: TextStyle(color: Colors.white70),
                          ),
                        )
                      : ClipRect(
                          child: Image.memory(
                            jpeg!,
                            fit: BoxFit.contain,
                            gaplessPlayback: true,
                            filterQuality: FilterQuality.low,
                          ),
                        ),
                );
              },
            ),
          ),
        ),
      ),
    );
  }
}
