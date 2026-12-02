import 'package:flutter/material.dart';

import 'core/routing/app_routes.dart';
import 'core/theme/app_theme.dart';
import 'ui/features/home/views/home_view.dart';

class JedaApp extends StatelessWidget {
  const JedaApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'JEDA',
      debugShowCheckedModeBanner: false,
      theme: AppTheme.light,
      initialRoute: AppRoutes.home,
      routes: {
        AppRoutes.home: (_) => const HomeView(),
      },
    );
  }
}
