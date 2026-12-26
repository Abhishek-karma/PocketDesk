import 'package:material_ui/material_ui.dart';

/// Shared spacing scale (4, 8, 16, 24, 32 dp).
abstract final class PocketDeskSpacing {
  static const double s4 = 4;
  static const double s8 = 8;
  static const double s16 = 16;
  static const double s24 = 24;
  static const double s32 = 32;
}

/// Shared touch-target minimums (dp).
abstract final class PocketDeskTargets {
  static const double standard = 48;
  static const double remote = 56;
}

/// Semantic colors beyond Material 3 ColorScheme (flat solid surfaces only).
@immutable
class PocketDeskColors extends ThemeExtension<PocketDeskColors> {
  const PocketDeskColors({
    required this.touchpadSurface,
    required this.railTrack,
    required this.border,
    required this.surfaceAlt,
    required this.statusOkBg,
    required this.statusOkFg,
    required this.statusWarnBg,
    required this.statusWarnFg,
    required this.statusDangerBg,
    required this.statusDangerFg,
    required this.dangerSolid,
    required this.onDangerSolid,
  });

  final Color touchpadSurface;
  final Color railTrack;
  final Color border;
  final Color surfaceAlt;
  final Color statusOkBg;
  final Color statusOkFg;
  final Color statusWarnBg;
  final Color statusWarnFg;
  final Color statusDangerBg;
  final Color statusDangerFg;
  final Color dangerSolid;
  final Color onDangerSolid;

  static const light = PocketDeskColors(
    touchpadSurface: Color(0xFFE5E9F0),
    railTrack: Color(0xFFCBD2DE),
    border: Color(0xFFCFD4DC),
    surfaceAlt: Color(0xFFECEEF2),
    statusOkBg: Color(0xFFDCFCE7),
    statusOkFg: Color(0xFF166534),
    statusWarnBg: Color(0xFFFEF3C7),
    statusWarnFg: Color(0xFF92400E),
    statusDangerBg: Color(0xFFFEE2E2),
    statusDangerFg: Color(0xFF991B1B),
    dangerSolid: Color(0xFFB91C1C),
    onDangerSolid: Color(0xFFFFFFFF),
  );

  static const dark = PocketDeskColors(
    touchpadSurface: Color(0xFF1B212A),
    railTrack: Color(0xFF343E4E),
    border: Color(0xFF303846),
    surfaceAlt: Color(0xFF1F2630),
    statusOkBg: Color(0xFF112A1C),
    statusOkFg: Color(0xFF4ADE80),
    statusWarnBg: Color(0xFF2E2208),
    statusWarnFg: Color(0xFFFBBF24),
    statusDangerBg: Color(0xFF3B1214),
    statusDangerFg: Color(0xFFFCA5A5),
    dangerSolid: Color(0xFFF87171),
    onDangerSolid: Color(0xFF1A0707),
  );

  static PocketDeskColors of(BuildContext context) {
    return Theme.of(context).extension<PocketDeskColors>() ?? light;
  }

  @override
  PocketDeskColors copyWith({
    Color? touchpadSurface,
    Color? railTrack,
    Color? border,
    Color? surfaceAlt,
    Color? statusOkBg,
    Color? statusOkFg,
    Color? statusWarnBg,
    Color? statusWarnFg,
    Color? statusDangerBg,
    Color? statusDangerFg,
    Color? dangerSolid,
    Color? onDangerSolid,
  }) => PocketDeskColors(
    touchpadSurface: touchpadSurface ?? this.touchpadSurface,
    railTrack: railTrack ?? this.railTrack,
    border: border ?? this.border,
    surfaceAlt: surfaceAlt ?? this.surfaceAlt,
    statusOkBg: statusOkBg ?? this.statusOkBg,
    statusOkFg: statusOkFg ?? this.statusOkFg,
    statusWarnBg: statusWarnBg ?? this.statusWarnBg,
    statusWarnFg: statusWarnFg ?? this.statusWarnFg,
    statusDangerBg: statusDangerBg ?? this.statusDangerBg,
    statusDangerFg: statusDangerFg ?? this.statusDangerFg,
    dangerSolid: dangerSolid ?? this.dangerSolid,
    onDangerSolid: onDangerSolid ?? this.onDangerSolid,
  );

