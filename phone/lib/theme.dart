import 'package:material_ui/material_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Freddy's "liquid glass" colours, the same as the dashboard on the PC: a deep (or pale) background with slow
/// colour orbs, translucent panels with a bright rim, a blue-to-violet accent, and green/amber/red status.
class Palette extends ThemeExtension<Palette> {
  const Palette({
    required this.bg,
    required this.surface,
    required this.panel,
    required this.panel2,
    required this.line,
    required this.rim,
    required this.ink,
    required this.ink2,
    required this.muted,
    required this.accent,
    required this.accent2,
    required this.accentInk,
    required this.good,
    required this.warn,
    required this.bad,
    required this.info,
    required this.orbs,
  });

  /// [bg] the page behind the orbs; [surface] solid, for dialogs and sheets; [panel] the glass fill;
  /// [panel2] a slightly stronger fill for rows inside a panel; [line] dividers; [rim] the panel's bright edge.
  final Color bg, surface, panel, panel2, line, rim, ink, ink2, muted, accent, accent2, accentInk, good, warn, bad, info;
  final List<Color> orbs;

  LinearGradient get accentGradient =>
      LinearGradient(begin: Alignment.topLeft, end: Alignment.bottomRight, colors: [accent, accent2]);

  static const dark = Palette(
    bg: Color(0xFF070A12),
    surface: Color(0xFF111726),
    panel: Color(0x0EFFFFFF), // white 5.5 %
    panel2: Color(0x17FFFFFF), // white 9 %
    line: Color(0x1FFFFFFF),
    rim: Color(0x59FFFFFF),
    ink: Color(0xFFEEF2F8),
    ink2: Color(0xFFB9C3D2),
    muted: Color(0xFF8590A3),
    accent: Color(0xFF8AB4FF),
    accent2: Color(0xFFB48CFF),
    accentInk: Color(0xFF0B1020),
    good: Color(0xFF4FDC9F),
    warn: Color(0xFFFFB35C),
    bad: Color(0xFFFF6B6B),
    info: Color(0xFF8AB4FF),
    orbs: [Color(0x6B3B5BFF), Color(0x6B00B8A3), Color(0x6BFF7A59), Color(0x6BA855F7)], // about 0.42
  );

  static const light = Palette(
    bg: Color(0xFFEEF2F9),
    surface: Color(0xFFF8FAFE),
    panel: Color(0x85FFFFFF), // white 52 %
    panel2: Color(0xB3FFFFFF),
    line: Color(0x1A111A2B),
    rim: Color(0xE6FFFFFF),
    ink: Color(0xFF111A2B),
    ink2: Color(0xFF3B475C),
    muted: Color(0xFF6A768B),
    accent: Color(0xFF2F6FE4),
    accent2: Color(0xFF7B4DFF),
    accentInk: Color(0xFFFFFFFF),
    good: Color(0xFF11996A),
    warn: Color(0xFFC8650D),
    bad: Color(0xFFD63C3C),
    info: Color(0xFF2F6FE4),
    orbs: [Color(0xBF8FC4FF), Color(0xBF9FF0DA), Color(0xBFFFC4A8), Color(0xBFD2BCFF)], // about 0.75
  );

  static Palette of(BuildContext context) => Theme.of(context).extension<Palette>()!;

  @override
  Palette copyWith() => this;

  @override
  Palette lerp(Palette? other, double t) => t < .5 || other == null ? this : other;
}

/// Auto (follows the phone), Light or Dark, kept in the app's prefs. Changing it redraws the app at once.
class ThemeController {
  static final mode = ValueNotifier<ThemeMode>(ThemeMode.system);
  static final _prefs = SharedPreferencesAsync();

  static Future<void> load() async {
    try {
      mode.value = parse(await _prefs.getString('theme_mode'));
    } catch (_) {}
  }

  static ThemeMode parse(String? s) =>
      switch (s) { 'light' => ThemeMode.light, 'dark' => ThemeMode.dark, _ => ThemeMode.system };

