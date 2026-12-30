import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/client.dart';
import '../core/friendly_errors.dart';
import '../core/models.dart';
import '../core/pairing.dart';
import 'providers.dart';

const _unset = Object();

class ConnectionState {
  const ConnectionState({
    this.status = LinkStatus.booting,
    this.credentials,
    this.client,
    this.caps = const [],
    this.rttMs,
    this.error,
    this.errorAction,
    this.serverName = '',
    this.permissions = const [],
  });

  final LinkStatus status;
  final DeviceCredentials? credentials;
  final DeskClient? client;
  final List<String> caps;
  final int? rttMs;
  final String? error;
  final String? errorAction;
  final String serverName;
  final List<String> permissions;

  bool get hasCredentials => credentials != null;

  ConnectionState copyWith({
    LinkStatus? status,
    Object? credentials = _unset,
    Object? client = _unset,
    List<String>? caps,
    Object? rttMs = _unset,
    Object? error = _unset,
    Object? errorAction = _unset,
    String? serverName,
    List<String>? permissions,
  }) => ConnectionState(
    status: status ?? this.status,
    credentials: identical(credentials, _unset)
        ? this.credentials
        : credentials as DeviceCredentials?,
    client: identical(client, _unset) ? this.client : client as DeskClient?,
    caps: caps ?? this.caps,
    rttMs: identical(rttMs, _unset) ? this.rttMs : rttMs as int?,
    error: identical(error, _unset) ? this.error : error as String?,
    errorAction: identical(errorAction, _unset)
        ? this.errorAction
        : errorAction as String?,
    serverName: serverName ?? this.serverName,
    permissions: permissions ?? this.permissions,
  );
}

class ConnectionController extends Notifier<ConnectionState> {
  DeskClient? _client;
  bool _disposed = false;
  bool _booted = false;

  @override
  ConnectionState build() {
    ref.onDispose(() {
      _disposed = true;
      final client = _client;
      _client = null;
      if (client != null) unawaited(client.dispose());
    });
    Future<void>.microtask(_boot);
    return const ConnectionState();
  }

  Future<void> _boot() async {
    if (_booted || _disposed) return;
    _booted = true;
    try {
      final credentials = await ref.read(secureStoreProvider).loadCredentials();
      if (_disposed) return;
      if (credentials == null) {
        state = const ConnectionState(status: LinkStatus.unpaired);
      } else {
        await _connect(credentials);
      }
    } on Exception catch (error) {
      if (!_disposed) {
        final friendly = friendlyErrorFor(error.toString());
        state = ConnectionState(
          status: LinkStatus.unpaired,
          error: friendly.message,
          errorAction: friendly.actionLabel,
        );
      }
    }
  }

  Future<void> pair({
    required ServerEndpoint endpoint,
    required String code,
    required String deviceName,
    bool fromQr = false,
  }) async {
    if (_disposed) return;
    state = state.copyWith(
      status: LinkStatus.pairing,
      error: null,
      errorAction: null,
    );
    try {
      final publicKey = await ref.read(deviceKeyProvider).publicKeyBase64();
      final result = await PairingService.pairWithFallback(
        endpoint: endpoint,
        code: code,
        device: deviceName,
        deviceKey: publicKey,
        fromQr: fromQr,
      );
      final credentials = DeviceCredentials(
        host: endpoint.host,
        port: endpoint.port,
        fingerprint: endpoint.fingerprint,
        token: result.token,
        deviceName: deviceName,
        deviceId: result.deviceId,
        serverIdentityFingerprint: result.serverIdentityFingerprint,
        trust: result.trust,
      );
      await ref.read(secureStoreProvider).saveCredentials(credentials);
      if (_disposed) return;
      await _connect(credentials);
    } on PairingException catch (error) {
      if (_disposed) return;
      final friendly = friendlyErrorFor(error.message, code: error.code);
      state = ConnectionState(
        status: LinkStatus.unpaired,
        error: friendly.message,
        errorAction: friendly.actionLabel,
      );
    } on Exception catch (error) {
      if (_disposed) return;
      final friendly = friendlyErrorFor(error.toString());
      state = ConnectionState(
        status: LinkStatus.unpaired,
        error: friendly.message,
        errorAction: friendly.actionLabel,
      );
    }
  }

