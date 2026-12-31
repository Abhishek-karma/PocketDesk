import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

/// Current Android app version (keep aligned with `mobile/pubspec.yaml`).
const String appVersion = '0.1.7';

const String _latestReleaseApi =
    'https://api.github.com/repos/Abhishek-karma/PocketDesk/releases/latest';
const String _releasesPageUrl =
    'https://github.com/Abhishek-karma/PocketDesk/releases';
const Set<String> _allowedHosts = {
  'api.github.com',
  'github.com',
  'objects.githubusercontent.com',
  'release-assets.githubusercontent.com',
};
const Set<int> _redirectStatuses = {301, 302, 303, 307, 308};
const int _maxRedirects = 5;
const int _maxApiBytes = 1024 * 1024;
final RegExp _semverPattern = RegExp(r'^v?(\d+)\.(\d+)\.(\d+)$');

enum UpdateStatus { upToDate, updateAvailable, error }

class UpdateInfo {
  const UpdateInfo({
    required this.status,
    required this.currentVersion,
    this.latestVersion = '',
    this.releaseUrl = _releasesPageUrl,
    this.apkName = '',
    this.apkUrl = '',
    this.message = '',
  });

  final UpdateStatus status;
  final String currentVersion;
  final String latestVersion;
  final String releaseUrl;
  final String apkName;
  final String apkUrl;
  final String message;

  bool get hasUpdate => status == UpdateStatus.updateAvailable;
}

class AppUpdater {
  static List<int>? parseVersion(String raw) {
    final match = _semverPattern.firstMatch(raw.trim());
    if (match == null) return null;
    return [
      int.parse(match.group(1)!),
      int.parse(match.group(2)!),
      int.parse(match.group(3)!),
    ];
  }

  static bool isNewerVersion(String current, String candidate) {
    final cur = parseVersion(current);
    final cand = parseVersion(candidate);
    if (cur == null || cand == null) return false;
    for (var i = 0; i < 3; i++) {
      if (cand[i] != cur[i]) return cand[i] > cur[i];
    }
    return false;
  }

  static bool isTrustedHttpsUrl(String raw) {
    final uri = Uri.tryParse(raw);
    if (uri == null || uri.scheme != 'https') return false;
    if (uri.userInfo.isNotEmpty) return false;
    return _allowedHosts.contains(uri.host.toLowerCase());
  }

  static UpdateInfo parseReleaseJson(
    Map<String, dynamic> payload, {
    String currentVersion = appVersion,
  }) {
    if (payload['draft'] == true || payload['prerelease'] == true) {
      return UpdateInfo(
        status: UpdateStatus.upToDate,
        currentVersion: currentVersion,
        message: 'You are on PocketDesk $currentVersion.',
      );
    }
    final rawTag = payload['tag_name'] is String
        ? (payload['tag_name'] as String).trim()
        : '';
    final latest = rawTag.startsWith('v') ? rawTag.substring(1) : rawTag;
    if (parseVersion(latest) == null) {
      return UpdateInfo(
        status: UpdateStatus.error,
        currentVersion: currentVersion,
        message: 'Latest release tag on GitHub is not a valid version.',
      );
    }
    final rawHtmlUrl = payload['html_url'] is String
        ? payload['html_url'] as String
        : _releasesPageUrl;
    final releaseUrl =
        isTrustedHttpsUrl(rawHtmlUrl) &&
            Uri.parse(rawHtmlUrl).host.toLowerCase() == 'github.com'
        ? rawHtmlUrl
        : _releasesPageUrl;
    if (!isNewerVersion(currentVersion, latest)) {
      return UpdateInfo(
        status: UpdateStatus.upToDate,
        currentVersion: currentVersion,
        latestVersion: latest,
        releaseUrl: releaseUrl,
        message: 'You are up to date (PocketDesk $currentVersion).',
      );
    }
    var apkName = '';
    var apkUrl = '';
    final assets = payload['assets'];
    if (assets is List) {
      for (final item in assets) {
        if (item is! Map<String, dynamic>) continue;
        final name = item['name'] is String ? item['name'] as String : '';
        final url = item['browser_download_url'] is String
            ? item['browser_download_url'] as String
            : '';
        if (name.toLowerCase().endsWith('.apk') && isTrustedHttpsUrl(url)) {
          apkName = name;
          apkUrl = url;
          break;
        }
      }
    }
    return UpdateInfo(
      status: UpdateStatus.updateAvailable,
      currentVersion: currentVersion,
      latestVersion: latest,
      releaseUrl: releaseUrl,
      apkName: apkName,
      apkUrl: apkUrl,
      message: 'PocketDesk $latest is available on GitHub Releases.',
    );
  }

