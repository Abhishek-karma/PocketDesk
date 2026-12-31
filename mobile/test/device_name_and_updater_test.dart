import 'package:flutter_test/flutter_test.dart';
import 'package:pocketdesk/core/device_name.dart';
import 'package:pocketdesk/core/friendly_errors.dart';
import 'package:pocketdesk/core/updater.dart';

void main() {
  test('DeviceNameService cleans and falls back cleanly', () {
    expect(DeviceNameService.cleanDeviceName(null), 'PocketDesk phone');
    expect(DeviceNameService.cleanDeviceName('   '), 'PocketDesk phone');
    expect(DeviceNameService.cleanDeviceName('Pixel 8\n\t'), 'Pixel 8');
    expect(
      DeviceNameService.cleanDeviceName('A' * 80).length,
      64,
    );
  });

  test('AppUpdater compares strict semver and allowlists GitHub URLs', () {
    expect(AppUpdater.parseVersion('0.1.3'), [0, 1, 3]);
    expect(AppUpdater.parseVersion('v1.2.10'), [1, 2, 10]);
    expect(AppUpdater.parseVersion('0.1.4-beta1'), isNull);
    expect(AppUpdater.isNewerVersion('0.1.3', '0.1.4'), isTrue);
    expect(AppUpdater.isNewerVersion('0.1.3', '0.1.3'), isFalse);
    expect(AppUpdater.isNewerVersion('0.1.3', '0.1.2'), isFalse);
    expect(
      AppUpdater.isTrustedHttpsUrl(
        'https://github.com/Abhishek-karma/PocketDesk/releases/download/v0.1.4/app.apk',
      ),
      isTrue,
    );
    expect(
      AppUpdater.isTrustedHttpsUrl(
        'https://release-assets.githubusercontent.com/github-production-release-asset/1/2',
      ),
      isTrue,
    );
    expect(
      AppUpdater.isTrustedHttpsUrl('http://github.com/Abhishek-karma/PocketDesk'),
      isFalse,
    );
    expect(
      AppUpdater.isTrustedHttpsUrl('https://evil.example.com/app.apk'),
      isFalse,
    );
    expect(
      AppUpdater.isTrustedHttpsUrl('https://evil.githubusercontent.com/app.apk'),
      isFalse,
    );
  });

  test('AppUpdater parses release payloads safely', () {
    final update = AppUpdater.parseReleaseJson({
      'tag_name': 'v0.1.4',
      'html_url':
          'https://github.com/Abhishek-karma/PocketDesk/releases/tag/v0.1.4',
      'assets': [
        {
          'name': 'PocketDesk-0.1.4.apk',
          'browser_download_url':
              'https://github.com/Abhishek-karma/PocketDesk/releases/download/v0.1.4/PocketDesk-0.1.4.apk',
        },
      ],
    }, currentVersion: '0.1.3');
    expect(update.hasUpdate, isTrue);
    expect(update.latestVersion, '0.1.4');
    expect(update.apkName, 'PocketDesk-0.1.4.apk');

    final draft = AppUpdater.parseReleaseJson({
      'tag_name': 'v0.2.0',
      'draft': true,
    }, currentVersion: '0.1.3');
    expect(draft.hasUpdate, isFalse);

    final same = AppUpdater.parseReleaseJson({
      'tag_name': 'v0.1.3',
    }, currentVersion: '0.1.3');
    expect(same.hasUpdate, isFalse);
  });

  test('friendlyErrorFor explains 4403 device key required accurately', () {
    final err = friendlyErrorFor('Device key required to connect');
    expect(err.message, contains('key-based pairing'));
    expect(err.actionLabel, 'Pair again');
  });
}
