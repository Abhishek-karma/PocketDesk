import 'dart:convert';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/models.dart';
import 'providers.dart';

const _settingsKey = 'pocketdesk.settings';

class SettingsController extends Notifier<AppSettings> {
  @override
  AppSettings build() {
    final preferences = ref.watch(sharedPreferencesProvider);
    final raw = preferences.getString(_settingsKey);
    return AppSettings.fromJsonString(raw);
  }

  void replace(AppSettings next) {
    state = next;
    ref
        .read(sharedPreferencesProvider)
        .setString(_settingsKey, jsonEncode(next.toJson()));
  }
}

final settingsProvider =
    NotifierProvider<SettingsController, AppSettings>(SettingsController.new);
