part of 'screen_screen.dart';

abstract class _ScreenScreenStateBase extends State<ScreenScreen>
    with WidgetsBindingObserver {
  StreamSubscription<Uint8List>? _framesSubscription;
  StreamSubscription<ScreenInfo>? _infoSubscription;
  StreamSubscription<Map<String, dynamic>>? _errorSubscription;
  final TransformationController _transform = TransformationController();
  final TextEditingController _textController = TextEditingController();
  final FocusNode _textFocus = FocusNode();
  late final PacedInputQueue _input;
  late final ScreenPointerController _pointer;
  Uint8List? _jpeg;
  ScreenInfo? _info;
  int _monitor = 1;
  bool _active = false;
  bool _controlMode = true;
  bool _showKeys = false;
  bool _landscape = false;
  String _statusMessage = '';
  String _sentText = '';
  bool _resettingText = false;
  final Set<String> _stickyKeys = {};
  bool _manualStop = false;
  bool _resumeOnReconnect = false;
  bool _resumeOnForeground = false;
  Offset? _loupePoint;
  final List<(DateTime, int)> _recentFrames = [];
  DateTime? _lastFrameAt;
  int _droppedFrames = 0;
  int _frameWidth = 0;
  int _frameHeight = 0;
  Timer? _statsTimer;

  bool get _canControl => _active && widget.connected && widget.client != null;
}
