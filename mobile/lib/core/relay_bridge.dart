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

  String _httpBase() {
    var value = relayUrl.trim();
    if (value.startsWith('ws://')) {
      value = 'http://${value.substring(5)}';
    } else if (value.startsWith('wss://')) {
      value = 'https://${value.substring(6)}';
    }
    final uri = Uri.tryParse(value);
    if (uri == null || uri.host.isEmpty) {
      return value;
    }
    final port = uri.hasPort ? uri.port : (uri.scheme == 'https' ? 443 : 80);
    return '${uri.scheme}://${uri.host}:$port';
  }

  Future<int> start() async {
    final base = _httpBase();
    // Match with the relay to obtain a session token.
    final client = HttpClient();
    try {
      final request = await client.postUrl(Uri.parse('$base/match'));
      request.headers.contentType = ContentType.json;
      request.write(jsonEncode({'route_id': routeId}));
      final response = await request.close();
      final body = await response.transform(utf8.decoder).join();
      final payload = jsonDecode(body);
      if (payload is! Map<String, dynamic>) {
        throw StateError('bad relay response');
      }
      final sessionToken = payload['session_token'];
      final relayWsUrl = payload['relay_url'];
      if (sessionToken is! String || relayWsUrl is! String) {
        throw StateError('missing relay session');
      }
      // Connect to the relay as the phone.
      final wsUrl = '$relayWsUrl?token=${Uri.encodeQueryComponent(sessionToken)}&role=phone';
      _relaySocket = await WebSocket.connect(wsUrl);
      // Open a local TCP port and bridge the first client connection.
      _server = await ServerSocket.bind(InternetAddress.loopbackIPv4, 0);
      final port = _server!.port;
      unawaited(_acceptAndBridge());
      return port;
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
            socket.write(data);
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
