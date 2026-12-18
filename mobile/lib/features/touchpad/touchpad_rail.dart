import 'package:material_ui/material_ui.dart';

import '../../core/client.dart';
import '../../core/models.dart';

/// Placeholder for the Milestone 8 scroll rail; kept compilable until F8 lands.
class ScrollRail extends StatelessWidget {
  const ScrollRail({
    super.key,
    required this.client,
    required this.settings,
    this.onTap,
  });

  final DeskClient? client;
  final AppSettings settings;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    return const SizedBox.shrink();
  }
}
