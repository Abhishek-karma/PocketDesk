import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

import '../../core/device_name.dart';
import '../../core/discovery.dart';
import '../../core/models.dart';
import '../../core/theme.dart';
import '../../state/connection.dart' as app_conn;

enum _ConnectMode { home, scan, manual }

class ConnectScreen extends ConsumerStatefulWidget {
  const ConnectScreen({super.key});

  @override
  ConsumerState<ConnectScreen> createState() => _ConnectScreenState();
}

class _ConnectScreenState extends ConsumerState<ConnectScreen> {
  final _host = TextEditingController();
  final _port = TextEditingController(text: '8765');
  final _code = TextEditingController();
  final _fingerprint = TextEditingController();
  final _deviceScan = TextEditingController(text: DeviceNameService.fallbackName);
  final _deviceManual = TextEditingController(
    text: DeviceNameService.fallbackName,
  );
  final MdnsDiscovery _discovery = MdnsDiscovery();

  MobileScannerController? _scanner;
  _ConnectMode _mode = _ConnectMode.home;
  QrPayload? _pending;
  bool _scanHandled = false;
  bool _scanNameTouched = false;
  bool _manualNameTouched = false;
  String _defaultDeviceName = DeviceNameService.fallbackName;

  @override
  void initState() {
    super.initState();
    _deviceScan.addListener(_onScanNameChanged);
    _deviceManual.addListener(_onManualNameChanged);
    _discovery.addListener(_onDiscoveryChanged);
    unawaited(_discovery.start());
    unawaited(_loadDeviceName());
  }

  void _onScanNameChanged() {
    if (_deviceScan.text != _defaultDeviceName) {
      _scanNameTouched = true;
    }
  }

  void _onManualNameChanged() {
    if (_deviceManual.text != _defaultDeviceName) {
      _manualNameTouched = true;
    }
  }

  Future<void> _loadDeviceName() async {
    final name = await DeviceNameService.getDeviceName();
    if (!mounted || name == _defaultDeviceName) return;
    _defaultDeviceName = name;
    if (!_scanNameTouched &&
        _deviceScan.text == DeviceNameService.fallbackName) {
      _deviceScan.text = name;
      _scanNameTouched = false;
    }
    if (!_manualNameTouched &&
        _deviceManual.text == DeviceNameService.fallbackName) {
      _deviceManual.text = name;
      _manualNameTouched = false;
    }
  }

