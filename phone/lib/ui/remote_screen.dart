import 'dart:async';

import 'package:alarm/alarm.dart';
import 'package:alarm/utils/alarm_set.dart';
import 'package:material_ui/material_ui.dart';

import '../camera_feed.dart';
import '../pc_link.dart';
import '../planner.dart';
import '../remote.dart';
import '../theme.dart';
import '../voice.dart';
import 'kit.dart';

/// Freddy's live camera and talking to Freddy with the phone's mic.
/// The stream and the mic run only while this screen is in front and no phone alarm is ringing.
class RemoteScreen extends StatefulWidget {
  const RemoteScreen({super.key, required this.pc});

  final ValueNotifier<PcState> pc;

  @override
  State<RemoteScreen> createState() => _RemoteScreenState();
}

class _RemoteScreenState extends State<RemoteScreen> with WidgetsBindingObserver {
  final _feed = CameraFeed();
  StreamSubscription<AlarmSet>? _ringSub;
  bool _foreground = true, _ringing = false;
  bool _cloudOnly = false, _userPaused = false;
  StreamQuality _quality = StreamQuality.normal;
  bool? _cameraPausedLocal;                             // shown until the PC confirms
  DateTime _cameraPausedAt = DateTime(2000);

  // Talk
  bool _speakReplies = true, _handsFree = false, _holding = false, _asking = false, _rotating = false;
  DateTime _holdStart = DateTime(2000);
  String _partial = '', _you = '', _reply = '';
  int _hfGen = 0;
  bool? _pcVoiceLocal;

