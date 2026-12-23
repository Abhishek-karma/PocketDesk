import 'dart:convert';

enum LinkStatus {
  booting,
  unpaired,
  pairing,
  connecting,
  connected,
  reconnecting,
  error,
}

class ServerEndpoint {
  const ServerEndpoint({
    required this.host,
    required this.port,
    required this.fingerprint,
  });

  final String host;
  final int port;
  final String fingerprint;

  Uri get baseUri => Uri(scheme: 'https', host: host, port: port);
  Uri get wsUri => Uri(scheme: 'wss', host: host, port: port, path: '/ws');

  bool get isValid =>
      host.isNotEmpty &&
      port > 0 &&
      port <= 65535 &&
      RegExp(r'^[0-9a-f]{64}$').hasMatch(fingerprint);
}

class QrPayload {
  const QrPayload({
    required this.endpoint,
    required this.code,
  });

  final ServerEndpoint endpoint;
  final String code;

  static QrPayload? parse(String raw) {
    final uri = Uri.tryParse(raw.trim());
    if (uri == null || uri.scheme != 'https' || uri.host.isEmpty) return null;
    final port = uri.hasPort ? uri.port : 443;
    final code = uri.queryParameters['code'];
    final fingerprint = uri.queryParameters['fp'];
    if (code == null ||
        !RegExp(r'^\d{6}$').hasMatch(code) ||
        fingerprint == null ||
        !RegExp(r'^[0-9a-fA-F]{64}$').hasMatch(fingerprint)) {
      return null;
    }
    return QrPayload(
      endpoint: ServerEndpoint(
        host: uri.host,
        port: port,
        fingerprint: fingerprint.toLowerCase(),
      ),
      code: code,
    );
  }
}

class DeviceCredentials {
  const DeviceCredentials({
    required this.host,
    required this.port,
    required this.fingerprint,
    required this.token,
    required this.deviceName,
    this.serverName = '',
    this.deviceId = '',
    this.serverIdentityFingerprint = '',
    this.relayUrl = '',
    this.routeId = '',
    this.trust = '',
  });

  final String host;
  final int port;
  final String fingerprint;
  final String token;
  final String deviceName;
  final String serverName;
  final String deviceId;
  final String serverIdentityFingerprint;
  final String relayUrl;
  final String routeId;
  final String trust;

  bool get isKeyPaired =>
      deviceId.isNotEmpty &&
      serverIdentityFingerprint.isNotEmpty &&
      token.isEmpty;

  ServerEndpoint get endpoint =>
      ServerEndpoint(host: host, port: port, fingerprint: fingerprint);

  Map<String, dynamic> toJson() => {
        'host': host,
        'port': port,
        'fingerprint': fingerprint,
        'token': token,
        'device': deviceName,
        'server': serverName,
        'device_id': deviceId,
        'server_identity_fp': serverIdentityFingerprint,
        'relay_url': relayUrl,
        'route_id': routeId,
        'trust': trust,
      };

  static DeviceCredentials? fromJsonString(String? raw) {
    if (raw == null || raw.isEmpty) return null;
    try {
      final map = jsonDecode(raw);
      if (map is! Map<String, dynamic>) return null;
      final host = map['host'];
      final port = map['port'];
      final fingerprint = map['fingerprint'];
      final token = map['token'];
      final device = map['device'];
      final deviceId = map['device_id'];
      final serverIdentityFingerprint = map['server_identity_fp'];
      final relayUrl = map['relay_url'];
      final routeId = map['route_id'];
      final trust = map['trust'];
      if (host is! String ||
          port is! int ||
          fingerprint is! String ||
          token is! String ||
          device is! String) {
        return null;
      }
      return DeviceCredentials(
        host: host,
        port: port,
        fingerprint: fingerprint.toLowerCase(),
        token: token,
        deviceName: device,
        serverName: map['server'] is String ? map['server'] as String : '',
        deviceId: deviceId is String ? deviceId : '',
        serverIdentityFingerprint: serverIdentityFingerprint is String
            ? serverIdentityFingerprint
            : '',
        relayUrl: relayUrl is String ? relayUrl : '',
        routeId: routeId is String ? routeId : '',
        trust: trust is String ? trust : '',
      );
    } on FormatException {
      return null;
    }
  }

