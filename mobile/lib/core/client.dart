import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

import 'package:web_socket_channel/io.dart';

import 'device_key.dart';
import 'models.dart';
import 'pinning.dart';
import 'protocol.dart';

part 'client_transport.dart';

enum _TryConnectResult { connected, failed, pinFailed, aborted }

class DeskClient {
  DeskClient({
    required this.credentials,
    this.deviceKey,
    required this.onStatus,
    required this.onHello,
    required this.onCaps,
    required this.onRtt,
    required this.onError,
    required this.onAuthFailed,
    required this.onFatal,
    this.onPermissions,
    this.rediscover,
    this.onEndpointChanged,
    this.pingInterval = const Duration(seconds: 5),
    this.pongTimeout = const Duration(seconds: 15),
  }) {
    _activeEndpoint = credentials.endpoint;
  }

  final DeviceCredentials credentials;
  final DeviceKeyService? deviceKey;
  final void Function(LinkStatus status) onStatus;
  final void Function(String server, List<String> caps) onHello;
  final void Function(List<String> caps) onCaps;
  final void Function(int rttMs) onRtt;
  final void Function(String message) onError;
  final void Function(String message) onAuthFailed;
  final void Function(String message) onFatal;
  final void Function(List<String> permissions)? onPermissions;
  final Future<List<ServerEndpoint>> Function(DeviceCredentials credentials)?
  rediscover;
  final void Function(ServerEndpoint endpoint)? onEndpointChanged;
  final Duration pingInterval;
  final Duration pongTimeout;
  late ServerEndpoint _activeEndpoint;

  final StreamController<ScreenInfo> _screenInfos =
      StreamController<ScreenInfo>.broadcast();
  final StreamController<Uint8List> _screenFrames =
      StreamController<Uint8List>.broadcast();
  final StreamController<Map<String, dynamic>> _fileEvents =
      StreamController<Map<String, dynamic>>.broadcast();
  final StreamController<Map<String, dynamic>> _clipboardEvents =
      StreamController<Map<String, dynamic>>.broadcast();
  final StreamController<Map<String, dynamic>> _clipboardChanges =
      StreamController<Map<String, dynamic>>.broadcast();
  final StreamController<Map<String, dynamic>> _serverErrors =
      StreamController<Map<String, dynamic>>.broadcast();
  final StreamController<Map<String, dynamic>> _audioEvents =
      StreamController<Map<String, dynamic>>.broadcast();
  final StreamController<Uint8List> _audioFrames =
      StreamController<Uint8List>.broadcast();

  Stream<ScreenInfo> get screenInfos => _screenInfos.stream;
  Stream<Uint8List> get screenFrames => _screenFrames.stream;
  Stream<Map<String, dynamic>> get fileEvents => _fileEvents.stream;
  Stream<Map<String, dynamic>> get clipboardEvents => _clipboardEvents.stream;
  Stream<Map<String, dynamic>> get clipboardChanges => _clipboardChanges.stream;
  Stream<Map<String, dynamic>> get serverErrors => _serverErrors.stream;
  Stream<Map<String, dynamic>> get audioEvents => _audioEvents.stream;
  Stream<Uint8List> get audioFrames => _audioFrames.stream;

  WebSocket? _socket;
  IOWebSocketChannel? _channel;
  StreamSubscription<dynamic>? _subscription;
  HttpClient? _http;
  Timer? _pingTimer;
  Timer? _reconnectTimer;
  Timer? _handshakeTimer;
  DateTime? _lastPongAt;
  bool _ready = false;
  bool _opening = false;
  bool _manualClose = false;
  bool _disposed = false;
  int _attempt = 0;
  final Random _random = Random();

  Future<void> connect() async {
    _manualClose = false;
    _attempt = 0;
    await _open();
  }

  /// Trigger an immediate reconnect after returning from background, or drop
  /// and reconnect if no pong arrived recently.
  void reconnectIfNeeded() {
    if (_disposed || _manualClose) return;
    if (_ready && _socket != null) {
      final lastPong = _lastPongAt;
      if (lastPong != null && DateTime.now().difference(lastPong) > pongTimeout) {
        _handlePongTimeout();
        return;
      }
      _sendPing();
      return;
    }
    if (_opening) return;
    _reconnectTimer?.cancel();
    _attempt = 0;
    unawaited(_open());
  }

