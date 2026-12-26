import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:pocketdesk/core/share_target.dart';
import 'package:pocketdesk/features/files/files_screen.dart';

void main() {
  test('parseSharedFileItems accepts valid entries and drops invalid ones', () {
    final parsed = parseSharedFileItems([
      {'path': '/cache/shared/abc_photo.jpg', 'name': 'photo.jpg', 'size': 42},
      {'path': '', 'name': 'empty.jpg', 'size': 1},
      {'path': '/cache/shared/bad', 'name': '  ', 'size': 1},
      {'path': '/cache/shared/neg', 'name': 'neg.bin', 'size': -1},
      {
        'path': '/cache/shared/huge',
        'name': 'huge.bin',
        'size': maxSharedFileBytes + 1,
      },
      'not-a-map',
    ]);
    expect(parsed.length, 1);
    expect(parsed.first.path, '/cache/shared/abc_photo.jpg');
    expect(parsed.first.name, 'photo.jpg');
    expect(parsed.first.size, 42);
  });

  testWidgets('FilesScreen queues shared files and cleans up on dismiss', (
    tester,
  ) async {
    final consumed = <String>[];
    final cleaned = <String>[];
    const shared = SharedFileItem(
      path: '/cache/shared/uuid_notes.txt',
      name: 'notes.txt',
      size: 128,
    );

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: FilesScreen(
            client: null,
            available: true,
            sharedFiles: const [shared],
            onSharedFilesConsumed: consumed.addAll,
            onCleanupSharedFile: (path) async => cleaned.add(path),
          ),
        ),
      ),
    );
    await tester.pump();

    expect(find.text('notes.txt'), findsOneWidget);
    expect(consumed, ['/cache/shared/uuid_notes.txt']);

    await tester.tap(find.byTooltip('Remove'));
    await tester.pump();
    expect(find.text('notes.txt'), findsNothing);
    expect(cleaned, ['/cache/shared/uuid_notes.txt']);
  });
}
