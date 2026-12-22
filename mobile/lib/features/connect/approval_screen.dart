import 'package:material_ui/material_ui.dart';

/// Shown while the PC waits for an attended session approval code.
class ApprovalScreen extends StatefulWidget {
  const ApprovalScreen({
    super.key,
    required this.onApprove,
    this.error,
    this.serverName = '',
  });

  final Future<void> Function(String code) onApprove;
  final String? error;
  final String serverName;

  @override
  State<ApprovalScreen> createState() => _ApprovalScreenState();
}

class _ApprovalScreenState extends State<ApprovalScreen> {
  final _code = TextEditingController();
  bool _busy = false;

  @override
  void dispose() {
    _code.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final code = _code.text.trim();
    if (!RegExp(r'^\d{6}$').hasMatch(code)) return;
    setState(() => _busy = true);
    try {
      await widget.onApprove(code);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Scaffold(
      appBar: AppBar(title: const Text('Approve this phone')),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          Text(
            widget.serverName.isEmpty
                ? 'Ask the person at the PC for the 6-digit approval code.'
                : 'Ask the person at ${widget.serverName} for the 6-digit '
                    'approval code.',
            style: Theme.of(context).textTheme.titleMedium,
          ),
          const SizedBox(height: 8),
          const Text(
            'The session stays locked until the code is approved. The code '
            'expires after 120 seconds.',
          ),
          const SizedBox(height: 16),
          if (widget.error != null)
            Container(
              width: double.infinity,
              color: scheme.errorContainer,
              padding: const EdgeInsets.all(12),
              margin: const EdgeInsets.only(bottom: 12),
              child: Text(
                widget.error!,
                style: TextStyle(color: scheme.onErrorContainer),
              ),
            ),
          TextField(
            controller: _code,
            decoration: const InputDecoration(labelText: '6-digit approval code'),
            keyboardType: TextInputType.number,
            maxLength: 6,
            enabled: !_busy,
            onSubmitted: (_) => _submit(),
          ),
          const SizedBox(height: 12),
          FilledButton.icon(
            onPressed: _busy ? null : _submit,
            icon: const Icon(Icons.verified_user_outlined),
            label: const Text('Approve'),
          ),
        ],
      ),
    );
  }
}