  Future<void> _open() async {
    if (_disposed || _manualClose || _opening) return;
    _opening = true;
    _reconnectTimer?.cancel();
    _handshakeTimer?.cancel();
    _stopPing();
    await _closeTransport();
    _ready = false;
    onStatus(_attempt == 0 ? LinkStatus.connecting : LinkStatus.reconnecting);
    final candidates = <ServerEndpoint>[_activeEndpoint];
    var rediscovered = false;
    var pinFailure = false;
    try {
      while (candidates.isNotEmpty) {
        if (_disposed || _manualClose) return;
        final endpoint = candidates.removeAt(0);
        final result = await _tryConnect(endpoint);
        if (result == _TryConnectResult.aborted) return;
        if (result == _TryConnectResult.connected) {
          if (endpoint.host != _activeEndpoint.host ||
              endpoint.port != _activeEndpoint.port) {
            _activeEndpoint = endpoint;
            onEndpointChanged?.call(endpoint);
          }
          return;
        }
        if (endpoint.host == _activeEndpoint.host &&
            endpoint.port == _activeEndpoint.port &&
            result == _TryConnectResult.pinFailed) {
          pinFailure = true;
        }
        if (!rediscovered) {
          rediscovered = true;
          final found = await _rediscoverCandidates();
          if (_disposed || _manualClose) return;
          for (final candidate in found) {
            if (candidate.host == _activeEndpoint.host &&
                candidate.port == _activeEndpoint.port) {
              continue;
            }
            if (!candidates.any(
              (item) =>
                  item.host == candidate.host && item.port == candidate.port,
            )) {
              candidates.add(candidate);
            }
          }
        }
      }
      if (pinFailure) {
        _failPin();
      } else {
        _scheduleReconnect();
      }
    } finally {
      _opening = false;
    }
  }

  Future<List<ServerEndpoint>> _rediscoverCandidates() async {
    final callback = rediscover;
    if (callback == null) return const [];
    try {
      final endpoints = await callback(credentials);
      return endpoints
          .where(
            (endpoint) =>
                endpoint.host.isNotEmpty &&
                endpoint.port > 0 &&
                endpoint.port <= 65535,
          )
          .toList(growable: false);
    } catch (_) {
      return const [];
    }
  }

  Future<_TryConnectResult> _tryConnect(ServerEndpoint endpoint) async {
    final baseUri = Uri(
      scheme: 'https',
      host: endpoint.host,
      port: endpoint.port,
    );
    final wsUri = Uri(
      scheme: 'wss',
      host: endpoint.host,
      port: endpoint.port,
      path: '/ws',
    );
    final http = pinnedHttpClient(credentials.fingerprint);
    try {
      // Force the TLS handshake before the WebSocket upgrade so a changed
      // certificate is a hard identity failure, not a reconnect loop.
      await (() async {
        final probe = await http.getUrl(baseUri);
        final probeResponse = await probe.close();
        await probeResponse.drain<void>();
      })().timeout(const Duration(seconds: 5));
      final socket = await WebSocket.connect(
        wsUri.toString(),
        customClient: http,
      ).timeout(const Duration(seconds: 10));
      if (_disposed || _manualClose) {
        await socket.close();
        http.close(force: true);
        return _TryConnectResult.aborted;
      }
      _http = http;
      _socket = socket;
      _channel = IOWebSocketChannel(socket);
      _subscription = _channel!.stream.listen(
        _onData,
        onError: _onStreamError,
        onDone: _onDone,
        cancelOnError: false,
      );
      final usesV2 =
          credentials.deviceId.isNotEmpty &&
          credentials.serverIdentityFingerprint.isNotEmpty &&
          deviceKey != null;
      if (!usesV2) {
        _sendRaw({
          't': 'hello',
          'v': 1,
          'token': credentials.token,
          'device': credentials.deviceName,
        });
      }
      // v2 clients wait for the challenge, then send hello_v2 with its nonce.
      _handshakeTimer = Timer(const Duration(seconds: 8), () {
        if (!_ready) _socket?.close();
      });
      return _TryConnectResult.connected;
    } on TlsException {
      http.close(force: true);
      return _TryConnectResult.pinFailed;
    } on WebSocketException catch (error) {
      http.close(force: true);
      if (error.message.contains('CERTIFICATE')) {
        return _TryConnectResult.pinFailed;
      }
      return _TryConnectResult.failed;
    } on HttpException {
      http.close(force: true);
      return _TryConnectResult.failed;
    } on SocketException {
      http.close(force: true);
      return _TryConnectResult.failed;
    } on TimeoutException {
      http.close(force: true);
      return _TryConnectResult.failed;
    } catch (_) {
      http.close(force: true);
      return _TryConnectResult.failed;
    }
  }

  void _failPin() {
    _manualClose = true;
    onError('Certificate fingerprint mismatch. Re-scan the PC QR code.');
    onStatus(LinkStatus.error);
    _closeTransport();
  }

  void _onData(dynamic data) {
    if (data is String) {
      final message = parseJsonObject(data);
      if (message == null) return;
      _handleJson(message);
      return;
    }
    if (data is List<int>) {
      final bytes = data is Uint8List ? data : Uint8List.fromList(data);
      if (bytes.isNotEmpty && bytes[0] == 0x01) _screenFrames.add(bytes);
      if (bytes.isNotEmpty && bytes[0] == 0x03) _audioFrames.add(bytes);
    }
  }

