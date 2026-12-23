import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:wakelock_plus/wakelock_plus.dart';

import '../../core/client.dart';
import '../../core/models.dart';
import '../../core/protocol.dart';
import 'screen_controls.dart';
import 'screen_input.dart';
import 'screen_loupe.dart';
import 'screen_pointer.dart';
import 'screen_system_ui.dart';
import 'screen_viewer.dart';


part 'screen_screen_base.dart';
part 'screen_screen_stream.dart';
part 'screen_screen_ui.dart';

class ScreenScreen extends StatefulWidget {
  const ScreenScreen({
    super.key,
    required this.client,
    required this.available,
    this.connected = true,
    this.haptics = true,
    this.settings = const AppSettings(),
    this.rttMs,
    this.onFullscreenChanged,
    this.onSettingsChanged,
  });

  final DeskClient? client;
  final bool available;
  final bool connected;
  final bool haptics;
  final AppSettings settings;
  final int? rttMs;
  final ValueChanged<bool>? onFullscreenChanged;
  final ValueChanged<AppSettings>? onSettingsChanged;

  @override
  State<ScreenScreen> createState() => _ScreenScreenState();
}

class _ScreenScreenState extends _ScreenScreenStateBase
    with _ScreenScreenStateStream, _ScreenScreenStateUi {}
