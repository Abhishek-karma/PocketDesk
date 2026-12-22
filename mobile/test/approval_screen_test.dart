import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:pocketdesk/features/connect/approval_screen.dart';

void main() {
  testWidgets('ApprovalScreen submits a 6-digit code', (tester) async {
    final submitted = <String>[];
    await tester.pumpWidget(
      MaterialApp(
        home: ApprovalScreen(
          serverName: 'TEST-PC',
          onApprove: (code) async => submitted.add(code),
        ),
      ),
    );
    expect(find.textContaining('TEST-PC'), findsOneWidget);
    await tester.enterText(find.byType(TextField), '123');
    await tester.tap(find.text('Approve'));
    await tester.pump();
    expect(submitted, isEmpty);

    await tester.enterText(find.byType(TextField), '654321');
    await tester.tap(find.text('Approve'));
    await tester.pump();
    expect(submitted, ['654321']);
  });
}