  void _handleJson(Map<String, dynamic> message) {
    final type = message['t'];
    if (type == 'challenge') {
      final v = message['v'];
      final methods = message['methods'];
      final nonce = message['nonce'];
      final identity = message['identity'];
      if (deviceKey != null &&
          credentials.deviceId.isNotEmpty &&
          credentials.serverIdentityFingerprint.isNotEmpty) {
        if (v != 2 || methods is! List || !methods.contains('device_key')) {
          _manualClose = true;
          onError('Server does not support v2 device keys.');
          onStatus(LinkStatus.error);
          _socket?.close(4402);
          return;
        }
        if (identity is String &&
            identity.isNotEmpty &&
            identity.toLowerCase() !=
                credentials.serverIdentityFingerprint.toLowerCase()) {
          _manualClose = true;
          onError('Server identity key changed. Re-pair this device.');
          onStatus(LinkStatus.error);
          _socket?.close(4426);
          return;
        }
        if (nonce is! String || nonce.isEmpty) return;
        unawaited(_sendHelloV2(nonce));
      }
      return;
    }
    if (type == 'hello_ok') {
      final serverFingerprint = message['fingerprint'];
      if (credentials.serverIdentityFingerprint.isNotEmpty &&
          (serverFingerprint is! String ||
              serverFingerprint.toLowerCase() !=
                  credentials.serverIdentityFingerprint.toLowerCase())) {
        _manualClose = true;
        onError('Server identity key changed. Re-pair this device.');
        onStatus(LinkStatus.error);
        _socket?.close(4426);
        return;
      }
      _ready = true;
      _lastPongAt = DateTime.now();
      _handshakeTimer?.cancel();
      _attempt = 0;
      final permissions = message['permissions'] is List
          ? (message['permissions'] as List).whereType<String>().toList()
          : <String>[];
      final caps = _caps(message['caps']);
      onHello(
        message['server'] is String ? message['server'] as String : '',
        caps,
      );
      onPermissions?.call(permissions);
      onStatus(LinkStatus.connected);
      _startPing();
    } else if (type == 'permissions') {
      if (message['permissions'] is List) {
        onPermissions?.call(
          (message['permissions'] as List).whereType<String>().toList(),
        );
      }
    } else if (type == 'pong') {
      _lastPongAt = DateTime.now();
      final n = message['n'];
      if (n is int) onRtt(DateTime.now().millisecondsSinceEpoch - n);
    } else if (type == 'caps') {
      onCaps(_caps(message['caps']));
    } else if (type == 'screen_info') {
      final info = ScreenInfo.fromJson(message);
      if (info != null) _screenInfos.add(info);
    } else if (type == 'file_progress' ||
        type == 'file_ok' ||
        type == 'file_credit') {
      _fileEvents.add(message);
    } else if (type == 'clipboard_ok' || type == 'clipboard_data') {
      _clipboardEvents.add(message);
    } else if (type == 'clipboard_changed') {
      _clipboardChanges.add(message);
    } else if (type == 'audio_started' || type == 'audio_stopped') {
      _audioEvents.add(message);
    } else if (type == 'error') {
      final code = message['code'] is String ? message['code'] as String : '';
      if (message['id'] is String) {
        _fileEvents.add(message);
        return;
      }
      _serverErrors.add(message);
      final text = message['msg'] is String ? message['msg'] as String : code;
      if (code == 'auth_failed' ||
          code == 'unsupported' ||
          code == 'clock_skew') {
        _manualClose = true;
        final reason = message['msg'] is String
            ? message['msg'] as String
            : 'Connection rejected';
        if (code == 'auth_failed') {
          onAuthFailed(reason);
        } else if (code == 'clock_skew') {
          onFatal('Phone clock is out of sync with the PC.');
        } else {
          onFatal(reason);
        }
        _socket?.close();
        return;
      }
      onError(text);
    }
  }

  Future<void> _sendHelloV2(String nonce) async {
    if (deviceKey == null) return;
    try {
      final signature = await deviceKey!.signBase64(
        '${credentials.deviceId}:$nonce:${credentials.serverIdentityFingerprint}',
      );
      if (_disposed || _manualClose || _channel == null) return;
      _sendRaw({
        't': 'hello_v2',
        'v': 2,
        'device_id': credentials.deviceId,
        'nonce': nonce,
        'signature': signature,
        'timestamp': DateTime.now().millisecondsSinceEpoch ~/ 1000,
      });
    } catch (_) {
      if (!_disposed && !_manualClose) {
        onError('Could not sign handshake with device key.');
        onStatus(LinkStatus.error);
        _socket?.close();
      }
    }
  }

  List<String> _caps(dynamic value) =>
      value is List ? value.whereType<String>().toList() : <String>[];

  bool send(Map<String, dynamic> message) {
    if (!_ready || _channel == null) return false;
    _channel!.sink.add(jsonEncode(message));
    return true;
  }

  bool sendBinary(Uint8List data) {
    if (!_ready || _channel == null) return false;
    _channel!.sink.add(data);
    return true;
  }

  void ackScreen(int sequence) {
    send({'t': 'screen_ack', 'seq': sequence});
  }

  Future<void> close() async {
    _manualClose = true;
    _reconnectTimer?.cancel();
    _handshakeTimer?.cancel();
    _stopPing();
    await _closeTransport();
  }

  Future<void> dispose() async {
    _disposed = true;
    await close();
    await _screenInfos.close();
    await _screenFrames.close();
    await _fileEvents.close();
    await _clipboardEvents.close();
    await _clipboardChanges.close();
    await _serverErrors.close();
    await _audioEvents.close();
    await _audioFrames.close();
  }
}