  DeviceCredentials copyWith({
    String? serverName,
    String? deviceId,
    String? serverIdentityFingerprint,
    String? relayUrl,
    String? routeId,
    String? trust,
  }) =>
      DeviceCredentials(
        host: host,
        port: port,
        fingerprint: fingerprint,
        token: token,
        deviceName: deviceName,
        serverName: serverName ?? this.serverName,
        deviceId: deviceId ?? this.deviceId,
        serverIdentityFingerprint:
            serverIdentityFingerprint ?? this.serverIdentityFingerprint,
        relayUrl: relayUrl ?? this.relayUrl,
        routeId: routeId ?? this.routeId,
        trust: trust ?? this.trust,
      );
}

class ScreenInfo {
  const ScreenInfo({
    required this.w,
    required this.h,
    required this.sw,
    required this.sh,
    required this.mx,
    required this.my,
    required this.mw,
    required this.mh,
    required this.monitors,
  });

  final int w;
  final int h;
  final int sw;
  final int sh;
  final int mx;
  final int my;
  final int mw;
  final int mh;
  final int monitors;

  static ScreenInfo? fromJson(Map<String, dynamic> json) {
    final values = [
      json['w'],
      json['h'],
      json['sw'],
      json['sh'],
      json['mx'],
      json['my'],
      json['mw'],
      json['mh'],
      json['monitors'],
    ];
    if (values.any((value) => value is! int)) return null;
    return ScreenInfo(
      w: values[0] as int,
      h: values[1] as int,
      sw: values[2] as int,
      sh: values[3] as int,
      mx: values[4] as int,
      my: values[5] as int,
      mw: values[6] as int,
      mh: values[7] as int,
      monitors: values[8] as int,
    );
  }
}

class ScreenFrame {
  const ScreenFrame({
    required this.sequence,
    required this.width,
    required this.height,
    required this.jpeg,
  });

  final int sequence;
  final int width;
  final int height;
  final List<int> jpeg;
}

enum AppThemeMode { system, light, dark }

const screenPresets = <String, (int, int, double)>{
  'smooth': (10, 40, 0.4),
  'balanced': (15, 60, 0.5),
  'sharp': (20, 80, 0.75),
};

class AppSettings {
  const AppSettings({
    this.sensitivity = 1.0,
    this.scrollSpeed = 1.0,
    this.naturalScrolling = true,
    this.haptics = true,
    this.theme = AppThemeMode.system,
    this.scrollRailSpeed = 1.0,
    this.scrollRailInertia = true,
    this.scrollRailVisible = true,
    this.screenPreset = 'balanced',
    this.screenFps = 15,
    this.screenQuality = 60,
    this.screenScale = 0.5,
    this.screenPrecisionLoupe = false,
    this.screenShowStats = false,
  });

  final double sensitivity;
  final double scrollSpeed;
  final bool naturalScrolling;
  final bool haptics;
  final AppThemeMode theme;
  final double scrollRailSpeed;
  final bool scrollRailInertia;
  final bool scrollRailVisible;
  final String screenPreset;
  final int screenFps;
  final int screenQuality;
  final double screenScale;
  final bool screenPrecisionLoupe;
  final bool screenShowStats;

