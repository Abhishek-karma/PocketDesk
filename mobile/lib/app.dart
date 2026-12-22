import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'core/models.dart';
import 'features/connect/approval_screen.dart';
import 'features/connect/connect_screen.dart';
import 'features/home/home_shell.dart';
import 'state/connection.dart';
import 'state/settings.dart';

class PocketDeskApp extends ConsumerWidget {
  const PocketDeskApp({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final settings = ref.watch(settingsProvider);
    final themeMode = switch (settings.theme) {
      AppThemeMode.light => ThemeMode.light,
      AppThemeMode.dark => ThemeMode.dark,
      AppThemeMode.system => ThemeMode.system,
    };
    return MaterialApp(
      title: 'PocketDesk',
      debugShowCheckedModeBanner: false,
      themeMode: themeMode,
      theme: ThemeData(
        colorSchemeSeed: const Color(0xFF4DA3FF),
        brightness: Brightness.light,
        useMaterial3: true,
      ),
      darkTheme: ThemeData(
        colorSchemeSeed: const Color(0xFF4DA3FF),
        brightness: Brightness.dark,
        useMaterial3: true,
      ),
      home: const RootGate(),
    );
  }
}

class RootGate extends ConsumerWidget {
  const RootGate({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = ref.watch(connectionProvider);
    if (state.status == LinkStatus.booting) {
      return const Scaffold(
        body: Center(child: CircularProgressIndicator()),
      );
    }
    if (state.credentials == null) return const ConnectScreen();
    if (state.pendingApproval) {
      return ApprovalScreen(
        onApprove: (code) => ref.read(connectionProvider.notifier).approve(code),
        error: state.error,
        serverName: state.serverName,
      );
    }
    return const HomeShell();
  }
}
