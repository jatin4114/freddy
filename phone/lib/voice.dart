import 'dart:async';

import 'package:alarm/alarm.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_tts/flutter_tts.dart';
import 'package:speech_to_text/speech_recognition_error.dart';
import 'package:speech_to_text/speech_to_text.dart';

/// The phone's mic and voice, shared by the Remote screen and chat dictation.
/// Everything stops the moment an alarm rings on the phone or the app leaves the screen, so nothing here
/// competes with the alarm for the speaker or the mic.
class Voice {
  static final _stt = SpeechToText();
  static final _tts = FlutterTts();
  static bool _ready = false, _onDevice = true;
  static StreamSubscription? _ringing;
  static AppLifecycleListener? _life;

  static final listening = ValueNotifier<bool>(false);
  static final speaking = ValueNotifier<bool>(false);

  /// Bumped by [stopAll]; loops such as hands-free watch it to know they were stopped from outside.
  static final stops = ValueNotifier<int>(0);

  static Completer<String>? _session;
  static String _heard = '';
  static String? _lastError;
  static bool _finishAsked = false;

  /// Asks for the mic (the first time) and sets up the recogniser. False when speech is not available.
  static Future<bool> init() async {
    if (_ready) return true;
    _ready = await _stt.initialize(
      onError: _onError,
      onStatus: _onStatus,
      options: [SpeechToText.androidNoBluetooth],
    );
    await _tts.awaitSpeakCompletion(true);
    _ringing ??= Alarm.ringing.listen((s) {
      if (s.alarms.isNotEmpty) stopAll();
    });
    _life ??= AppLifecycleListener(onHide: stopAll);
    return _ready;
  }

  static bool get ringing => Alarm.ringing.value.alarms.isNotEmpty;

  /// Listens for one phrase and returns what was heard ('' for nothing). [finish] ends it early (hold-to-talk).
  /// Prefers on-device recognition; if the phone cannot do that, it falls back to the normal recogniser.
  static Future<String> listen({
    Duration listenFor = const Duration(seconds: 30),
    Duration pauseFor = const Duration(seconds: 3),
    void Function(String partial)? onPartial,
  }) async {
    _finishAsked = false;                              // set before any await, so an early finish() still counts
    if (ringing || !await init()) return '';
    for (var attempt = 0; attempt < 2; attempt++) {
      await _endSession();
      final c = _session = Completer<String>();
      _heard = '';
      _lastError = null;
      var gotWords = false;
      try {
        await _stt.listen(
          onResult: (r) {
            _heard = r.recognizedWords;
            gotWords = gotWords || _heard.isNotEmpty;
            onPartial?.call(_heard);
            if (r.finalResult) _complete(c);
          },
          listenOptions: SpeechListenOptions(
            onDevice: _onDevice,
            partialResults: true,
            cancelOnError: true,
            listenMode: ListenMode.dictation,
            listenFor: listenFor,
            pauseFor: pauseFor,
          ),
        );
      } catch (e) {
        _lastError = '$e';
        _complete(c);
      }
      listening.value = _stt.isListening || !c.isCompleted;
      if (_finishAsked) await _stt.stop();             // the button was let go before the mic opened
      final heard = await c.future.timeout(listenFor + const Duration(seconds: 5), onTimeout: () {
        _stt.stop();
        return _heard;
      });
      listening.value = false;
      // On-device recognition missing for this language: try once more with the normal recogniser.
      if (attempt == 0 && _onDevice && !gotWords && _isOnDeviceProblem(_lastError)) {
        _onDevice = false;
        continue;
      }
      return heard.trim();
    }
    return '';
  }

  static bool _isOnDeviceProblem(String? e) =>
      e != null && RegExp(r'language|not_supported|unavailable|server|network|recognizer_busy', caseSensitive: false).hasMatch(e);

  /// Ends the current phrase now and keeps what was heard (the hold-to-talk button was let go).
  static Future<void> finish() async {
    _finishAsked = true;
    if (_session != null && !_session!.isCompleted) await _stt.stop();
  }

  static Future<void> speak(String text) async {
    if (text.trim().isEmpty || ringing) return;
    await _endSession();
    speaking.value = true;
    try {
      await _tts.speak(text);                          // no audio focus request (focus: false)
    } catch (_) {}
    speaking.value = false;
  }

  /// Stops listening and speaking at once.
  static Future<void> stopAll() async {
    stops.value++;
    await _endSession(cancel: true);
    if (speaking.value) {
      speaking.value = false;
      try {
        await _tts.stop();
      } catch (_) {}
    }
  }

  static Future<void> _endSession({bool cancel = false}) async {
    final c = _session;
    if (c != null && !c.isCompleted) {
      if (cancel) {
        await _stt.cancel();
        _heard = '';
      } else {
        await _stt.stop();
      }
      _complete(c);
    }
    listening.value = false;
  }

  static void _complete(Completer<String> c) {
    if (!c.isCompleted) c.complete(_heard);
  }

  static void _onError(SpeechRecognitionError e) {
    _lastError = e.errorMsg;
    final c = _session;
    if (c != null) Timer(const Duration(milliseconds: 300), () => _complete(c));
  }

  static void _onStatus(String s) {
    if (s == SpeechToText.doneStatus) {
      final c = _session;
      // The final words can arrive just after "done".
      if (c != null) Timer(const Duration(milliseconds: 400), () => _complete(c));
    }
  }

  static String? get lastError => _lastError;
}