  AppSettings copyWith({
    double? sensitivity,
    double? scrollSpeed,
    bool? naturalScrolling,
    bool? haptics,
    AppThemeMode? theme,
    double? scrollRailSpeed,
    bool? scrollRailInertia,
    bool? scrollRailVisible,
    String? screenPreset,
    int? screenFps,
    int? screenQuality,
    double? screenScale,
    bool? screenPrecisionLoupe,
    bool? screenShowStats,
  }) =>
      AppSettings(
        sensitivity: sensitivity ?? this.sensitivity,
        scrollSpeed: scrollSpeed ?? this.scrollSpeed,
        naturalScrolling: naturalScrolling ?? this.naturalScrolling,
        haptics: haptics ?? this.haptics,
        theme: theme ?? this.theme,
        scrollRailSpeed: scrollRailSpeed ?? this.scrollRailSpeed,
        scrollRailInertia: scrollRailInertia ?? this.scrollRailInertia,
        scrollRailVisible: scrollRailVisible ?? this.scrollRailVisible,
        screenPreset: screenPreset ?? this.screenPreset,
        screenFps: screenFps ?? this.screenFps,
        screenQuality: screenQuality ?? this.screenQuality,
        screenScale: screenScale ?? this.screenScale,
        screenPrecisionLoupe:
            screenPrecisionLoupe ?? this.screenPrecisionLoupe,
        screenShowStats: screenShowStats ?? this.screenShowStats,
      );

  AppSettings applyPreset(String preset) {
    final values = screenPresets[preset];
    if (values == null) return copyWith(screenPreset: 'custom');
    return copyWith(
      screenPreset: preset,
      screenFps: values.$1,
      screenQuality: values.$2,
      screenScale: values.$3,
    );
  }

  Map<String, dynamic> toJson() => {
        'sensitivity': sensitivity,
        'scrollSpeed': scrollSpeed,
        'naturalScrolling': naturalScrolling,
        'haptics': haptics,
        'theme': theme.name,
        'scrollRailSpeed': scrollRailSpeed,
        'scrollRailInertia': scrollRailInertia,
        'scrollRailVisible': scrollRailVisible,
        'screenPreset': screenPreset,
        'screenFps': screenFps,
        'screenQuality': screenQuality,
        'screenScale': screenScale,
        'screenPrecisionLoupe': screenPrecisionLoupe,
        'screenShowStats': screenShowStats,
      };

  static const _screenPresetNames = {
    'smooth',
    'balanced',
    'sharp',
    'custom',
  };

  static AppSettings fromJsonString(String? raw) {
    if (raw == null || raw.isEmpty) return const AppSettings();
    try {
      final map = jsonDecode(raw);
      if (map is! Map<String, dynamic>) return const AppSettings();
      final preset = _screenPresetNames.contains(map['screenPreset'])
          ? map['screenPreset'] as String
          : 'balanced';
      final presetValues = screenPresets[preset];
      return AppSettings(
        sensitivity: (map['sensitivity'] as num?)
                ?.toDouble()
                .clamp(0.5, 3.0)
                .toDouble() ??
            1.0,
        scrollSpeed: (map['scrollSpeed'] as num?)
                ?.toDouble()
                .clamp(0.5, 3.0)
                .toDouble() ??
            1.0,
        naturalScrolling: map['naturalScrolling'] as bool? ?? true,
        haptics: map['haptics'] as bool? ?? true,
        theme: AppThemeMode.values.firstWhere(
          (mode) => mode.name == map['theme'],
          orElse: () => AppThemeMode.system,
        ),
        scrollRailSpeed: (map['scrollRailSpeed'] as num?)
                ?.toDouble()
                .clamp(0.5, 2.0)
                .toDouble() ??
            1.0,
        scrollRailInertia: map['scrollRailInertia'] as bool? ?? true,
        scrollRailVisible: map['scrollRailVisible'] as bool? ?? true,
        screenPreset: preset,
        screenFps: (map['screenFps'] as num?)
                ?.toInt()
                .clamp(1, 30)
                .toInt() ??
            presetValues?.$1 ??
            15,
        screenQuality: (map['screenQuality'] as num?)
                ?.toInt()
                .clamp(10, 100)
                .toInt() ??
            presetValues?.$2 ??
            60,
        screenScale: (map['screenScale'] as num?)
                ?.toDouble()
                .clamp(0.1, 1.0)
                .toDouble() ??
            presetValues?.$3 ??
            0.5,
        screenPrecisionLoupe: map['screenPrecisionLoupe'] as bool? ?? false,
        screenShowStats: map['screenShowStats'] as bool? ?? false,
      );
    } on FormatException {
      return const AppSettings();
    }
  }
}
