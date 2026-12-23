import 'package:flutter_test/flutter_test.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/features/screen/screen_loupe.dart';
import 'package:pocketdesk/features/touchpad/touchpad_rail.dart';
import 'package:material_ui/material_ui.dart';

void main() {
  test('M8 settings round-trip, clamp and presets', () {
    const settings = AppSettings(
      scrollRailSpeed: 1.5,
      scrollRailInertia: false,
      scrollRailVisible: false,
      screenPreset: 'custom',
      screenFps: 22,
      screenQuality: 70,
      screenScale: 0.65,
      screenPrecisionLoupe: true,
      screenShowStats: true,
    );
    final restored = AppSettings.fromJsonString(
      '{"scrollRailSpeed":1.5,"scrollRailInertia":false,'
      '"scrollRailVisible":false,"screenPreset":"custom","screenFps":22,'
      '"screenQuality":70,"screenScale":0.65,"screenPrecisionLoupe":true,'
      '"screenShowStats":true}',
    );
    expect(restored.scrollRailSpeed, 1.5);
    expect(restored.scrollRailInertia, isFalse);
    expect(restored.scrollRailVisible, isFalse);
    expect(restored.screenPreset, 'custom');
    expect(restored.screenFps, 22);
    expect(restored.screenQuality, 70);
    expect(restored.screenScale, 0.65);
    expect(restored.screenPrecisionLoupe, isTrue);
    expect(restored.screenShowStats, isTrue);
    expect(jsonOf(settings), contains('screenPrecisionLoupe'));

    final sharp = const AppSettings().applyPreset('sharp');
    expect(sharp.screenPreset, 'sharp');
    expect(sharp.screenFps, 20);
    expect(sharp.screenQuality, 80);
    expect(sharp.screenScale, 0.75);
    final smooth = const AppSettings().applyPreset('smooth');
    expect([smooth.screenFps, smooth.screenQuality, smooth.screenScale],
        [10, 40, 0.4]);

    final clamped = AppSettings.fromJsonString(
      '{"scrollRailSpeed":99,"screenFps":999,"screenQuality":1,'
      '"screenScale":9,"screenPreset":"unknown"}',
    );
    expect(clamped.scrollRailSpeed, 2.0);
    expect(clamped.screenFps, 30);
    expect(clamped.screenQuality, 10);
    expect(clamped.screenScale, 1.0);
    expect(clamped.screenPreset, 'balanced');
  });

  test('scroll rail controller accumulates fractional steps and decays fling',
      () {
    final rail = ScrollRailController();
    expect(rail.addTravel(3, 1), 0);
    expect(rail.addTravel(3, 1), 0);
    expect(rail.addTravel(7, 1), 0);
    expect(rail.addTravel(7, 1), 1);

    rail.startFling(600);
    var total = 0;
    var frames = 0;
    while (rail.flinging && frames < 200) {
      total += rail.flingStep(1);
      frames += 1;
    }
    expect(total, greaterThan(0));
    expect(frames, lessThanOrEqualTo(80));
    expect(rail.flinging, isFalse);
    rail.startFling(600);
    rail.stop();
    expect(rail.flinging, isFalse);
  });

  test('loupe target moves above the finger and stays inside the view', () {
    final target = loupeTarget(const Offset(100, 150), const Size(300, 300));
    expect(target, const Offset(100, 78));
    final clamped = clampLoupePoint(
      const Offset(5, 5),
      const Size(300, 300),
    );
    expect(clamped.dx, greaterThanOrEqualTo(64));
    expect(clamped.dy, greaterThanOrEqualTo(64));
  });
}

Map<String, dynamic> jsonOf(AppSettings settings) => settings.toJson();