  Future<void> _connect(DeviceCredentials credentials) async {
    final previous = _client;
    _client = null;
    if (previous != null) await previous.dispose();
    if (_disposed) return;

    late final DeskClient client;
    var current = credentials;
    final searchDiscovery = ref.read(discoverySearchProvider);
    client = DeskClient(
      credentials: credentials,
      deviceKey: ref.read(deviceKeyProvider),
      rediscover: (saved) async {
        try {
          final servers = await searchDiscovery();
          return [
            for (final server in servers)
              if (server.port > 0 && server.port <= 65535)
                ServerEndpoint(
                  host: server.host,
                  port: server.port,
                  fingerprint: saved.fingerprint,
                ),
          ];
        } catch (_) {
          return const <ServerEndpoint>[];
        }
      },
      onEndpointChanged: (endpoint) {
        if (_disposed || !identical(_client, client)) return;
        final updated = current.copyWith(
          host: endpoint.host,
          port: endpoint.port,
        );
        current = updated;
        state = state.copyWith(credentials: updated);
        unawaited(ref.read(secureStoreProvider).saveCredentials(updated));
      },
      onStatus: (status) {
        if (_disposed || !identical(_client, client)) return;
        state = state.copyWith(status: status);
      },
      onHello: (server, caps) {
        if (_disposed || !identical(_client, client)) return;
        final updated = current.copyWith(serverName: server);
        current = updated;
        state = state.copyWith(
          status: LinkStatus.connected,
          caps: caps,
          serverName: server,
          error: null,
          errorAction: null,
        );
        unawaited(ref.read(secureStoreProvider).saveCredentials(updated));
      },
      onCaps: (caps) {
        if (_disposed || !identical(_client, client)) return;
        state = state.copyWith(caps: caps);
      },
      onRtt: (rtt) {
        if (_disposed || !identical(_client, client)) return;
        state = state.copyWith(rttMs: rtt);
      },
      onPermissions: (permissions) {
        if (_disposed || !identical(_client, client)) return;
        state = state.copyWith(permissions: permissions);
      },
      onError: (message) {
        if (_disposed || !identical(_client, client)) return;
        final friendly = friendlyErrorFor(message);
        state = state.copyWith(
          error: friendly.message,
          errorAction: friendly.actionLabel,
        );
      },
      onAuthFailed: (message) {
        if (_disposed || !identical(_client, client)) return;
        final friendly = friendlyErrorFor(message, code: 'auth_failed');
        unawaited(_dropCredentials(friendly.message, friendly.actionLabel));
      },
      onFatal: (message) {
        if (_disposed || !identical(_client, client)) return;
        final friendly = friendlyErrorFor(message);
        state = state.copyWith(
          status: LinkStatus.error,
          error: friendly.message,
          errorAction: friendly.actionLabel,
        );
      },
    );
    _client = client;
    state = state.copyWith(
      status: LinkStatus.connecting,
      credentials: credentials,
      client: client,
      caps: const [],
      rttMs: null,
      error: null,
      serverName: credentials.serverName,
      permissions: const [],
    );
    await client.connect();
  }

  Future<void> _dropCredentials(String message, [String? action]) async {
    final client = _client;
    _client = null;
    if (client != null) await client.dispose();
    await ref.read(secureStoreProvider).clearCredentials();
    if (_disposed) return;
    state = ConnectionState(
      status: LinkStatus.unpaired,
      error: message,
      errorAction: action,
    );
  }

  void clearError() {
    if (_disposed) return;
    state = state.copyWith(error: null, errorAction: null);
  }

  Future<void> forget() async {
    final client = _client;
    _client = null;
    if (client != null) await client.dispose();
    await ref.read(secureStoreProvider).clearCredentials();
    if (_disposed) return;
    state = const ConnectionState(status: LinkStatus.unpaired);
  }

  Future<void> retry() async {
    final credentials = state.credentials;
    if (credentials == null) {
      _booted = false;
      await _boot();
      return;
    }
    await _connect(credentials);
  }
}

final connectionProvider =
    NotifierProvider<ConnectionController, ConnectionState>(
      ConnectionController.new,
    );
