import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:pocketdesk/core/models.dart';
import 'package:pocketdesk/core/notifications.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('connectionNotificationFor maps statuses without leaking secrets', () {
    final connected = connectionNotificationFor(
      LinkStatus.connected,
      'Desktop-PC',
    );
    expect(connected, isNotNull);
    expect(connected!.title, 'Connected to Desktop-PC');
    expect(connected.ongoing, isTrue);

    final reconnecting = connectionNotificationFor(LinkStatus.reconnecting, '');
    expect(reconnecting!.title, 'Reconnecting to your PC…');
    expect(reconnecting.ongoing, isTrue);

    final error = connectionNotificationFor(LinkStatus.error, 'Lab PC');
    expect(error!.title, 'Disconnected from Lab PC');
    expect(error.ongoing, isFalse);

    expect(connectionNotificationFor(LinkStatus.unpaired, 'PC'), isNull);
    expect(connectionNotificationFor(LinkStatus.booting, 'PC'), isNull);
    expect(connectionNotificationFor(LinkStatus.connecting, 'PC'), isNull);
    expect(connectionNotificationFor(LinkStatus.pairing, 'PC'), isNull);
  });

  test('NotificationService deduplicates, clears, and posts updates', () async {
    const channel = MethodChannel('pocketdesk.test/notifications');
    final calls = <MethodCall>[];
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, (call) async {
          calls.add(call);
          return true;
        });
    addTearDown(() {
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, null);
    });

    final service = NotificationService(channel: channel);
    expect(await service.requestPermission(), isTrue);

    await service.syncConnection(
      enabled: true,
      status: LinkStatus.connected,
      pcName: 'Home PC',
    );
    // Repeated identical state is ignored.
    await service.syncConnection(
      enabled: true,
      status: LinkStatus.connected,
      pcName: 'Home PC',
    );
    // Disabling clears immediately.
    await service.syncConnection(
      enabled: false,
      status: LinkStatus.connected,
      pcName: 'Home PC',
    );
    // Clearing when already cleared is a no-op.
    await service.clearConnection();

    final shown = await service.showUpdate(
      version: '0.1.4',
      releaseUrl:
          'https://github.com/Abhishek-karma/PocketDesk/releases/tag/v0.1.4',
    );
    expect(shown, isTrue);
    await service.clearAll();

    expect(calls.map((c) => c.method).toList(), [
      'requestPermission',
      'showConnection',
      'clearConnection',
      'showUpdate',
      'clearAll',
    ]);
    expect(
      (calls[1].arguments as Map)['title'],
      'Connected to Home PC',
    );
    expect(
      (calls[3].arguments as Map)['title'],
      'PocketDesk 0.1.4 available',
    );
  });
}
