import 'dart:async';
import 'dart:convert';
import 'dart:io';

class RelayBridge {
  RelayBridge({required this.relayUrl, required this.routeId});

  final String relayUrl;
  final String routeId;

  ServerSocket? _server;
  WebSocket? _relaySocket;
  StreamSubscription<dynamic>? _relaySubscription;
  StreamSubscription<dynamic>? _socketSubscription;
  Socket? _socket;
  bool _closed = false;

  static const Duration _timeout = Duration(seconds: 5);

  static bool _isLoopback(String host) {
    final value = host.toLowerCase();
    return value == '127.0.0.1' || value == 'localhost' || value == '::1';
  }

  String _httpBase() {
    var value = relayUrl.trim();
    if (value.startsWith('ws://')) {
      value = 'http://${value.substring(5)}';
    } else if (value.startsWith('wss://')) {
      value = 'https://${value.substring(6)}';
    }
    final uri = Uri.tryParse(value);
    if (uri == null || uri.host.isEmpty) {
      throw StateError('invalid relay URL');
    }
    final scheme = uri.scheme.toLowerCase();
    if (scheme != 'https' && scheme != 'http') {
      throw StateError('invalid relay URL');
    }
    if (scheme == 'http' && !_isLoopback(uri.host)) {
      throw StateError('relay requires HTTPS/WSS');
    }
    final port = uri.hasPort ? uri.port : (scheme == 'https' ? 443 : 80);
    return '$scheme://${uri.host}:$port';
  }

  void _validateWsUrl(String value) {
    final uri = Uri.tryParse(value);
    if (uri == null || uri.host.isEmpty) {
      throw StateError('invalid relay WebSocket URL');
    }
    final scheme = uri.scheme.toLowerCase();
    if (scheme == 'ws' && _isLoopback(uri.host)) return;
    if (scheme == 'wss') return;
    throw StateError('relay requires HTTPS/WSS');
  }

  Future<int> start() async {
    final base = _httpBase();
    final client = HttpClient()..connectionTimeout = _timeout;
    try {
      final request = await client
          .postUrl(Uri.parse('$base/match'))
          .timeout(_timeout);
      request.headers.contentType = ContentType.json;
      request.write(jsonEncode({'route_id': routeId}));
      final response = await request.close().timeout(_timeout);
      final body = await response.transform(utf8.decoder).join().timeout(_timeout);
      if (response.statusCode != 200) {
        throw StateError('relay match failed (${response.statusCode})');
      }
      final payload = jsonDecode(body);
      if (payload is! Map<String, dynamic>) {
        throw StateError('bad relay response');
      }
      final sessionToken = payload['session_token'];
      final relayWsUrl = payload['relay_url'];
      if (sessionToken is! String ||
          sessionToken.isEmpty ||
          relayWsUrl is! String ||
          relayWsUrl.isEmpty) {
        throw StateError('missing relay session');
      }
      _validateWsUrl(relayWsUrl);
      // Tokens travel only in the Authorization header, never in the URL.
      _relaySocket = await WebSocket.connect(
        relayWsUrl,
        headers: {'Authorization': 'Bearer $sessionToken'},
      ).timeout(_timeout);
      _server = await ServerSocket.bind(InternetAddress.loopbackIPv4, 0);
      final port = _server!.port;
      unawaited(_acceptAndBridge());
      return port;
    } catch (_) {
      await close();
      rethrow;
    } finally {
      client.close(force: true);
    }
  }

  Future<void> _acceptAndBridge() async {
    final server = _server;
    final relaySocket = _relaySocket;
    if (server == null || relaySocket == null) return;
    Socket socket;
    try {
      socket = await server.first;
    } catch (_) {
      return;
    }
    try {
      await server.close();
    } catch (_) {}
    _socket = socket;

    _relaySubscription = relaySocket.listen(
      (data) {
        if (_closed) return;
        try {
          if (data is List<int>) {
            socket.add(data);
          } else if (data is String) {
            // Relay carries opaque binary bytes only.
            relaySocket.close(4409, 'binary frames only');
          }
        } catch (_) {}
      },
      onDone: () {
        try {
          socket.close();
        } catch (_) {}
      },
      onError: (_) {
        try {
          socket.close();
        } catch (_) {}
      },
      cancelOnError: false,
    );

    _socketSubscription = socket.listen(
      (data) {
        if (_closed) return;
        try {
          relaySocket.add(data);
        } catch (_) {}
      },
      onDone: () {
        try {
          relaySocket.close();
        } catch (_) {}
      },
      onError: (_) {
        try {
          relaySocket.close();
        } catch (_) {}
      },
      cancelOnError: false,
    );
  }

  Future<void> close() async {
    _closed = true;
    await _cancel(_socketSubscription);
    _socketSubscription = null;
    await _cancel(_relaySubscription);
    _relaySubscription = null;
    await _closeQuietly(_socket);
    _socket = null;
    await _closeQuietly(_relaySocket);
    _relaySocket = null;
    await _closeQuietly(_server);
    _server = null;
  }

  Future<void> _cancel(StreamSubscription<dynamic>? sub) async {
    if (sub == null) return;
    try {
      await sub.cancel();
    } catch (_) {}
  }

  Future<void> _closeQuietly(Object? target) async {
    if (target == null) return;
    try {
      await (target as dynamic).close();
    } catch (_) {}
  }
}
