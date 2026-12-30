part of 'client.dart';

extension DeskClientTransport on DeskClient {
  void _onStreamError(Object error) {
    if (!_manualClose) onError('Connection error');
  }

  void _onDone() {
    final closeCode = _socket?.closeCode;
    _ready = false;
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
    if (closeCode == 4407) {
      _manualClose = true;
      onFatal('Phone clock is out of sync with the PC.');
      return;
    }
    if (closeCode == 4402 || closeCode == 4403) {
      _manualClose = true;
      onFatal(
        closeCode == 4403
            ? 'Device key required to connect'
            : 'Unsupported protocol version',
      );
      return;
    }
    if (closeCode == 4426) {
      _manualClose = true;
      onStatus(LinkStatus.error);
      onFatal('Server identity key changed. Re-pair this device.');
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
    _pingTimer = Timer.periodic(pingInterval, (_) => _sendPing());
  }

  void _sendPing() {
    if (!_ready) return;
    final lastPong = _lastPongAt;
    if (lastPong != null && DateTime.now().difference(lastPong) > pongTimeout) {
      _handlePongTimeout();
      return;
    }
    send({'t': 'ping', 'n': DateTime.now().millisecondsSinceEpoch});
  }

  void _handlePongTimeout() {
    if (_disposed || _manualClose) return;
    _ready = false;
    _stopPing();
    _handshakeTimer?.cancel();
    unawaited(_dropDeadConnection());
  }

  Future<void> _dropDeadConnection() async {
    await _closeTransport();
    if (_disposed || _manualClose) return;
    onStatus(LinkStatus.reconnecting);
    _scheduleReconnect();
  }

  void _stopPing() {
    _pingTimer?.cancel();
    _pingTimer = null;
  }

  void _sendRaw(Map<String, dynamic> message) {
    _channel?.sink.add(jsonEncode(message));
  }

  Future<void> _closeTransport() async {
    await _subscription?.cancel();
    _subscription = null;
    _socket?.close();
    _socket = null;
    _channel = null;
    _http?.close(force: true);
    _http = null;
  }
}