  @override
  PocketDeskColors lerp(ThemeExtension<PocketDeskColors>? other, double t) {
    if (other is! PocketDeskColors) return this;
    return PocketDeskColors(
      touchpadSurface: Color.lerp(touchpadSurface, other.touchpadSurface, t)!,
      railTrack: Color.lerp(railTrack, other.railTrack, t)!,
      border: Color.lerp(border, other.border, t)!,
      surfaceAlt: Color.lerp(surfaceAlt, other.surfaceAlt, t)!,
      statusOkBg: Color.lerp(statusOkBg, other.statusOkBg, t)!,
      statusOkFg: Color.lerp(statusOkFg, other.statusOkFg, t)!,
      statusWarnBg: Color.lerp(statusWarnBg, other.statusWarnBg, t)!,
      statusWarnFg: Color.lerp(statusWarnFg, other.statusWarnFg, t)!,
      statusDangerBg: Color.lerp(statusDangerBg, other.statusDangerBg, t)!,
      statusDangerFg: Color.lerp(statusDangerFg, other.statusDangerFg, t)!,
      dangerSolid: Color.lerp(dangerSolid, other.dangerSolid, t)!,
      onDangerSolid: Color.lerp(onDangerSolid, other.onDangerSolid, t)!,
    );
  }
}

/// Single theme definition for PocketDesk Android (light & dark).
abstract final class PocketDeskTheme {
  static const _lightBg = Color(0xFFF5F6F8);
  static const _lightSurface = Color(0xFFFFFFFF);
  static const _lightText = Color(0xFF111827);
  static const _lightMuted = Color(0xFF4B5563);
  static const _lightPrimary = Color(0xFF2563EB);
  static const _lightPrimaryContainer = Color(0xFFDBEAFE);
  static const _lightOnPrimaryContainer = Color(0xFF1E40AF);

  static const _darkBg = Color(0xFF0F1216);
  static const _darkSurface = Color(0xFF161B22);
  static const _darkText = Color(0xFFF3F4F6);
  static const _darkMuted = Color(0xFF9CA3AF);
  static const _darkPrimary = Color(0xFF8AB4F8);
  static const _darkOnPrimary = Color(0xFF0B1220);
  static const _darkPrimaryContainer = Color(0xFF172554);
  static const _darkOnPrimaryContainer = Color(0xFFBFDBFE);

  /// Strict 28 / 18 / 16 / 14 type scale — nothing smaller than 14 sp.
  static TextTheme _textTheme(Color text, Color muted) => TextTheme(
    headlineMedium: TextStyle(
      fontFamily: 'Roboto',
      fontSize: 28,
      fontWeight: FontWeight.w600,
      height: 1.2,
      color: text,
    ),
    titleLarge: TextStyle(
      fontFamily: 'Roboto',
      fontSize: 28,
      fontWeight: FontWeight.w600,
      height: 1.2,
      color: text,
    ),
    titleMedium: TextStyle(
      fontFamily: 'Roboto',
      fontSize: 18,
      fontWeight: FontWeight.w600,
      height: 1.25,
      color: text,
    ),
    titleSmall: TextStyle(
      fontFamily: 'Roboto',
      fontSize: 16,
      fontWeight: FontWeight.w600,
      height: 1.3,
      color: text,
    ),
    bodyLarge: TextStyle(
      fontFamily: 'Roboto',
      fontSize: 16,
      fontWeight: FontWeight.w400,
      height: 1.4,
      color: text,
    ),
    bodyMedium: TextStyle(
      fontFamily: 'Roboto',
      fontSize: 16,
      fontWeight: FontWeight.w400,
      height: 1.4,
      color: text,
    ),
    bodySmall: TextStyle(
      fontFamily: 'Roboto',
      fontSize: 14,
      fontWeight: FontWeight.w400,
      height: 1.35,
      color: muted,
    ),
    labelLarge: TextStyle(
      fontFamily: 'Roboto',
      fontSize: 16,
      fontWeight: FontWeight.w500,
      height: 1.2,
      color: text,
    ),
    labelMedium: TextStyle(
      fontFamily: 'Roboto',
      fontSize: 14,
      fontWeight: FontWeight.w500,
      height: 1.2,
      color: muted,
    ),
    labelSmall: TextStyle(
      fontFamily: 'Roboto',
      fontSize: 14,
      fontWeight: FontWeight.w400,
      height: 1.2,
      color: muted,
    ),
  );