  @override
  void dispose() {
    _deviceScan.removeListener(_onScanNameChanged);
    _deviceManual.removeListener(_onManualNameChanged);
    _discovery.removeListener(_onDiscoveryChanged);
    _discovery.dispose();
    final scanner = _scanner;
    _scanner = null;
    if (scanner != null) unawaited(scanner.dispose());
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

  void _openScan() {
    _scanHandled = false;
    _pending = null;
    _scanner ??= MobileScannerController();
    setState(() => _mode = _ConnectMode.scan);
  }

  void _openManual({String? host, int? port}) {
    if (host != null) _host.text = host;
    if (port != null) _port.text = port.toString();
    setState(() => _mode = _ConnectMode.manual);
  }

  void _backToHome() {
    final scanner = _scanner;
    _scanner = null;
    if (scanner != null) unawaited(scanner.dispose());
    setState(() {
      _mode = _ConnectMode.home;
      _pending = null;
      _scanHandled = false;
    });
  }

  void _handleDetection(BarcodeCapture capture) {
    if (_scanHandled) return;
    final barcode = capture.barcodes.isEmpty ? null : capture.barcodes.first;
    final raw = barcode?.rawValue;
    if (raw == null) return;
    final payload = QrPayload.parse(raw);
    if (payload == null) {
      ScaffoldMessenger.of(context)
        ..hideCurrentSnackBar()
        ..showSnackBar(
          const SnackBar(
            content: Text(
              'Not a PocketDesk QR code. Scan the QR shown on your PC.',
            ),
          ),
        );
      return;
    }
    _scanHandled = true;
    unawaited(_scanner?.stop());
    setState(() => _pending = payload);
  }

  void _clearPending() {
    setState(() => _pending = null);
    _scanHandled = false;
    unawaited(_scanner?.start());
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
      ScaffoldMessenger.of(context)
        ..hideCurrentSnackBar()
        ..showSnackBar(
          const SnackBar(
            content: Text(
              'Check PC address, port, 6-digit code and 64-character fingerprint.',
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
              ? _defaultDeviceName
              : _deviceManual.text.trim())
        : (_deviceScan.text.trim().isEmpty
              ? _defaultDeviceName
              : _deviceScan.text.trim());
    await ref
        .read(app_conn.connectionProvider.notifier)
        .pair(
          endpoint: endpoint,
          code: code,
          deviceName: device,
          fromQr: fromQr,
        );
  }

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(app_conn.connectionProvider);
    final busy = state.status == LinkStatus.pairing;
    final colors = PocketDeskColors.of(context);

    final title = switch (_mode) {
      _ConnectMode.home => 'PocketDesk',
      _ConnectMode.scan => 'Scan QR code',
      _ConnectMode.manual => 'Enter code',
    };

    return PopScope(
      canPop: _mode == _ConnectMode.home,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop && _mode != _ConnectMode.home) _backToHome();
      },
      child: Scaffold(
        appBar: _mode == _ConnectMode.home
            ? null
            : AppBar(
                leading: IconButton(
                  tooltip: 'Back',
                  onPressed: busy ? null : _backToHome,
                  icon: const Icon(Icons.arrow_back),
                ),
                title: Text(title),
              ),
        body: SafeArea(
          child: Column(
            children: [
              if (busy) const LinearProgressIndicator(),
              if (state.error != null)
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(PocketDeskSpacing.s16),
                  decoration: BoxDecoration(
                    color: colors.statusDangerBg,
                    border: Border(bottom: BorderSide(color: colors.border)),
                  ),
                  child: Row(
                    children: [
                      Icon(
                        Icons.error_outline,
                        size: 20,
                        color: colors.statusDangerFg,
                      ),
                      const SizedBox(width: PocketDeskSpacing.s8),
                      Expanded(
                        child: Text(
                          state.error!,
                          style: TextStyle(
                            fontSize: 14,
                            fontWeight: FontWeight.w500,
                            color: colors.statusDangerFg,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              Expanded(
                child: switch (_mode) {
                  _ConnectMode.home => _buildHome(context, busy),
                  _ConnectMode.scan => _buildScan(context, busy),
                  _ConnectMode.manual => _buildManual(context, busy),
                },
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildHome(BuildContext context, bool busy) {
    final servers = _discovery.servers;
    return LayoutBuilder(
      builder: (context, constraints) {
        return SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(
            PocketDeskSpacing.s16,
            PocketDeskSpacing.s32,
            PocketDeskSpacing.s16,
            PocketDeskSpacing.s24,
          ),
          child: ConstrainedBox(
            constraints: BoxConstraints(
              minHeight: (constraints.maxHeight - 56).clamp(
                0.0,
                double.infinity,
              ),
            ),
            child: Column(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Pair your PC',
                      style: Theme.of(context).textTheme.headlineMedium,
                    ),
                    const SizedBox(height: PocketDeskSpacing.s8),
                    Text(
                      'Open PocketDesk on your PC on the same Wi-Fi network.',
                      style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                        color: Theme.of(context).colorScheme.onSurfaceVariant,
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: PocketDeskSpacing.s32),
                Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Nearby PCs',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    const SizedBox(height: PocketDeskSpacing.s8),
                    const Divider(),
                    if (_discovery.error != null)
                      Padding(
                        padding: const EdgeInsets.symmetric(
                          vertical: PocketDeskSpacing.s16,
                        ),
                        child: Text(
                          'Could not search the network. ${_discovery.error!}',
                          style: TextStyle(
                            fontSize: 14,
                            color: PocketDeskColors.of(context).statusDangerFg,
                          ),
                        ),
                      )
                    else if (servers.isEmpty)
                      Padding(
                        padding: const EdgeInsets.symmetric(
                          vertical: PocketDeskSpacing.s24,
                        ),
                        child: Row(
                          children: [
                            const SizedBox(
                              width: 18,
                              height: 18,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            ),
                            const SizedBox(width: PocketDeskSpacing.s16),
                            Expanded(
                              child: Text(
                                'Looking for PCs on this Wi-Fi network…',
                                style: Theme.of(context).textTheme.bodySmall,
                              ),
                            ),
                          ],
                        ),
                      )
                    else
                      for (final server in servers) ...[
                        ListTile(
                          contentPadding: EdgeInsets.zero,
                          minVerticalPadding: PocketDeskSpacing.s16,
                          title: Text(
                            server.name,
                            style: Theme.of(context).textTheme.titleSmall,
                          ),
                          subtitle: Text(
                            '${server.host}:${server.port}',
                            style: Theme.of(context).textTheme.bodySmall,
                          ),
                          trailing: const Icon(Icons.chevron_right),
                          onTap: () => _openManual(
                            host: server.host,
                            port: server.port,
                          ),
                        ),
                        const Divider(),
                      ],
                  ],
                ),
                const SizedBox(height: PocketDeskSpacing.s32),
                Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    FilledButton.icon(
                      style: FilledButton.styleFrom(
                        minimumSize: const Size(
                          double.infinity,
                          PocketDeskTargets.remote,
                        ),
                      ),
                      onPressed: busy ? null : _openScan,
                      icon: const Icon(Icons.qr_code_scanner, size: 22),
                      label: const Text('Scan QR code'),
                    ),
                    const SizedBox(height: PocketDeskSpacing.s8),
                    OutlinedButton(
                      style: OutlinedButton.styleFrom(
                        minimumSize: const Size(
                          double.infinity,
                          PocketDeskTargets.remote,
                        ),
                      ),
                      onPressed: busy ? null : () => _openManual(),
                      child: const Text('Enter code'),
                    ),
                  ],
                ),
              ],
            ),
          ),
        );
      },
    );
  }

  Widget _buildScan(BuildContext context, bool busy) {
    final pending = _pending;
    if (pending == null) {
      return Column(
        children: [
          Expanded(
            child: MobileScanner(
              controller: _scanner!,
              onDetect: _handleDetection,
            ),
          ),
          Padding(
            padding: const EdgeInsets.all(PocketDeskSpacing.s16),
            child: Text(
              'Scan the QR code shown on your PC. The certificate fingerprint is pinned before pairing.',
              style: Theme.of(context).textTheme.bodySmall,
              textAlign: TextAlign.center,
            ),
          ),
        ],
      );
    }

    return ListView(
      padding: const EdgeInsets.all(PocketDeskSpacing.s16),
      children: [
        Text(
          'Pair with this PC?',
          style: Theme.of(context).textTheme.headlineMedium,
        ),
        const SizedBox(height: PocketDeskSpacing.s16),
        Text(
          '${pending.endpoint.host}:${pending.endpoint.port}',
          style: Theme.of(context).textTheme.bodyLarge,
        ),
        const SizedBox(height: PocketDeskSpacing.s16),
        Text(
          'Certificate fingerprint',
          style: Theme.of(context).textTheme.bodySmall,
        ),
        const SizedBox(height: PocketDeskSpacing.s4),
        SelectableText(
          pending.endpoint.fingerprint,
          style: const TextStyle(fontFamily: 'monospace', fontSize: 14),
        ),
        const SizedBox(height: PocketDeskSpacing.s16),
        TextField(
          controller: _deviceScan,
          decoration: const InputDecoration(labelText: 'Device name'),
          maxLength: 64,
        ),
        const SizedBox(height: PocketDeskSpacing.s16),
        FilledButton(
          style: FilledButton.styleFrom(
            minimumSize: const Size(double.infinity, PocketDeskTargets.remote),
          ),
          onPressed: busy ? null : _pairPending,
          child: const Text('Pair phone'),
        ),
        const SizedBox(height: PocketDeskSpacing.s8),
        OutlinedButton(
          onPressed: busy ? null : _clearPending,
          child: const Text('Cancel'),
        ),
      ],
    );
  }

  Widget _buildManual(BuildContext context, bool busy) {
    return ListView(
      padding: const EdgeInsets.all(PocketDeskSpacing.s16),
      children: [
        Text(
          'Enter the address, code and fingerprint shown in PocketDesk on your PC.',
          style: Theme.of(context).textTheme.bodySmall,
        ),
        const SizedBox(height: PocketDeskSpacing.s16),
        TextField(
          controller: _host,
          decoration: const InputDecoration(
            labelText: 'PC address',
            hintText: '192.168.1.10',
          ),
          keyboardType: TextInputType.url,
        ),
        const SizedBox(height: PocketDeskSpacing.s16),
        TextField(
          controller: _port,
          decoration: const InputDecoration(labelText: 'Port'),
          keyboardType: TextInputType.number,
        ),
        const SizedBox(height: PocketDeskSpacing.s16),
        TextField(
          controller: _code,
          decoration: const InputDecoration(labelText: '6-digit pairing code'),
          keyboardType: TextInputType.number,
          maxLength: 6,
        ),
        const SizedBox(height: PocketDeskSpacing.s8),
        TextField(
          controller: _fingerprint,
          decoration: const InputDecoration(
            labelText: 'Certificate fingerprint (64 hex chars)',
          ),
          style: const TextStyle(fontFamily: 'monospace', fontSize: 14),
          maxLines: 2,
        ),
        const SizedBox(height: PocketDeskSpacing.s16),
        TextField(
          controller: _deviceManual,
          decoration: const InputDecoration(labelText: 'Device name'),
          maxLength: 64,
        ),
        const SizedBox(height: PocketDeskSpacing.s16),
        FilledButton(
          style: FilledButton.styleFrom(
            minimumSize: const Size(double.infinity, PocketDeskTargets.remote),
          ),
          onPressed: busy ? null : _pairManual,
          child: const Text('Pair phone'),
        ),
      ],
    );
  }
}