  bool get _active => _foreground && !_ringing && mounted;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _ringing = Alarm.ringing.value.alarms.isNotEmpty;
    _ringSub = Alarm.ringing.listen((s) {
      final r = s.alarms.isNotEmpty;
      if (r != _ringing) {
        _ringing = r;
        _sync();
      }
    });
    widget.pc.addListener(_onPc);
    Voice.stops.addListener(_onVoiceStopped);
    Planner.prefs.getBool('speak_replies').then((v) {
      if (v != null && mounted) setState(() => _speakReplies = v);
    });
    _sync();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    widget.pc.removeListener(_onPc);
    Voice.stops.removeListener(_onVoiceStopped);
    _ringSub?.cancel();
    _hfGen++;
    Voice.stopAll();
    _feed.dispose();                                    // closes the socket / tells the PC to stop the cloud stream
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final fg = state == AppLifecycleState.resumed;
    // "inactive" also comes with the mic permission dialog, so only hidden/paused count as leaving.
    if (fg || state == AppLifecycleState.hidden || state == AppLifecycleState.paused) {
      if (fg != _foreground) {
        _foreground = fg;
        _sync();
      }
    }
  }

  void _onPc() {
    final s = widget.pc.value;
    if (s.online) _feed.update(RemoteInfo.of(s));
    if (_feed.mode.value == FeedMode.off && _active && !_userPaused && s.online && _feed.error.value == null) _sync();
    if (mounted) setState(() {});
  }

  void _onVoiceStopped() {
    // Stopped from outside (alarm or app hidden): hands-free turns itself off.
    if (_handsFree && !_active && mounted) setState(() => _handsFree = false);
  }

  /// Streams only while the screen is in front and nothing rings; everything stops otherwise.
  Future<void> _sync() async {
    if (!mounted) return;
    if (_active && !_userPaused && widget.pc.value.online) {
      if (_feed.mode.value == FeedMode.off) {
        await _feed.start(RemoteInfo.of(widget.pc.value), cloudOnly: _cloudOnly, quality: _quality);
      }
    } else {
      await _feed.stop();
    }
    if (!_active) {
      _hfGen++;
      _handsFree = false;
      await Voice.stopAll();
    }
    if (mounted) setState(() {});
  }

  Future<void> _restart() async {
    await _feed.stop();
    await _sync();
  }

  // ---- camera ------------------------------------------------------------------------------------------------

  bool get _cameraPaused {
    final st = _feed.status.value;
    final fromPc = st['paused'] as bool? ?? widget.pc.value.state['camera_paused'] == true;
    if (_cameraPausedLocal != null && DateTime.now().difference(_cameraPausedAt) < const Duration(seconds: 8)) {
      if (_cameraPausedLocal == fromPc) _cameraPausedLocal = null;
      return _cameraPausedLocal ?? fromPc;
    }
    return fromPc;
  }

  Future<void> _toggleCamera() async {
    final want = !_cameraPaused;
    setState(() {
      _cameraPausedLocal = want;
      _cameraPausedAt = DateTime.now();
    });
    final err = await _feed.setCameraPaused(want);
    if (!mounted) return;
    if (err != null) {
      setState(() => _cameraPausedLocal = null);
      toast(context, err);
    } else {
      toast(context, want ? 'Freddy\'s camera is paused.' : 'Freddy\'s camera is back on.');
    }
  }

  /// A new secret for the Wi-Fi camera: anyone holding the old one is cut off. The PC closes open streams and
  /// publishes the new secret in pc_state; the stream starts again once it has arrived.
  Future<void> _rotateSecret() async {
    final old = RemoteInfo.of(widget.pc.value).token;
    setState(() => _rotating = true);
    final r = await PcLink.run('remote/rotate', {}, const Duration(seconds: 20));
    for (var i = 0; i < 20 && mounted && RemoteInfo.of(widget.pc.value).token == old; i++) {
      await Future.delayed(const Duration(milliseconds: 500));
    }
    if (!mounted) return;
    setState(() => _rotating = false);
    if (r['ok'] == false) {
      toast(context, (r['error'] as String?) ?? 'Could not change the secret.');
      return;
    }
    toast(context, 'New camera secret made.');
    if (!_userPaused) await _restart();
  }

  Future<void> _toggleStream() async {
    if (_feed.mode.value == FeedMode.off) {
      setState(() => _userPaused = false);
      await _sync();
      return;
    }
    final p = !_feed.paused.value;
    setState(() => _userPaused = p);
    await _feed.pause(p);
    if (mounted) setState(() {});
  }

  // ---- talk --------------------------------------------------------------------------------------------------

  Future<void> _ask(String heard) async {
    final args = voiceArgs(heard);
    final text = args['text'] as String;
    if (text.isEmpty) return;
    final what = riskyAction(text);
    if (what != null && !await _confirmSend(text, what)) {
      if (mounted) {
        setState(() {
          _you = text;
          _reply = 'Not sent.';
          _partial = '';
        });
      }
      return;
    }
    if (!mounted) return;
    setState(() {
      _asking = true;
      _you = args['text'] as String;
      _reply = '';
      _partial = '';
    });
    final r = await PcLink.run('voice', args, const Duration(seconds: 40));
    if (!mounted) return;
    final reply = r['ok'] == false ? (r['error'] as String? ?? 'That did not work.') : (r['text'] as String? ?? '');
    setState(() {
      _asking = false;
      _reply = reply;
    });
    if (_speakReplies && _active && r['ok'] != false) await Voice.speak((r['say'] ?? r['text'] ?? '') as String);
  }

  /// Asks before sending a request that could start or end sleep mode or change an alarm: the mic may have heard
  /// someone else. Nothing is sent unless the user taps Send.
  Future<bool> _confirmSend(String text, String what) async {
    if (!mounted) return false;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Send this to Freddy?'),
        content: Text('"$text"\n\nThis could $what. The mic may have heard someone else.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Send')),
        ],
      ),
    );
    return ok == true;
  }

  Future<void> _holdDown() async {
    if (_asking || !widget.pc.value.online) return;
    _hfGen++;                                            // hold-to-talk takes the mic from hands-free for now
    await Voice.stopAll();
    setState(() {
      _holding = true;
      _partial = '';
      _holdStart = DateTime.now();
    });
    final f = Voice.listen(
      listenFor: const Duration(seconds: 60),
      pauseFor: const Duration(seconds: 10),
      onPartial: (t) => mounted ? setState(() => _partial = t) : null,
    );
    final heard = await f;
    if (!mounted) return;
    setState(() => _holding = false);
    if (heard.isNotEmpty) {
      await _ask(heard);
    } else if (DateTime.now().difference(_holdStart) < const Duration(milliseconds: 700)) {
      toast(context, 'Hold the mic while you talk, then let go.');
    } else if (Voice.lastError != null && Voice.lastError != 'error_no_match') {
      toast(context, 'Could not hear that (${Voice.lastError}).');
    }
    if (_handsFree && _active) unawaited(_handsFreeLoop());
  }

  void _holdUp() {
    Voice.finish();
  }

  Future<void> _setHandsFree(bool on) async {
    setState(() => _handsFree = on);
    if (on) {
      unawaited(_handsFreeLoop());
    } else {
      _hfGen++;
      await Voice.stopAll();
    }
  }

  /// Listens in a loop and acts only on phrases that start with "Freddy". A bare "Freddy" gets "Yes?", and the next
  /// phrase within 6 s is the command.
  Future<void> _handsFreeLoop() async {
    final gen = ++_hfGen;
    DateTime? armedUntil;
    var quickFails = 0;
    bool alive() => _handsFree && gen == _hfGen && _active && !_holding;
    while (alive()) {
      if (_asking) {
        await Future.delayed(const Duration(milliseconds: 300));
        continue;
      }
      final started = DateTime.now();
      final heard = await Voice.listen(
        listenFor: const Duration(seconds: 30),
        pauseFor: const Duration(milliseconds: 2500),
        onPartial: (t) => mounted && gen == _hfGen ? setState(() => _partial = t) : null,
      );
      if (!alive()) break;
      if (mounted) setState(() => _partial = '');
      if (heard.isEmpty) {
        // Silence is normal; errors that return at once must not spin the mic.
        if (DateTime.now().difference(started) < const Duration(seconds: 1)) {
          if (++quickFails >= 5) {
            if (mounted) {
              setState(() => _handsFree = false);
              toast(context, 'Hands-free stopped: the phone\'s speech recogniser is not answering.');
            }
            break;
          }
          await Future.delayed(const Duration(milliseconds: 800));
        }
        continue;
      }
      quickFails = 0;
      String? cmd;
      if (armedUntil != null && DateTime.now().isBefore(armedUntil)) {
        cmd = stripWakeWord(heard);
        armedUntil = null;
      } else {
        cmd = afterWakeWord(heard);
        if (cmd == null) continue;                       // not for Freddy
        if (cmd.isEmpty) {
          await Voice.speak('Yes?');
          armedUntil = DateTime.now().add(const Duration(seconds: 6));
          continue;
        }
      }
      if (cmd.isNotEmpty) await _ask(cmd);
    }
  }

  Future<void> _setPcVoice(bool on) async {
    setState(() => _pcVoiceLocal = on);
    final r = await PcLink.run('settings', {'voice_commands': on});
    if (!mounted) return;
    if (r['ok'] == false) toast(context, r['error'] as String? ?? 'Could not change that.');
    setState(() => _pcVoiceLocal = null);
  }

  // ---- UI ----------------------------------------------------------------------------------------------------

  @override
  Widget build(BuildContext context) {
    final s = widget.pc.value;
    return Scaffold(
      appBar: AppBar(title: const Text('Remote')),
      body: ListView(padding: const EdgeInsets.fromLTRB(12, 4, 12, 24), children: [
        _cameraCard(s),
        _talkCard(s),
      ]),
    );
  }

  Widget _cameraCard(PcState s) {
    final p = Palette.of(context);
    return ListenableBuilder(
      listenable: Listenable.merge([_feed.frame, _feed.mode, _feed.status, _feed.error, _feed.paused]),
      builder: (context, _) {
        final mode = _feed.mode.value;
        final frame = _feed.frame.value;
        final st = {
          'paused': s.state['camera_paused'] == true,
          'present': s.present,
          'quiet': s.quiet,
          'alarm': s.alarm['state'],
          'camera': s.status,
          ..._feed.status.value,
        };
        final camPaused = _cameraPaused;
        final showFrame = frame != null && (mode == FeedMode.wifi || mode == FeedMode.cloud);
        final note = !s.online
            ? 'Your PC is offline.'
            : _ringing
                ? 'Paused while the alarm rings.'
                : _userPaused || _feed.paused.value
                    ? 'Stream paused.'
                    : mode == FeedMode.connecting
                        ? 'Connecting…'
                        : mode == FeedMode.off
                            ? (_feed.error.value ?? 'Not streaming.')
                            : 'Waiting for the first picture…';

        return Section(
          title: 'Live camera',
          icon: Icons.videocam_outlined,
          trailing: switch (mode) {
            FeedMode.wifi => const Pill('Wi-Fi', tone: Tone.good),
            FeedMode.cloud => const Pill('Away · Supabase', tone: Tone.info),
            FeedMode.connecting => const Pill('Connecting', tone: Tone.neutral),
            FeedMode.off => const Pill('Off', tone: Tone.neutral),
          },
          children: [
            ClipRRect(
              borderRadius: BorderRadius.circular(10),
              child: AspectRatio(
                aspectRatio: 4 / 3,
                child: Container(
                  color: Colors.black,
                  alignment: Alignment.center,
                  child: showFrame && !_feed.paused.value
                      ? Image.memory(frame, gaplessPlayback: true, fit: BoxFit.contain, width: double.infinity)
                      : Padding(
                          padding: const EdgeInsets.all(16),
                          child: Text(note, textAlign: TextAlign.center, style: const TextStyle(color: Colors.white70)),
                        ),
                ),
              ),
            ),
            const SizedBox(height: 8),
            Row(children: [
              Icon(camPaused ? Icons.videocam_off_outlined : Icons.visibility_outlined, size: 16,
                  color: camPaused ? p.warn : p.muted),
              const SizedBox(width: 6),
              Expanded(
                child: Text(camPaused ? 'Camera paused' : cameraLine(st),
                    style: TextStyle(fontSize: 13, color: camPaused || st['alarm'] == 'ringing' ? p.warn : p.ink2)),
              ),
              if (st['at'] != null) Text('${st['at']}', style: TextStyle(fontSize: 12, color: p.muted)),
            ]),
            if (_feed.error.value != null && mode != FeedMode.off) ...[
              const SizedBox(height: 4),
              Text(_feed.error.value!, style: TextStyle(fontSize: 12, color: p.muted)),
            ],
            const SizedBox(height: 12),
            Row(children: [
              Expanded(
                child: OutlinedButton.icon(
                  onPressed: !s.online || _ringing ? null : _toggleStream,
                  icon: Icon(_userPaused || mode == FeedMode.off ? Icons.play_arrow : Icons.pause, size: 20),
                  label: Text(_userPaused || mode == FeedMode.off ? 'Resume stream' : 'Pause stream'),
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: OutlinedButton.icon(
                  onPressed: !s.online ? null : _toggleCamera,
                  icon: Icon(camPaused ? Icons.videocam_outlined : Icons.videocam_off_outlined, size: 20),
                  label: Text(camPaused ? 'Resume camera' : 'Pause camera'),
                ),
              ),
            ]),
            const SizedBox(height: 12),
            Text('Quality', style: TextStyle(fontSize: 12.5, color: p.muted)),
            const SizedBox(height: 6),
            SizedBox(
              width: double.infinity,
              child: SegmentedButton<StreamQuality>(
                showSelectedIcon: false,
                segments: [for (final q in StreamQuality.values) ButtonSegment(value: q, label: Text(q.label))],
                selected: {_quality},
                onSelectionChanged: mode == FeedMode.cloud
                    ? null
                    : (v) {
                        setState(() => _quality = v.first);
                        _feed.setQuality(v.first);
                      },
              ),
            ),
            if (mode == FeedMode.cloud) ...[
              const SizedBox(height: 4),
              Text('Away from home the picture comes through Supabase at about ${RemoteInfo.of(s).cloudFps} fps.',
                  style: TextStyle(fontSize: 12, color: p.muted)),
            ],
            const SizedBox(height: 12),
            Text('Connection', style: TextStyle(fontSize: 12.5, color: p.muted)),
            const SizedBox(height: 6),
            SizedBox(
              width: double.infinity,
              child: SegmentedButton<bool>(
                showSelectedIcon: false,
                segments: const [
                  ButtonSegment(value: false, label: Text('Auto'), icon: Icon(Icons.wifi, size: 18)),
                  ButtonSegment(value: true, label: Text('Supabase only'), icon: Icon(Icons.cloud_outlined, size: 18)),
                ],
                selected: {_cloudOnly},
                onSelectionChanged: (v) {
                  setState(() => _cloudOnly = v.first);
                  if (!_userPaused) _restart();
                },
              ),
            ),
            Align(
              alignment: Alignment.centerLeft,
              child: TextButton.icon(
                onPressed: _rotating ? null : _rotateSecret,
                icon: const Icon(Icons.key, size: 18),
                label: Text(_rotating ? 'Making a new secret…' : 'New camera secret'),
              ),
            ),
          ],
        );
      },
    );
  }

  Widget _talkCard(PcState s) {
    final p = Palette.of(context);
    final pcVoice = _pcVoiceLocal ?? s.listening;
    return Section(title: 'Talk to Freddy', icon: Icons.mic_none, children: [
      Center(
        child: Listener(
          onPointerDown: (_) => _holdDown(),
          onPointerUp: (_) => _holdUp(),
          onPointerCancel: (_) => _holdUp(),
          child: AnimatedContainer(
            duration: const Duration(milliseconds: 150),
            width: _holding ? 96 : 84,
            height: _holding ? 96 : 84,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: !s.online || _asking ? p.panel2 : (_holding ? p.bad : p.accent),
              boxShadow: _holding ? [BoxShadow(color: p.bad.withValues(alpha: 0.4), blurRadius: 24, spreadRadius: 4)] : null,
            ),
            child: _asking
                ? Padding(padding: const EdgeInsets.all(30), child: CircularProgressIndicator(strokeWidth: 2.5, color: p.accent))
                : Icon(Icons.mic, size: 38, color: !s.online ? p.muted : (_holding ? Colors.white : p.accentInk)),
          ),
        ),
      ),
      const SizedBox(height: 8),
      Center(
        child: Text(
          !s.online
              ? 'Works when the PC is online.'
              : _holding
                  ? (_partial.isEmpty ? 'Listening… let go when you\'re done' : _partial)
                  : _asking
                      ? 'Asking Freddy…'
                      : _handsFree
                          ? (_partial.isEmpty ? 'Hands-free: say "Freddy, …"' : _partial)
                          : 'Hold to talk',
          textAlign: TextAlign.center,
          style: TextStyle(color: p.ink2),
        ),
      ),
      if (_you.isNotEmpty) ...[
        const SizedBox(height: 14),
        Container(
          width: double.infinity,
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(color: p.panel2, borderRadius: BorderRadius.circular(10), border: Border.all(color: p.line)),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('You', style: TextStyle(fontSize: 11.5, color: p.muted, fontWeight: FontWeight.w600)),
            Text(_you),
            const SizedBox(height: 8),
            Text('Freddy', style: TextStyle(fontSize: 11.5, color: p.accent, fontWeight: FontWeight.w600)),
            Text(_reply.isEmpty ? '…' : _reply, style: TextStyle(color: p.ink2)),
          ]),
        ),
      ],
      const SizedBox(height: 6),
      SwitchListTile(
        contentPadding: EdgeInsets.zero,
        secondary: Icon(Icons.hearing, color: p.ink2),
        title: const Text('Hands-free'),
        subtitle: const Text('While this screen is open, Freddy listens for "Freddy, …".'),
        value: _handsFree,
        onChanged: !s.online || _ringing ? null : _setHandsFree,
      ),
      SwitchListTile(
        contentPadding: EdgeInsets.zero,
        secondary: Icon(Icons.volume_up_outlined, color: p.ink2),
        title: const Text('Speak replies on the phone'),
        value: _speakReplies,
        onChanged: (v) {
          setState(() => _speakReplies = v);
          Planner.prefs.setBool('speak_replies', v);
          if (!v) Voice.stopAll();
        },
      ),
      SwitchListTile(
        contentPadding: EdgeInsets.zero,
        secondary: Icon(Icons.record_voice_over_outlined, color: p.ink2),
        title: const Text('Voice commands on the PC'),
        subtitle: const Text('The PC\'s own mic listens for "Freddy".'),
        value: pcVoice,
        onChanged: !s.online ? null : _setPcVoice,
      ),
    ]);
  }
}