  static ThemeData _build(ColorScheme scheme, PocketDeskColors ext) {
    final text = scheme.onSurface;
    final muted = scheme.onSurfaceVariant;
    final borderSide = BorderSide(color: ext.border);
    final shape = RoundedRectangleBorder(
      borderRadius: BorderRadius.circular(10),
    );
    return ThemeData(
      useMaterial3: true,
      fontFamily: 'Roboto',
      colorScheme: scheme,
      scaffoldBackgroundColor: scheme.surfaceContainerLowest,
      textTheme: _textTheme(text, muted),
      extensions: [ext],
      appBarTheme: AppBarTheme(
        backgroundColor: scheme.surface,
        foregroundColor: text,
        elevation: 0,
        scrolledUnderElevation: 0,
        centerTitle: false,
        titleTextStyle: TextStyle(
          fontFamily: 'Roboto',
          fontSize: 18,
          fontWeight: FontWeight.w600,
          color: text,
        ),
        shape: Border(bottom: borderSide),
      ),
      navigationBarTheme: NavigationBarThemeData(
        backgroundColor: scheme.surface,
        elevation: 0,
        height: 72,
        indicatorColor: scheme.primaryContainer,
        iconTheme: WidgetStateProperty.resolveWith((states) {
          final selected = states.contains(WidgetState.selected);
          return IconThemeData(
            color: selected ? scheme.onPrimaryContainer : muted,
            size: 22,
          );
        }),
        labelTextStyle: WidgetStateProperty.resolveWith((states) {
          final selected = states.contains(WidgetState.selected);
          return TextStyle(
            fontFamily: 'Roboto',
            fontSize: 14,
            fontWeight: selected ? FontWeight.w600 : FontWeight.w500,
            color: selected ? scheme.primary : muted,
          );
        }),
      ),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          elevation: 0,
          minimumSize: const Size(
            PocketDeskTargets.standard,
            PocketDeskTargets.standard,
          ),
          shape: shape,
          textStyle: const TextStyle(
            fontFamily: 'Roboto',
            fontSize: 16,
            fontWeight: FontWeight.w600,
          ),
        ),
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          elevation: 0,
          minimumSize: const Size(
            PocketDeskTargets.standard,
            PocketDeskTargets.standard,
          ),
          side: borderSide,
          foregroundColor: text,
          backgroundColor: scheme.surface,
          shape: shape,
          textStyle: const TextStyle(
            fontFamily: 'Roboto',
            fontSize: 16,
            fontWeight: FontWeight.w500,
          ),
        ),
      ),
      textButtonTheme: TextButtonThemeData(
        style: TextButton.styleFrom(
          minimumSize: const Size(
            PocketDeskTargets.standard,
            PocketDeskTargets.standard,
          ),
          textStyle: const TextStyle(
            fontFamily: 'Roboto',
            fontSize: 16,
            fontWeight: FontWeight.w500,
          ),
        ),
      ),
      iconButtonTheme: IconButtonThemeData(
        style: IconButton.styleFrom(
          minimumSize: const Size(
            PocketDeskTargets.standard,
            PocketDeskTargets.standard,
          ),
        ),
      ),
      chipTheme: ChipThemeData(
        elevation: 0,
        pressElevation: 0,
        side: borderSide,
        backgroundColor: ext.surfaceAlt,
        selectedColor: scheme.primaryContainer,
        labelStyle: TextStyle(
          fontFamily: 'Roboto',
          fontSize: 14,
          fontWeight: FontWeight.w500,
          color: text,
        ),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
      ),
      cardTheme: CardThemeData(
        elevation: 0,
        color: scheme.surface,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(10),
          side: borderSide,
        ),
      ),
      dividerTheme: DividerThemeData(color: ext.border, thickness: 1, space: 1),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: scheme.surface,
        contentPadding: const EdgeInsets.symmetric(
          horizontal: PocketDeskSpacing.s16,
          vertical: PocketDeskSpacing.s16,
        ),
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(8),
          borderSide: borderSide,
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(8),
          borderSide: borderSide,
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(8),
          borderSide: BorderSide(color: scheme.primary, width: 2),
        ),
        labelStyle: TextStyle(fontSize: 14, color: muted),
      ),
      dialogTheme: DialogThemeData(
        elevation: 0,
        backgroundColor: scheme.surface,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(12),
          side: borderSide,
        ),
      ),
      snackBarTheme: SnackBarThemeData(
        elevation: 0,
        behavior: SnackBarBehavior.floating,
        backgroundColor: ext.surfaceAlt,
        contentTextStyle: TextStyle(
          fontFamily: 'Roboto',
          fontSize: 14,
          color: text,
        ),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(8),
          side: borderSide,
        ),
      ),
      bottomSheetTheme: BottomSheetThemeData(
        elevation: 0,
        backgroundColor: scheme.surface,
        modalBackgroundColor: scheme.surface,
        showDragHandle: true,
        shape: const RoundedRectangleBorder(
          borderRadius: BorderRadius.vertical(top: Radius.circular(16)),
        ),
      ),
    );
  }

  static ThemeData light() {
    final scheme = ColorScheme(
      brightness: Brightness.light,
      primary: _lightPrimary,
      onPrimary: Colors.white,
      primaryContainer: _lightPrimaryContainer,
      onPrimaryContainer: _lightOnPrimaryContainer,
      secondary: _lightPrimary,
      onSecondary: Colors.white,
      secondaryContainer: PocketDeskColors.light.surfaceAlt,
      onSecondaryContainer: _lightText,
      error: const Color(0xFFB91C1C),
      onError: Colors.white,
      errorContainer: const Color(0xFFFEE2E2),
      onErrorContainer: const Color(0xFF991B1B),
      surface: _lightSurface,
      onSurface: _lightText,
      surfaceContainerLowest: _lightBg,
      surfaceContainerLow: _lightSurface,
      surfaceContainer: PocketDeskColors.light.surfaceAlt,
      surfaceContainerHigh: PocketDeskColors.light.surfaceAlt,
      surfaceContainerHighest: PocketDeskColors.light.touchpadSurface,
      onSurfaceVariant: _lightMuted,
      outline: PocketDeskColors.light.border,
      outlineVariant: PocketDeskColors.light.border,
    );
    return _build(scheme, PocketDeskColors.light);
  }

  static ThemeData dark() {
    final scheme = ColorScheme(
      brightness: Brightness.dark,
      primary: _darkPrimary,
      onPrimary: _darkOnPrimary,
      primaryContainer: _darkPrimaryContainer,
      onPrimaryContainer: _darkOnPrimaryContainer,
      secondary: _darkPrimary,
      onSecondary: _darkOnPrimary,
      secondaryContainer: PocketDeskColors.dark.surfaceAlt,
      onSecondaryContainer: _darkText,
      error: const Color(0xFFF87171),
      onError: const Color(0xFF1A0707),
      errorContainer: const Color(0xFF3B1214),
      onErrorContainer: const Color(0xFFFCA5A5),
      surface: _darkSurface,
      onSurface: _darkText,
      surfaceContainerLowest: _darkBg,
      surfaceContainerLow: _darkSurface,
      surfaceContainer: PocketDeskColors.dark.surfaceAlt,
      surfaceContainerHigh: PocketDeskColors.dark.surfaceAlt,
      surfaceContainerHighest: PocketDeskColors.dark.touchpadSurface,
      onSurfaceVariant: _darkMuted,
      outline: PocketDeskColors.dark.border,
      outlineVariant: PocketDeskColors.dark.border,
    );
    return _build(scheme, PocketDeskColors.dark);
  }
}
