part of 'screen_screen.dart';

mixin _ScreenScreenStateUi on _ScreenScreenStateStream {
  void _sendClick(String button) {
    if (!_canControl) return;
    widget.client?.send({'t': 'click', 'b': button, 'n': 1});
    _buzz();
  }

  void _sendScroll(int dy) {
    if (!_canControl) return;
    widget.client?.send({'t': 'scroll', 'dx': 0, 'dy': dy});
    _buzz();
  }

  void _sendKey(String key) {
    if (!_canControl) return;
    if (_stickyKeys.isNotEmpty) {
      final keys = [..._stickyKeys, key];
      if (keys.length <= 4) {
        _input.add({'t': 'hotkey', 'keys': keys});
        setState(_stickyKeys.clear);
        return;
      }
    }
    _input.add({'t': 'key', 'k': key, 'a': 'press'});
  }

  void _toggleSticky(String key) {
    if (!_canControl) return;
    setState(() {
      if (_stickyKeys.contains(key)) {
        _stickyKeys.remove(key);
      } else if (_stickyKeys.length < 3) {
        _stickyKeys.add(key);
      }
    });
  }

  void _onShowKeysChanged(bool value) {
    setState(() => _showKeys = value);
    if (value) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _textFocus.requestFocus();
      });
    } else {
      _textFocus.unfocus();
    }
  }

  void _updateSettings(AppSettings next) {
    widget.onSettingsChanged?.call(next);
  }

  void _onPresetChanged(String preset) {
    final next = widget.settings.applyPreset(preset);
    _updateSettings(next);
    if (_active && widget.connected) {
      widget.client?.send({
        't': 'screen_update',
        'fps': next.screenFps,
        'quality': next.screenQuality,
        'scale': next.screenScale,
      });
    }
  }

  String _statsText() {
    final now = DateTime.now();
    final idle = _lastFrameAt == null ||
        now.difference(_lastFrameAt!) > const Duration(seconds: 1);
    final info = _info;
    final width = _frameWidth > 0 ? _frameWidth : (info?.sw ?? 0);
    final height = _frameHeight > 0 ? _frameHeight : (info?.sh ?? 0);
    final rtt = widget.rttMs == null ? '—' : '${widget.rttMs} ms';
    if (idle) {
      return 'idle · $width×$height · $rtt · dropped $_droppedFrames';
    }
    final bytes = _recentFrames.fold<int>(0, (sum, e) => sum + e.$2);
    final fps = _recentFrames.length;
    final kbps = (bytes * 8 / 1000).round();
    return '$fps fps · $kbps kbps · $width×$height · $rtt'
        ' · dropped $_droppedFrames';
  }

  @override
  Widget build(BuildContext context) {
    if (!widget.available) {
      return const Center(
        child: Padding(
          padding: EdgeInsets.all(24),
          child: Text('Screen capture is not available on this PC.'),
        ),
      );
    }
    final info = _info;
    final aspect = info != null && info.sh > 0 ? info.sw / info.sh : 16 / 9;
    final status = _statusMessage;
    return PopScope(
      canPop: !_landscape,
      onPopInvokedWithResult: (didPop, result) {
        if (!didPop && _landscape) unawaited(_toggleLandscape());
      },
      child: SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(8),
          child: Column(
            children: [
              ScreenToolbar(
                canStart: widget.client != null && widget.connected,
                active: _active,
                onToggleShare: _active ? _stop : _start,
                info: info,
                monitor: _monitor,
                onMonitorChanged: (value) {
                  setState(() => _monitor = value);
                  widget.client?.send({'t': 'screen_update', 'monitor': value});
                },
                controlMode: _controlMode,
                onModeChanged: (value) => setState(() {
                  _controlMode = value;
                  _loupePoint = null;
                }),
                landscape: _landscape,
                onToggleLandscape: () => unawaited(_toggleLandscape()),
                onResetZoom: () => _transform.value = Matrix4.identity(),
                showKeys: _showKeys,
                onShowKeysChanged: _onShowKeysChanged,
                preset: widget.settings.screenPreset,
                onPresetChanged: _onPresetChanged,
                loupe: widget.settings.screenPrecisionLoupe,
                onLoupeChanged: (value) => _updateSettings(
                  widget.settings.copyWith(screenPrecisionLoupe: value),
                ),
                stats: widget.settings.screenShowStats,
                onStatsChanged: (value) => _updateSettings(
                  widget.settings.copyWith(screenShowStats: value),
                ),
              ),
              if (widget.settings.screenShowStats && _active) ...[
                const SizedBox(height: 4),
                Text(
                  _statsText(),
                  style: Theme.of(context).textTheme.labelSmall,
                ),
              ],
              const SizedBox(height: 6),
              Expanded(
                child: ScreenViewer(
                  jpeg: _jpeg,
                  aspectRatio: aspect,
                  transform: _transform,
                  controlMode: _controlMode,
                  loupeEnabled:
                      widget.settings.screenPrecisionLoupe && _active,
                  loupePoint: _loupePoint,
                  onSizeChanged: _pointer.setCanvasSize,
                  onPointerDown: (event, size) {
                    _updateLoupe(event.localPosition, size);
                    _pointer.handleDown(event, size);
                  },
                  onPointerMove: (event, size) {
                    _updateLoupe(event.localPosition, size);
                    _pointer.handleMove(event, size);
                  },
                  onPointerUp: (event, size) {
                    _pointer.handleUp(event, size);
                    if (!widget.settings.screenPrecisionLoupe) {
                      _loupePoint = null;
                    }
                  },
                  onPointerCancel: _pointer.handleCancel,
                ),
              ),
              if (status.isNotEmpty) ...[
                const SizedBox(height: 4),
                Text(
                  status,
                  style: Theme.of(context).textTheme.labelSmall,
                  textAlign: TextAlign.center,
                ),
              ],
              const SizedBox(height: 6),
              ScreenControlBar(
                canControl: _canControl,
                showKeys: _showKeys,
                onClick: _sendClick,
                onScroll: _sendScroll,
                textController: _textController,
                textFocus: _textFocus,
                onSubmitted: () =>
                    _input.add({'t': 'key', 'k': 'enter', 'a': 'press'}),
                onKey: _sendKey,
                stickyKeys: _stickyKeys,
                onToggleSticky: _toggleSticky,
              ),
            ],
          ),
        ),
      ),
    );
  }
}
