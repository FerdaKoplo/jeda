import 'package:flutter_test/flutter_test.dart';
import 'package:jeda_mobile/app.dart';

void main() {
  testWidgets('JedaApp renders boilerplate home view', (tester) async {
    await tester.pumpWidget(const JedaApp());
    expect(find.text('JEDA - Shirley AI Companion (Boilerplate)'), findsOneWidget);
  });
}
