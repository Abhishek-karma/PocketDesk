import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:nsd/nsd.dart' as nsd;

class DiscoveredServer {
  const DiscoveredServer({
    required this.name,
    required this.host,
    required this.port,
  });

  final String name;
  final String host;
  final int port;
}

class MdnsDiscovery extends ChangeNotifier {  nsd.Discovery? _discovery;
  bool _running = false;
  bool _disposed = false;
  String? _error;
  List<DiscoveredServer> _servers = const [];

  List<DiscoveredServer> get servers => _servers;
  String? get error => _error;

  Future<void> start() async {
    if (_running || _disposed) return;
    _running = true;
    _error = null;
    try {
      final discovery = await nsd.startDiscovery(
        '_pocketdesk._tcp',
        ipLookupType: nsd.IpLookupType.any,
      );
      if (_disposed) {
        await nsd.stopDiscovery(discovery);
        return;
      }
      _discovery = discovery;
      discovery.addListener(_refresh);
      discovery.addServiceListener(_onService);
      _refresh();
    } on Exception catch (error) {
      _running = false;
      _error = error.toString();
      notifyListeners();
    }
  }

  void _onService(nsd.Service service, nsd.ServiceStatus status) {
    _refresh();
  }

  void _refresh() {
    final discovery = _discovery;
    if (discovery == null) return;
    final next = <DiscoveredServer>[];
    for (final service in discovery.services) {
      final host = _hostFor(service);
      final port = service.port;
      if (host == null || port == null) continue;
      next.add(
        DiscoveredServer(
          name: service.name ?? host,
          host: host,
          port: port,
        ),
      );
    }
    _servers = next;
    if (!_disposed) notifyListeners();
  }

  String? _hostFor(nsd.Service service) {
    final addresses = service.addresses;
    if (addresses != null && addresses.isNotEmpty) {
      for (final address in addresses) {
        if (address.type == InternetAddressType.IPv4) return address.address;
      }
      return addresses.first.address;
    }
    final host = service.host;
    if (host == null || host.isEmpty) return null;
    return host.replaceFirst(RegExp(r'\.$'), '');
  }

  Future<void> stop() async {
    final discovery = _discovery;
    _discovery = null;
    _running = false;
    if (discovery != null) {
      discovery.removeListener(_refresh);
      discovery.removeServiceListener(_onService);
      try {
        await nsd.stopDiscovery(discovery);
      } on Exception {
        // Ignore a discovery that already stopped.
      }
    }
  }

  @override
  void dispose() {
    _disposed = true;
    unawaited(stop());
    super.dispose();
  }
}

typedef DiscoverySearch = Future<List<DiscoveredServer>> Function();

/// One-shot mDNS browse used to find the PC again after a DHCP/IP change.
///
/// Discovery only supplies candidate host/port pairs; the caller still has to
/// pass the pinned TLS certificate and server identity checks before trusting
/// a candidate.
Future<List<DiscoveredServer>> discoverPocketDeskServers({
  Duration timeout = const Duration(seconds: 2),
}) async {
  final discovery = MdnsDiscovery();
  try {
    await discovery.start();
    if (discovery.error != null) return const [];
    if (discovery.servers.isEmpty) {
      final found = Completer<void>();
      void listener() {
        if (discovery.servers.isNotEmpty && !found.isCompleted) {
          found.complete();
        }
      }

      discovery.addListener(listener);
      try {
        await found.future.timeout(timeout);
      } on TimeoutException {
        // No PocketDesk server advertised within the timeout.
      } finally {
        discovery.removeListener(listener);
      }
    }
    if (discovery.servers.isNotEmpty) {
      // Let other advertisements arrive briefly so a wrong-PC match can be
      // skipped by the caller and the pinned server still be tried.
      await Future<void>.delayed(const Duration(milliseconds: 200));
    }
    return List<DiscoveredServer>.of(discovery.servers);
  } catch (_) {
    return const [];
  } finally {
    await discovery.stop();
    discovery.dispose();
  }
}