  static Future<void> set(ThemeMode m) async {
    mode.value = m;
    await _prefs.setString('theme_mode', m.name);
  }

  /// Auto -> Light -> Dark -> Auto, for the one-tap button in the app bar.
  static Future<void> cycle() => set(switch (mode.value) {
        ThemeMode.system => ThemeMode.light,
        ThemeMode.light => ThemeMode.dark,
        ThemeMode.dark => ThemeMode.system,
      });

  static IconData icon(ThemeMode m) => switch (m) {
        ThemeMode.system => Icons.brightness_auto_outlined,
        ThemeMode.light => Icons.light_mode_outlined,
        ThemeMode.dark => Icons.dark_mode_outlined,
      };

  static String label(ThemeMode m) =>
      switch (m) { ThemeMode.system => 'Auto', ThemeMode.light => 'Light', ThemeMode.dark => 'Dark' };
}

ThemeData freddyTheme(Brightness b) {
  final p = b == Brightness.dark ? Palette.dark : Palette.light;
  final scheme = ColorScheme(
    brightness: b,
    primary: p.accent,
    onPrimary: p.accentInk,
    primaryContainer: p.accent.withValues(alpha: .18),
    onPrimaryContainer: p.ink,
    secondary: p.accent2,
    onSecondary: p.accentInk,
    error: p.bad,
    onError: Colors.white,
    errorContainer: p.bad.withValues(alpha: .16),
    surface: p.surface,
    onSurface: p.ink,
    onSurfaceVariant: p.ink2,
    surfaceContainerLowest: p.bg,
    surfaceContainerLow: p.surface,
    surfaceContainer: p.surface,
    surfaceContainerHigh: p.surface,
    surfaceContainerHighest: p.surface,
    outline: p.muted,
    outlineVariant: p.line,
  );
  final base = ThemeData(colorScheme: scheme, useMaterial3: true, brightness: b);
  final text = base.textTheme.apply(bodyColor: p.ink, displayColor: p.ink);
  const pill = StadiumBorder();
  return base.copyWith(
    extensions: [p],
    scaffoldBackgroundColor: Colors.transparent, // the orbs behind every screen show through
    canvasColor: p.surface,
    dividerColor: p.line,
    textTheme: text.copyWith(
      titleMedium: text.titleMedium?.copyWith(fontWeight: FontWeight.w600, letterSpacing: .1),
      labelSmall: text.labelSmall?.copyWith(color: p.muted, letterSpacing: .6),
      bodySmall: text.bodySmall?.copyWith(color: p.muted),
    ),
    appBarTheme: AppBarTheme(
      backgroundColor: Colors.transparent,
      surfaceTintColor: Colors.transparent,
      foregroundColor: p.ink,
      elevation: 0,
      scrolledUnderElevation: 0,
      titleTextStyle: text.titleLarge?.copyWith(fontWeight: FontWeight.w700),
    ),
    cardTheme: CardThemeData(
      color: p.panel,
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      margin: const EdgeInsets.only(bottom: 12),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(22), side: BorderSide(color: p.line)),
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: Colors.transparent,
      surfaceTintColor: Colors.transparent,
      indicatorColor: p.accent.withValues(alpha: .20),
      indicatorShape: pill,
      height: 66,
      iconTheme: WidgetStateProperty.resolveWith(
          (s) => IconThemeData(color: s.contains(WidgetState.selected) ? p.accent : p.muted)),
      labelTextStyle: WidgetStateProperty.resolveWith((s) => TextStyle(
          fontSize: 12,
          fontWeight: s.contains(WidgetState.selected) ? FontWeight.w600 : FontWeight.w500,
          color: s.contains(WidgetState.selected) ? p.ink : p.muted)),
    ),
    filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
            backgroundColor: p.accent, foregroundColor: p.accentInk, shape: pill, minimumSize: const Size(0, 46))),
    outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
            foregroundColor: p.ink,
            backgroundColor: p.panel,
            side: BorderSide(color: p.line),
            shape: pill,
            minimumSize: const Size(0, 46))),
    textButtonTheme: TextButtonThemeData(style: TextButton.styleFrom(foregroundColor: p.accent, shape: pill)),
    segmentedButtonTheme: SegmentedButtonThemeData(
      style: ButtonStyle(
        shape: const WidgetStatePropertyAll(pill),
        side: WidgetStatePropertyAll(BorderSide(color: p.line)),
        backgroundColor: WidgetStateProperty.resolveWith(
            (s) => s.contains(WidgetState.selected) ? p.accent.withValues(alpha: .22) : p.panel),
        foregroundColor: WidgetStateProperty.resolveWith((s) => s.contains(WidgetState.selected) ? p.ink : p.ink2),
      ),
    ),
    chipTheme: ChipThemeData(
      shape: StadiumBorder(side: BorderSide(color: p.line)),
      backgroundColor: p.panel,
      selectedColor: p.accent.withValues(alpha: .24),
      checkmarkColor: p.accent,
      labelStyle: text.labelLarge?.copyWith(color: p.ink, fontSize: 13),
      side: BorderSide(color: p.line),
    ),
    floatingActionButtonTheme: FloatingActionButtonThemeData(
        backgroundColor: p.accent, foregroundColor: p.accentInk, elevation: 0, shape: const CircleBorder()),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: p.panel2,
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: BorderSide(color: p.line)),
      enabledBorder:
          OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: BorderSide(color: p.line)),
      focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(16), borderSide: BorderSide(color: p.accent, width: 1.4)),
    ),
    // "Liquid" controls: a fat translucent track with a bright round thumb.
    switchTheme: SwitchThemeData(
      thumbColor: WidgetStateProperty.resolveWith((s) => s.contains(WidgetState.selected) ? Colors.white : p.ink2),
      trackColor: WidgetStateProperty.resolveWith((s) => s.contains(WidgetState.selected) ? p.accent : p.panel2),
      trackOutlineColor:
          WidgetStateProperty.resolveWith((s) => s.contains(WidgetState.selected) ? p.accent : p.line),
    ),
    sliderTheme: SliderThemeData(
      activeTrackColor: p.accent,
      inactiveTrackColor: p.panel2,
      thumbColor: Colors.white,
      overlayColor: p.accent.withValues(alpha: .16),
      trackHeight: 8,
      thumbShape: const RoundSliderThumbShape(enabledThumbRadius: 12, elevation: 3),
      valueIndicatorColor: p.surface,
      valueIndicatorTextStyle: text.labelLarge?.copyWith(color: p.ink),
    ),
    checkboxTheme: CheckboxThemeData(
      fillColor: WidgetStateProperty.resolveWith((s) => s.contains(WidgetState.selected) ? p.accent : null),
      side: BorderSide(color: p.muted, width: 1.5),
    ),
    listTileTheme:
        ListTileThemeData(iconColor: p.ink2, subtitleTextStyle: TextStyle(color: p.muted, fontSize: 13)),
    snackBarTheme: SnackBarThemeData(
        backgroundColor: p.surface,
        contentTextStyle: text.bodyMedium?.copyWith(color: p.ink),
        behavior: SnackBarBehavior.floating,
        shape: StadiumBorder(side: BorderSide(color: p.line))),
    dialogTheme: DialogThemeData(
        backgroundColor: p.surface,
        surfaceTintColor: Colors.transparent,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(26))),
    bottomSheetTheme: BottomSheetThemeData(
        backgroundColor: p.surface,
        surfaceTintColor: Colors.transparent,
        shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(26)))),
    popupMenuTheme:
        PopupMenuThemeData(color: p.surface, shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16))),
    timePickerTheme: TimePickerThemeData(backgroundColor: p.surface),
    progressIndicatorTheme: ProgressIndicatorThemeData(color: p.accent),
  );
}
