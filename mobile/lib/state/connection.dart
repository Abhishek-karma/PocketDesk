import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/client.dart';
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
    this.serverName = '',
    this.pendingApproval = false,
    this.permissions = const [],
  });

  final LinkStatus status;
  final DeviceCredentials? credentials;
  final DeskClient? client;
  final List<String> caps;
  final int? rttMs;
  final String? error;
  final String serverName;
  final bool pendingApproval;
  final List<String> permissions;

  bool get hasCredentials => credentials != null;

  ConnectionState copyWith({
    LinkStatus? status,
    Object? credentials = _unset,
    Object? client = _unset,
    List<String>? caps,
    Object? rttMs = _unset,
    Object? error = _unset,
    String? serverName,
    bool? pendingApproval,
    List<String>? permissions,
  }) =>
      ConnectionState(
        status: status ?? this.status,
        credentials: identical(credentials, _unset)
            ? this.credentials
            : credentials as DeviceCredentials?,
        client: identical(client, _unset) ? this.client : client as DeskClient?,
        caps: caps ?? this.caps,
        rttMs: identical(rttMs, _unset) ? this.rttMs : rttMs as int?,
        error: identical(error, _unset) ? this.error : error as String?,
        serverName: serverName ?? this.serverName,
        pendingApproval: pendingApproval ?? this.pendingApproval,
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
        state = ConnectionState(
          status: LinkStatus.unpaired,
          error: error.toString(),
        );
      }
    }
  }

  Future<void> pair({
    required ServerEndpoint endpoint,
    required String code,
    required String deviceName,
  }) async {
    if (_disposed) return;
    state = state.copyWith(
      status: LinkStatus.pairing,
      error: null,
    );
    try {
      final publicKey = await ref.read(deviceKeyProvider).publicKeyBase64();
      PairingResult result;
      try {
        result = await PairingService.pairV2(
          endpoint: endpoint,
          code: code,
          device: deviceName,
          deviceKey: publicKey,
        );
      } on PairingException catch (error) {
        // Old LAN servers do not know pair_request; allow the v1 HTTP path
        // only for a server that has no v2 pairing support.
        if (error.code == 'unknown_type' ||
            error.code == 'unsupported' ||
            error.code == 'closed') {
          result = await PairingService.pair(
            endpoint: endpoint,
            code: code,
            device: deviceName,
            publicKey: publicKey,
          );
        } else {
          rethrow;
        }
      }
      final credentials = DeviceCredentials(
        host: endpoint.host,
        port: endpoint.port,
        fingerprint: endpoint.fingerprint,
        token: result.token,
        deviceName: deviceName,
        deviceId: result.deviceId,
        serverIdentityFingerprint: result.serverIdentityFingerprint,
        relayUrl: result.relayUrl,
        routeId: result.routeId,
        trust: result.trust,
      );
      await ref.read(secureStoreProvider).saveCredentials(credentials);
      if (_disposed) return;
      await _connect(credentials);
    } on PairingException catch (error) {
      if (_disposed) return;
      state = ConnectionState(
        status: LinkStatus.unpaired,
        error: error.message,
      );
    } on Exception catch (error) {
      if (_disposed) return;
      state = ConnectionState(
        status: LinkStatus.unpaired,
        error: error.toString(),
      );
    }
  }

  Future<void> _connect(DeviceCredentials credentials) async {
    final previous = _client;
    _client = null;
    if (previous != null) await previous.dispose();
    if (_disposed) return;

    late final DeskClient client;
    client = DeskClient(
      credentials: credentials,
      deviceKey: ref.read(deviceKeyProvider),
      onStatus: (status) {
        if (_disposed || !identical(_client, client)) return;
        state = state.copyWith(status: status);
      },
      onHello: (server, caps) {
        if (_disposed || !identical(_client, client)) return;
        final updated = credentials.copyWith(serverName: server);
        state = state.copyWith(
          status: LinkStatus.connected,
          caps: caps,
          serverName: server,
          error: null,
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
      onPending: (pending) {
        if (_disposed || !identical(_client, client)) return;
        if (pending) {
          state = state.copyWith(pendingApproval: true, error: null);
        } else {
          state = state.copyWith(pendingApproval: false, error: null);
        }
      },
      onTrust: (trust) {
        if (_disposed || !identical(_client, client)) return;
        final current = state.credentials;
        if (current == null || current.trust == trust) return;
        final updated = current.copyWith(trust: trust);
        state = state.copyWith(credentials: updated);
        unawaited(ref.read(secureStoreProvider).saveCredentials(updated));
      },
      onError: (message) {
        if (_disposed || !identical(_client, client)) return;
        final readable =
            message == 'permission denied' ? 'Permission denied by the PC' : message;
        state = state.copyWith(error: readable);
      },
      onAuthFailed: (message) {
        if (_disposed || !identical(_client, client)) return;
        unawaited(_dropCredentials(message));
      },
      onFatal: (message) {
        if (_disposed || !identical(_client, client)) return;
        state = state.copyWith(
          status: LinkStatus.error,
          error: message,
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
      pendingApproval: false,
      permissions: const [],
    );
    await client.connect();
  }

  Future<void> approve(String code) async {
    final client = _client;
    if (client == null) return;
    final trimmed = code.trim();
    if (!RegExp(r'^\d{6}$').hasMatch(trimmed)) {
      state = state.copyWith(error: 'Enter the 6-digit approval code');
      return;
    }
    state = state.copyWith(error: null);
    if (!client.approve(trimmed)) {
      state = state.copyWith(error: 'Not connected');
    }
  }

  Future<void> _dropCredentials(String message) async {
    final client = _client;
    _client = null;
    if (client != null) await client.dispose();
    await ref.read(secureStoreProvider).clearCredentials();
    if (_disposed) return;
    state = ConnectionState(
      status: LinkStatus.unpaired,
      error: message,
    );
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
