import 'package:flutter/material.dart';

/// Application theme configuration (User-Centered Design calming palette).
class AppTheme {
  AppTheme._();

  static ThemeData get light => ThemeData(
        useMaterial3: true,
        colorSchemeSeed: const Color(0xFF4F7CAC),
      );
}
