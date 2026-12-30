import 'package:flutter_test/flutter_test.dart';
import 'package:pocketdesk/core/models.dart';

void main() {
  test('settings round-trip and clamp', () {
    const settings = AppSettings(
      sensitivity: 2.0,
      scrollSpeed: 1.5,
      naturalScrolling: false,
      haptics: false,
      theme: AppThemeMode.dark,
    );
    final restored = AppSettings.fromJsonString(
      '{"sensitivity":2.0,"scrollSpeed":1.5,"naturalScrolling":false,'
      '"haptics":false,"theme":"dark"}',
    );
    expect(restored.sensitivity, 2.0);
    expect(restored.scrollSpeed, 1.5);
    expect(restored.naturalScrolling, isFalse);
    expect(restored.haptics, isFalse);
    expect(restored.theme, AppThemeMode.dark);
    expect(settings.copyWith(sensitivity: 3.0).sensitivity, 3.0);

    final clamped = AppSettings.fromJsonString(
      '{"sensitivity":99,"scrollSpeed":0.1,"theme":"unknown"}',
    );
    expect(clamped.sensitivity, 3.0);
    expect(clamped.scrollSpeed, 0.5);
    expect(clamped.theme, AppThemeMode.system);
    expect(clamped.notificationsEnabled, isTrue);
    expect(clamped.pointerAcceleration, isTrue);
    expect(clamped.scrollRailOnLeft, isFalse);

    final disabled = AppSettings.fromJsonString(
      '{"notificationsEnabled":false,"pointerAcceleration":false,"scrollRailOnLeft":true}',
    );
    expect(disabled.notificationsEnabled, isFalse);
    expect(disabled.toJson()['notificationsEnabled'], isFalse);
    expect(disabled.pointerAcceleration, isFalse);
    expect(disabled.scrollRailOnLeft, isTrue);
    expect(disabled.toJson()['pointerAcceleration'], isFalse);
    expect(disabled.toJson()['scrollRailOnLeft'], isTrue);
  });
}
