import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

import '../../core/discovery.dart';
import '../../core/models.dart';
import '../../state/connection.dart';

class ConnectScreen extends ConsumerStatefulWidget {
  const ConnectScreen({super.key});

  @override
  ConsumerState<ConnectScreen> createState() => _ConnectScreenState();
}

class _ConnectScreenState extends ConsumerState<ConnectScreen>
    with SingleTickerProviderStateMixin {
  late final TabController _tabs;
  final _host = TextEditingController();
  final _port = TextEditingController(text: '8765');
  final _code = TextEditingController();
  final _fingerprint = TextEditingController();
  final _deviceScan = TextEditingController(text: 'PocketDesk phone');
  final _deviceManual = TextEditingController(text: 'PocketDesk phone');
  final MobileScannerController _scanner = MobileScannerController();
  final MdnsDiscovery _discovery = MdnsDiscovery();

  QrPayload? _pending;
  bool _scanHandled = false;

  @override
  void initState() {
    super.initState();
    _tabs = TabController(length: 3, vsync: this);
    _discovery.addListener(_onDiscoveryChanged);
    unawaited(_discovery.start());
  }

  @override
  void dispose() {
    _tabs.dispose();
    _discovery.removeListener(_onDiscoveryChanged);
    _discovery.dispose();
    unawaited(_scanner.dispose());
    _host.dispose();
    _port.dispose();
    _code.dispose();
    _fingerprint.dispose();
    _deviceScan.dispose();
    _deviceManual.dispose();
    super.dispose();
  }

  void _onDiscoveryChanged() {
    if (mounted) setState(() {});
  }

  void _handleDetection(BarcodeCapture capture) {
    if (_scanHandled) return;
    final barcode = capture.barcodes.isEmpty ? null : capture.barcodes.first;
    final raw = barcode?.rawValue;
    if (raw == null) return;
    final payload = QrPayload.parse(raw);
    if (payload == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Not a PocketDesk pairing code')),
      );
      return;
    }
    _scanHandled = true;
    unawaited(_scanner.stop());
    setState(() => _pending = payload);
  }

  void _clearPending() {
    setState(() => _pending = null);
    _scanHandled = false;
    unawaited(_scanner.start());
  }

  Future<void> _pairPending() async {
    final payload = _pending;
    if (payload == null) return;
    await _pair(payload.endpoint, payload.code, fromQr: true);
  }

  Future<void> _pairManual() async {
    final host = _host.text.trim();
    final port = int.tryParse(_port.text.trim());
    final code = _code.text.trim();
    final fingerprint = _fingerprint.text.trim().toLowerCase();
    if (host.isEmpty ||
        port == null ||
        port <= 0 ||
        port > 65535 ||
        !RegExp(r'^\d{6}$').hasMatch(code) ||
        !RegExp(r'^[0-9a-f]{64}$').hasMatch(fingerprint)) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(
            'Enter host, port, 6-digit code and 64-char fingerprint',
          ),
        ),
      );
      return;
    }
    final endpoint = ServerEndpoint(
      host: host,
      port: port,
      fingerprint: fingerprint,
    );
    await _pair(endpoint, code, fromQr: false);
  }

  Future<void> _pair(
    ServerEndpoint endpoint,
    String code, {
    required bool fromQr,
  }) async {
    final device = _pending == null
        ? (_deviceManual.text.trim().isEmpty
              ? 'PocketDesk phone'
              : _deviceManual.text.trim())
        : (_deviceScan.text.trim().isEmpty
              ? 'PocketDesk phone'
              : _deviceScan.text.trim());
    await ref
        .read(connectionProvider.notifier)
        .pair(
          endpoint: endpoint,
          code: code,
          deviceName: device,
          fromQr: fromQr,
        );
  }

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(connectionProvider);
    final busy = state.status == LinkStatus.pairing;
    return Scaffold(
      appBar: AppBar(
        title: const Text('PocketDesk'),
        bottom: TabBar(
          controller: _tabs,
          tabs: const [
            Tab(icon: Icon(Icons.qr_code_scanner), text: 'Scan'),
            Tab(icon: Icon(Icons.keyboard), text: 'Manual'),
            Tab(icon: Icon(Icons.wifi_find), text: 'Nearby'),
          ],
        ),
      ),
      body: Column(
        children: [
          if (busy) const LinearProgressIndicator(),
          if (state.error != null)
            Container(
              width: double.infinity,
              color: Theme.of(context).colorScheme.errorContainer,
              padding: const EdgeInsets.all(12),
              child: Text(
                state.error!,
                style: TextStyle(
                  color: Theme.of(context).colorScheme.onErrorContainer,
                ),
              ),
            ),
          Expanded(
            child: TabBarView(
              controller: _tabs,
              children: [
                _scanTab(context, busy),
                _manualTab(context, busy),
                _nearbyTab(context),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _scanTab(BuildContext context, bool busy) {
    return Column(
      children: [
        Expanded(
          child: _pending == null
              ? MobileScanner(controller: _scanner, onDetect: _handleDetection)
              : Center(
                  child: Card(
                    margin: const EdgeInsets.all(24),
                    child: Padding(
                      padding: const EdgeInsets.all(20),
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'Pair with this PC?',
                            style: Theme.of(context).textTheme.titleLarge,
                          ),
                          const SizedBox(height: 12),
                          Text(
                            '${_pending!.endpoint.host}:${_pending!.endpoint.port}',
                          ),
                          const SizedBox(height: 8),
                          const Text('Certificate fingerprint:'),
                          SelectableText(
                            _pending!.endpoint.fingerprint,
                            style: const TextStyle(
                              fontFamily: 'monospace',
                              fontSize: 12,
                            ),
                          ),
                          const SizedBox(height: 12),
                          TextField(
                            controller: _deviceScan,
                            decoration: const InputDecoration(
                              labelText: 'Device name',
                            ),
                            maxLength: 64,
                          ),
                          const SizedBox(height: 8),
                          Row(
                            children: [
                              TextButton(
                                onPressed: busy ? null : _clearPending,
                                child: const Text('Cancel'),
                              ),
                              const Spacer(),
                              FilledButton(
                                onPressed: busy ? null : _pairPending,
                                child: const Text('Pair'),
                              ),
                            ],
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
        ),
        const Padding(
          padding: EdgeInsets.all(16),
          child: Text(
            'Scan the QR code shown on the PC. The app pins the certificate '
            'fingerprint before pairing.',
            textAlign: TextAlign.center,
          ),
        ),
      ],
    );
  }

  Widget _manualTab(BuildContext context, bool busy) {
    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        const Text(
          'Use this fallback only if the camera cannot scan. The fingerprint is '
          'shown in the PC pairing URL/console.',
        ),
        const SizedBox(height: 16),
        TextField(
          controller: _host,
          decoration: const InputDecoration(
            labelText: 'PC address',
            hintText: '192.168.1.10',
          ),
          keyboardType: TextInputType.url,
        ),
        const SizedBox(height: 12),
        TextField(
          controller: _port,
          decoration: const InputDecoration(labelText: 'Port'),
          keyboardType: TextInputType.number,
        ),
        const SizedBox(height: 12),
        TextField(
          controller: _code,
          decoration: const InputDecoration(labelText: '6-digit pairing code'),
          keyboardType: TextInputType.number,
          maxLength: 6,
        ),
        const SizedBox(height: 12),
        TextField(
          controller: _fingerprint,
          decoration: const InputDecoration(
            labelText: 'Certificate fingerprint (64 hex chars)',
          ),
          style: const TextStyle(fontFamily: 'monospace', fontSize: 12),
          maxLines: 2,
        ),
        const SizedBox(height: 12),
        TextField(
          controller: _deviceManual,
          decoration: const InputDecoration(labelText: 'Device name'),
          maxLength: 64,
        ),
        const SizedBox(height: 16),
        FilledButton.icon(
          onPressed: busy ? null : _pairManual,
          icon: const Icon(Icons.link),
          label: const Text('Pair'),
        ),
      ],
    );
  }

  Widget _nearbyTab(BuildContext context) {
    final servers = _discovery.servers;
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        const Text('PocketDesk servers found on this network:'),
        const SizedBox(height: 8),
        if (_discovery.error != null)
          Text(
            _discovery.error!,
            style: TextStyle(color: Theme.of(context).colorScheme.error),
          ),
        if (servers.isEmpty)
          const Padding(
            padding: EdgeInsets.all(24),
            child: Center(child: CircularProgressIndicator()),
          ),
        for (final server in servers)
          ListTile(
            leading: const Icon(Icons.computer),
            title: Text(server.name),
            subtitle: Text('${server.host}:${server.port}'),
            onTap: () {
              _host.text = server.host;
              _port.text = server.port.toString();
              _tabs.animateTo(1);
            },
          ),
      ],
    );
  }
}
