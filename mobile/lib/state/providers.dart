import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../core/device_key.dart';
import '../core/discovery.dart';
import '../core/notifications.dart';
import '../core/storage.dart';

final sharedPreferencesProvider = Provider<SharedPreferences>(
  (ref) => throw StateError('SharedPreferences must be overridden'),
);

final secureStoreProvider = Provider<SecureStore>((ref) => SecureStore());
final deviceKeyProvider = Provider<DeviceKeyService>((ref) => DeviceKeyService());
final notificationServiceProvider = Provider<NotificationService>(
  (ref) => NotificationService(),
);
final discoverySearchProvider = Provider<DiscoverySearch>(
  (ref) => discoverPocketDeskServers,
);