  /// Explicit user-triggered check against GitHub Releases (never background).
  static Future<UpdateInfo> checkForUpdate({
    String currentVersion = appVersion,
    Duration timeout = const Duration(seconds: 10),
  }) async {
    final client = HttpClient()..connectionTimeout = timeout;
    try {
      var uri = Uri.parse(_latestReleaseApi);
      HttpClientResponse? response;
      for (var redirects = 0; redirects <= _maxRedirects; redirects++) {
        if (!isTrustedHttpsUrl(uri.toString())) {
          return UpdateInfo(
            status: UpdateStatus.error,
            currentVersion: currentVersion,
            message: 'Blocked untrusted update URL host: ${uri.host}.',
          );
        }
        final request = await client.getUrl(uri).timeout(timeout);
        request.followRedirects = false;
        request.headers.set(
          HttpHeaders.acceptHeader,
          'application/vnd.github+json',
        );
        request.headers.set(
          HttpHeaders.userAgentHeader,
          'PocketDesk/$currentVersion',
        );
        final current = await request.close().timeout(timeout);
        if (_redirectStatuses.contains(current.statusCode)) {
          final location = current.headers.value(HttpHeaders.locationHeader);
          await current.drain<void>().timeout(timeout);
          if (location == null ||
              location.isEmpty ||
              redirects == _maxRedirects) {
            return UpdateInfo(
              status: UpdateStatus.error,
              currentVersion: currentVersion,
              message: 'Too many redirects while checking GitHub Releases.',
            );
          }
          uri = uri.resolve(location);
          continue;
        }
        response = current;
        break;
      }
      if (response == null) {
        return UpdateInfo(
          status: UpdateStatus.error,
          currentVersion: currentVersion,
          message: 'Too many redirects while checking GitHub Releases.',
        );
      }
      if (response.statusCode != 200) {
        return UpdateInfo(
          status: UpdateStatus.error,
          currentVersion: currentVersion,
          message:
              'Could not check GitHub Releases (HTTP ${response.statusCode}).',
        );
      }
      final builder = BytesBuilder(copy: false);
      await for (final chunk in response.timeout(timeout)) {
        builder.add(chunk);
        if (builder.length > _maxApiBytes) {
          return UpdateInfo(
            status: UpdateStatus.error,
            currentVersion: currentVersion,
            message: 'Release metadata exceeded the allowed size limit.',
          );
        }
      }
      final decoded = jsonDecode(utf8.decode(builder.takeBytes()));
      if (decoded is! Map<String, dynamic>) {
        return UpdateInfo(
          status: UpdateStatus.error,
          currentVersion: currentVersion,
          message: 'Unexpected release information from GitHub.',
        );
      }
      return parseReleaseJson(decoded, currentVersion: currentVersion);
    } on TimeoutException {
      return UpdateInfo(
        status: UpdateStatus.error,
        currentVersion: currentVersion,
        message: 'Timed out while checking GitHub Releases. Try again.',
      );
    } on SocketException {
      return UpdateInfo(
        status: UpdateStatus.error,
        currentVersion: currentVersion,
        message: 'No internet connection. Check your network and try again.',
      );
    } on FormatException {
      return UpdateInfo(
        status: UpdateStatus.error,
        currentVersion: currentVersion,
        message: 'Could not parse release information from GitHub.',
      );
    } finally {
      client.close(force: true);
    }
  }
}
