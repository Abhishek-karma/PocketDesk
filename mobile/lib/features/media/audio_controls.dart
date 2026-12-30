import 'dart:async';
import 'dart:typed_data';

import 'package:material_ui/material_ui.dart';

import '../../core/audio_stream.dart';
import '../../core/client.dart';
import '../../core/theme.dart';

/// Start/Stop + local mute controls for PC system audio (`audio.listen`).
class AudioControls extends StatefulWidget {
  const AudioControls({
    super.key,
    required this.client,
    required this.connected,
    required this.available,
    required this.permissions,
    this.playback,
  });

  final DeskClient? client;
  final bool connected;
  final bool available;
  final List<String> permissions;
  final AudioPlayback? playback;

  @override
  State<AudioControls> createState() => _AudioControlsState();
}

class _AudioControlsState extends State<AudioControls> {
  late AudioPlayback _playback;
  StreamSubscription<Map<String, dynamic>>? _eventSub;
  StreamSubscription<Uint8List>? _frameSub;
  StreamSubscription<Map<String, dynamic>>? _errorSub;
  bool _active = false;
  bool _starting = false;
  bool _muted = false;
  bool _disposing = false;
  String? _error;

  bool get _permitted => widget.permissions.contains('audio.listen');
  bool get _canStart =>
      widget.connected && widget.client != null && widget.available && _permitted;

  @override
  void initState() {
    super.initState();
    _playback = widget.playback ?? MethodChannelAudioPlayback();
    _attach(widget.client);
  }

  @override
  void didUpdateWidget(covariant AudioControls oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.playback != widget.playback && widget.playback != null) {
      unawaited(_playback.stop());
      _playback = widget.playback!;
    }
    if (!identical(oldWidget.client, widget.client)) {
      unawaited(_detach());
      _stopLocal(sendStop: oldWidget.connected);
      _attach(widget.client);
      return;
    }
    if (oldWidget.connected && !widget.connected) {
      _stopLocal(sendStop: false);
    }
    final lostPermission =
        oldWidget.permissions.contains('audio.listen') && !_permitted;
    final lostCapability = oldWidget.available && !widget.available;
    if (lostPermission || lostCapability) {
      _stopLocal(sendStop: widget.connected);
    }
  }

  @override
  void dispose() {
    _disposing = true;
    _stopLocal(sendStop: true);
    unawaited(_detach());
    super.dispose();
  }

  void _attach(DeskClient? client) {
    if (client == null) return;
    _eventSub = client.audioEvents.listen(_onAudioEvent);
    _frameSub = client.audioFrames.listen(_onAudioFrame);
    _errorSub = client.serverErrors.listen(_onServerError);
  }

  Future<void> _detach() async {
    await _eventSub?.cancel();
    await _frameSub?.cancel();
    await _errorSub?.cancel();
    _eventSub = null;
    _frameSub = null;
    _errorSub = null;
  }

  Future<void> _start() async {
    if (!_canStart || _active || _starting) return;
    final sent = widget.client!.send({'t': 'audio_start'}) == true;
    if (!sent) {
      if (mounted) {
        setState(() {
          _error = 'Not connected to your PC.';
        });
      }
      return;
    }
    setState(() {
      _starting = true;
      _error = null;
    });
  }

  void _stop() {
    _stopLocal(sendStop: true);
  }

  void _stopLocal({required bool sendStop}) {
    final wasOn = _active || _starting;
    if (sendStop && wasOn && widget.connected) {
      widget.client?.send({'t': 'audio_stop'});
    }
    if (wasOn) {
      unawaited(_playback.stop());
    }
    if (mounted && !_disposing && (wasOn || _muted || _error != null)) {
      setState(() {
        _active = false;
        _starting = false;
        _muted = false;
        _error = sendStop ? null : _error;
      });
    } else {
      _active = false;
      _starting = false;
      _muted = false;
    }
  }

  void _toggleMute() {
    if (!_active) return;
    final next = !_muted;
    setState(() => _muted = next);
    unawaited(_playback.setMuted(next));
  }

  void _onAudioEvent(Map<String, dynamic> event) {
    if (!mounted) return;
    if (event['t'] == 'audio_started') {
      final sampleRate = event['sample_rate'] is int
          ? event['sample_rate'] as int
          : 48000;
      final channels = event['channels'] is int
          ? event['channels'] as int
          : 2;
      unawaited(
        _playback.start(sampleRate: sampleRate, channels: channels),
      );
      setState(() {
        _active = true;
        _starting = false;
        _error = null;
      });
      if (_muted) unawaited(_playback.setMuted(true));
    } else if (event['t'] == 'audio_stopped') {
      _stopLocal(sendStop: false);
    }
  }

  void _onAudioFrame(Uint8List frame) {
    if (!_active) return;
    final parsed = AudioPacket.parse(frame);
    if (parsed == null) return;
    unawaited(_playback.feed(parsed.packet));
  }

  void _onServerError(Map<String, dynamic> error) {
    if (!mounted) return;
    final code = error['code'];
    final msg = error['msg'];
    final text = msg is String ? msg : '';
    if (_starting &&
        (code == 'forbidden' ||
            code == 'not_available' ||
            code == 'bad_message' ||
            code == 'rate_limited')) {
      setState(() {
        _starting = false;
        _error = text.isEmpty ? 'Audio could not start.' : text;
      });
      return;
    }
    if (_active && text.toLowerCase().contains('audio')) {
      _stopLocal(sendStop: false);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (!widget.available) return const SizedBox.shrink();
    final colors = PocketDeskColors.of(context);
    final playing = _active || _starting;
    final scheme = Theme.of(context).colorScheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('System audio', style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: PocketDeskSpacing.s8),
        FilledButton.icon(
          style: FilledButton.styleFrom(
            minimumSize: const Size(double.infinity, PocketDeskTargets.remote),
          ),
          onPressed: _canStart ? (playing ? _stop : _start) : null,
          icon: Icon(playing ? Icons.stop : Icons.volume_up, size: 22),
          label: Text(playing ? 'Stop audio' : 'Start audio'),
        ),
        const SizedBox(height: PocketDeskSpacing.s8),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Mute audio'),
          subtitle: Text(_muted ? 'Muted on this phone' : 'Play on this phone'),
          value: _muted,
          onChanged: _active ? (_) => _toggleMute() : null,
        ),
        if (!_permitted)
          Text(
            'Audio permission is off. Enable audio.listen under Devices in PocketDesk on your PC.',
            style: Theme.of(context).textTheme.bodySmall,
          ),
        if (_error != null) ...[
          const SizedBox(height: PocketDeskSpacing.s8),
          Text(
            _error!,
            style: TextStyle(color: colors.statusDangerFg),
          ),
        ],
        SizedBox(height: PocketDeskSpacing.s8),
        Divider(color: scheme.outlineVariant),
      ],
    );
  }
}
