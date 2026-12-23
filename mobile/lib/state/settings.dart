import 'dart:convert';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/models.dart';
import 'connection.dart';
import 'providers.dart';

const _settingsKey = 'pocketdesk.settings';

String deviceSettingsKey(String deviceKey) => '$_settingsKey.$deviceKey';

class SettingsController extends Notifier<AppSettings> {
  String _deviceKey = 'local';

  @override
  AppSettings build() {
    final device = ref.watch(
      connectionProvider.select(
        (state) => state.credentials?.deviceId.isNotEmpty == true
            ? state.credentials!.deviceId
            : state.credentials?.fingerprint ?? 'local',
      ),
    );
    final preferences = ref.watch(sharedPreferencesProvider);
    _deviceKey = device;
    final perDevice = preferences.getString(deviceSettingsKey(device));
    final raw = perDevice ?? preferences.getString(_settingsKey);
    return AppSettings.fromJsonString(raw);
  }

  void replace(AppSettings next) {
    state = next;
    ref
        .read(sharedPreferencesProvider)
        .setString(deviceSettingsKey(_deviceKey), jsonEncode(next.toJson()));
  }

  void replaceForDevice(String deviceKey, AppSettings next) {
    state = next;
    ref
        .read(sharedPreferencesProvider)
        .setString(deviceSettingsKey(deviceKey), jsonEncode(next.toJson()));
  }
}

final settingsProvider =
    NotifierProvider<SettingsController, AppSettings>(SettingsController.new);
