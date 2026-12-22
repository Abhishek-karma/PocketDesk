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
import 'relay_bridge.dart';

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
    this.onPending,
    this.onPermissions,
    this.onTrust,
  });

  final DeviceCredentials credentials;
  final DeviceKeyService? deviceKey;
  final void Function(LinkStatus status) onStatus;
  final void Function(String server, List<String> caps) onHello;
  final void Function(List<String> caps) onCaps;
  final void Function(int rttMs) onRtt;
  final void Function(String message) onError;
  final void Function(String message) onAuthFailed;
  final void Function(String message) onFatal;
  final void Function(bool pending)? onPending;
  final void Function(List<String> permissions)? onPermissions;
  final void Function(String trust)? onTrust;

  final StreamController<ScreenInfo> _screenInfos =
      StreamController<ScreenInfo>.broadcast();
  final StreamController<Uint8List> _screenFrames =
      StreamController<Uint8List>.broadcast();
  final StreamController<Map<String, dynamic>> _fileEvents =
      StreamController<Map<String, dynamic>>.broadcast();
  final StreamController<Map<String, dynamic>> _serverErrors =
      StreamController<Map<String, dynamic>>.broadcast();

  Stream<ScreenInfo> get screenInfos => _screenInfos.stream;
  Stream<Uint8List> get screenFrames => _screenFrames.stream;
  Stream<Map<String, dynamic>> get fileEvents => _fileEvents.stream;
  Stream<Map<String, dynamic>> get serverErrors => _serverErrors.stream;

  WebSocket? _socket;
  IOWebSocketChannel? _channel;
  RelayBridge? _relayBridge;
  StreamSubscription<dynamic>? _subscription;
  HttpClient? _http;
  Timer? _pingTimer;
  Timer? _reconnectTimer;
  Timer? _handshakeTimer;
  bool _ready = false;
  bool _pendingApproval = false;
  bool _manualClose = false;
  bool _disposed = false;
  bool _relayFailed = false;
  int _attempt = 0;
  final Random _random = Random();

  Future<void> connect() async {
    _manualClose = false;
    _relayFailed = false;
    _attempt = 0;
    await _open();
  }

  Future<void> _open() async {
    if (_disposed || _manualClose) return;
    _reconnectTimer?.cancel();
    _handshakeTimer?.cancel();
    _stopPing();
    await _closeTransport();
    _ready = false;
    onStatus(_attempt == 0 ? LinkStatus.connecting : LinkStatus.reconnecting);
    int? proxyPort;
    if (!_relayFailed &&
        credentials.relayUrl.isNotEmpty &&
        credentials.routeId.isNotEmpty) {
      await _closeRelayBridge();
      _relayBridge = RelayBridge(
        relayUrl: credentials.relayUrl,
        routeId: credentials.routeId,
      );
      try {
        proxyPort = await _relayBridge!.start();
      } catch (_) {
        // Relay match failed (stale route or relay down). Try the LAN
        // endpoint directly so a paired phone on the local network still works.
        await _closeRelayBridge();
        _relayFailed = true;
      }
    }
    final targetHost = proxyPort == null ? credentials.endpoint.host : '127.0.0.1';
    final targetPort = proxyPort ?? credentials.endpoint.port;
    final baseUri = Uri(scheme: 'https', host: targetHost, port: targetPort);
    final wsUri = Uri(scheme: 'wss', host: targetHost, port: targetPort, path: '/ws');
    _http = pinnedHttpClient(credentials.fingerprint);
    try {
      // Force the TLS handshake before the WebSocket upgrade so a changed
      // certificate is a hard identity failure, not a reconnect loop.
      final probe = await _http!
          .getUrl(baseUri)
          .timeout(const Duration(seconds: 5));
      final probeResponse = await probe.close();
      await probeResponse.drain<void>();
      final socket = await WebSocket.connect(
        wsUri.toString(),
        customClient: _http,
      ).timeout(const Duration(seconds: 10));
      if (_disposed || _manualClose) {
        await socket.close();
        return;
      }
      _socket = socket;
      _channel = IOWebSocketChannel(socket);
      _subscription = _channel!.stream.listen(
        _onData,
        onError: _onStreamError,
        onDone: _onDone,
        cancelOnError: false,
      );
      final usesV2 = credentials.deviceId.isNotEmpty &&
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
    } on HandshakeException {
      _failPin();
    } on WebSocketException catch (error) {
      if (error.message.contains('CERTIFICATE')) {
        _failPin();
      } else {
        _scheduleReconnect();
      }
    } on SocketException {
      _scheduleReconnect();
    } on TimeoutException {
      _scheduleReconnect();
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
    }
  }

  void _handleJson(Map<String, dynamic> message) {
    final type = message['t'];
    if (type == 'challenge') {
      final v = message['v'];
      final methods = message['methods'];
      final nonce = message['nonce'];
      if (deviceKey != null &&
          credentials.deviceId.isNotEmpty &&
          credentials.serverIdentityFingerprint.isNotEmpty) {
        if (v != 2 ||
            (methods is List && !methods.contains('device_key'))) {
          _manualClose = true;
          onError('Server does not support v2 device keys.');
          _socket?.close(4402);
          return;
        }
        if (nonce is! String) return;
        _sendHelloV2(nonce);
      }
      return;
    }
    if (type == 'hello_ok') {
      final serverFingerprint = message['fingerprint'];
      if (serverFingerprint is String &&
          credentials.serverIdentityFingerprint.isNotEmpty &&
          serverFingerprint.toLowerCase() !=
              credentials.serverIdentityFingerprint.toLowerCase()) {
        _manualClose = true;
        onError('Server identity key changed. Re-pair this device.');
        _socket?.close(4426);
        return;
      }
      _ready = true;
      _handshakeTimer?.cancel();
      _attempt = 0;
      final pending = message['pending'] == true;
      _pendingApproval = pending;
      final permissions = message['permissions'] is List
          ? (message['permissions'] as List).whereType<String>().toList()
          : <String>[];
      final caps = _caps(message['caps']);
      onHello(message['server'] is String ? message['server'] as String : '', caps);
      onPermissions?.call(permissions);
      onPending?.call(pending);
      onStatus(LinkStatus.connected);
      _startPing();
    } else if (type == 'session_approved') {
      _pendingApproval = false;
      onPending?.call(false);
    } else if (type == 'permissions') {
      if (message['permissions'] is List) {
        onPermissions?.call(
          (message['permissions'] as List).whereType<String>().toList(),
        );
      }
    } else if (type == 'trust_changed') {
      if (message['trust'] is String) {
        onTrust?.call(message['trust'] as String);
      }
      if (message['permissions'] is List) {
        onPermissions?.call(
          (message['permissions'] as List).whereType<String>().toList(),
        );
      }
    } else if (type == 'pong') {
      final n = message['n'];
      if (n is int) onRtt(DateTime.now().millisecondsSinceEpoch - n);
    } else if (type == 'caps') {
      onCaps(_caps(message['caps']));
    } else if (type == 'screen_info') {
      final info = ScreenInfo.fromJson(message);
      if (info != null) _screenInfos.add(info);
    } else if (type == 'file_progress' || type == 'file_ok') {
      _fileEvents.add(message);
    } else if (type == 'error') {
      final code = message['code'] is String ? message['code'] as String : '';
      if (message['id'] is String) {
        _fileEvents.add(message);
        return;
      }
      _serverErrors.add(message);
      final text = message['msg'] is String
          ? message['msg'] as String
          : code;
      if (_pendingApproval &&
          (code == 'auth_failed' ||
              code == 'rate_limited' ||
              code == 'not_approved')) {
        // Wrong approval code or lockout: keep the pending session and
        // do not drop the paired device credentials.
        onError(text);
        return;
      }
      if (code == 'auth_failed' || code == 'unsupported') {
        _manualClose = true;
        final reason = message['msg'] is String
            ? message['msg'] as String
            : 'Connection rejected';
        if (code == 'auth_failed') {
          onAuthFailed(reason);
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
    final signature = await deviceKey!.signBase64(
      '${credentials.deviceId}:$nonce:${credentials.serverIdentityFingerprint}',
    );
    _sendRaw({
      't': 'hello_v2',
      'v': 2,
      'device_id': credentials.deviceId,
      'nonce': nonce,
      'signature': signature,
      'timestamp': DateTime.now().millisecondsSinceEpoch ~/ 1000,
    });
  }

  List<String> _caps(dynamic value) =>
      value is List ? value.whereType<String>().toList() : <String>[];

  void _onStreamError(Object error) {
    if (!_manualClose) onError('Connection error');
  }

  void _onDone() {
    final closeCode = _socket?.closeCode;
    _ready = false;
    _pendingApproval = false;
    _handshakeTimer?.cancel();
    _stopPing();
    _subscription = null;
    _socket = null;
    _channel = null;
    _http?.close(force: true);
    _http = null;
    if (_manualClose || _disposed) return;
    if (closeCode == 4401) {
      _manualClose = true;
      onAuthFailed('Device revoked or token expired');
      return;
    }
    if (closeCode == 4402) {
      _manualClose = true;
      onFatal('Unsupported protocol version');
      return;
    }
    onStatus(LinkStatus.reconnecting);
    _scheduleReconnect();
  }

  void _scheduleReconnect() {
    if (_manualClose || _disposed) return;
    _reconnectTimer?.cancel();
    const seconds = [1, 2, 4, 8, 10];
    final base = seconds[min(_attempt, seconds.length - 1)];
    final jitter = 0.8 + _random.nextDouble() * 0.4;
    _attempt += 1;
    _reconnectTimer = Timer(
      Duration(milliseconds: (base * 1000 * jitter).round()),
      _open,
    );
  }

  void _startPing() {
    _stopPing();
    _sendPing();
    _pingTimer = Timer.periodic(const Duration(seconds: 5), (_) => _sendPing());
  }

  void _sendPing() {
    send({'t': 'ping', 'n': DateTime.now().millisecondsSinceEpoch});
  }

  void _stopPing() {
    _pingTimer?.cancel();
    _pingTimer = null;
  }

  void _sendRaw(Map<String, dynamic> message) {
    _channel?.sink.add(jsonEncode(message));
  }

  bool send(Map<String, dynamic> message) {
    if (!_ready || _channel == null) return false;
    _channel!.sink.add(jsonEncode(message));
    return true;
  }

  bool approve(String code) {
    if (!_ready || _channel == null) return false;
    _channel!.sink.add(jsonEncode({'t': 'approve_request', 'code': code}));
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

  Future<void> _closeRelayBridge() async {
    final bridge = _relayBridge;
    _relayBridge = null;
    if (bridge != null) await bridge.close();
  }

  Future<void> _closeTransport() async {
    await _subscription?.cancel();
    _subscription = null;
    _socket?.close();
    _socket = null;
    _channel = null;
    _http?.close(force: true);
    _http = null;
    await _closeRelayBridge();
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
    await _serverErrors.close();
  }
}
