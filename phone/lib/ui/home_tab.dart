import 'package:intl/intl.dart';
import 'package:material_ui/material_ui.dart';

import '../pc_link.dart';
import '../planner.dart';
import '../theme.dart';
import 'freddy_settings.dart';
import 'kit.dart';
import 'lights.dart';
import 'remote_screen.dart';
import 'sleep_mode.dart';

/// The PC at a glance, from `pc_state`: online, at the desk, next alarm, speaker, weather, desk time, lights.
class HomeTab extends StatefulWidget {
  const HomeTab({super.key, required this.pc, required this.openTab});

  final ValueNotifier<PcState> pc;
  final void Function(int) openTab;

  @override
  State<HomeTab> createState() => _HomeTabState();
}

class _HomeTabState extends State<HomeTab> {
  final _busy = <String>{};
  late final _lights = LightControl(() {
    if (mounted) setState(() {});
  });

  /// Runs a command, shows it as busy, and tells the user how it went.
  Future<Map<String, dynamic>> _run(String kind,
      [Map<String, dynamic> args = const {}, String? done, Duration wait = const Duration(seconds: 20)]) async {
    setState(() => _busy.add(kind));
    final r = await PcLink.run(kind, args, wait);
    if (!mounted) return r;
    setState(() => _busy.remove(kind));
    if (r['ok'] == false) {
      toast(context, r['error'] as String? ?? 'That did not work.');
    } else if (done != null) {
      toast(context, done);
    }
    return r;
  }

  Future<void> _say() async {
    final text = TextEditingController();
    final said = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Say on the PC'),
        content: TextField(
            controller: text,
            autofocus: true,
            minLines: 1,
            maxLines: 3,
            decoration: const InputDecoration(hintText: 'Freddy speaks this out loud')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(context, text.text.trim()), child: const Text('Say it')),
        ],
      ),
    );
    if (said != null && said.isNotEmpty) await _run('say', {'text': said}, 'Freddy said it.');
  }

  Future<void> _bedtime(String? current) async {
    final parts = (current ?? '23:30').split(':');
    final t = await showTimePicker(
        context: context,
        helpText: 'Bedtime',
        initialTime: TimeOfDay(hour: int.tryParse(parts[0]) ?? 23, minute: int.tryParse(parts.last) ?? 30));
    if (t == null) return;
    final hm = '${t.hour.toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')}';
    await _run('settings', {'bedtime': hm}, 'Bedtime set to $hm.');
  }

  Future<void> _check() async {
    // The check really plays the speaker and YouTube, so it takes up to about 40 s.
    final r = await _run('alarm/check', {'notify': false}, null, const Duration(seconds: 60));
    if (!mounted || r['ok'] == false) return;
    final items = [for (final i in (r['items'] as List? ?? const [])) Map<String, dynamic>.from(i as Map)];
    if (items.isEmpty) {
      toast(context, 'The check is running on the PC. Its result shows on this card in a moment.');
      return;
    }
    final p = Palette.of(context);
    await showModalBottomSheet(
      context: context,
      showDragHandle: true,
      builder: (context) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(20, 0, 20, 16),
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('Alarm check', style: Theme.of(context).textTheme.titleLarge),
            const SizedBox(height: 8),
            if (r['summary'] != null) Text('${r['summary']}', style: TextStyle(color: p.ink2)),
            for (final i in items)
              ListTile(
                contentPadding: EdgeInsets.zero,
                dense: true,
                leading: Icon(i['ok'] == true ? Icons.check_circle : Icons.error_outline,
                    color: i['ok'] == true ? p.good : p.warn),
                title: Text('${i['name'] ?? i['label'] ?? i['what'] ?? ''}'),
                subtitle: i['detail'] == null && i['text'] == null ? null : Text('${i['detail'] ?? i['text']}'),
              ),
          ]),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return ValueListenableBuilder(
      valueListenable: widget.pc,
      builder: (context, s, _) => ListView(padding: const EdgeInsets.fromLTRB(12, 4, 12, 24), children: [
        _statusCard(s),
        SleepModeCard(
            pc: s,
            openSettings: () => Navigator.push(context,
                MaterialPageRoute(builder: (_) => FreddySettingsScreen(pc: widget.pc, groupId: 'night')))),
        _remoteCard(s),
        _alarmCard(s),
        _factsGrid(s),
        _lightsCard(s),
        _actionsCard(s),
      ]),
    );
  }

  // ---- PC status ---------------------------------------------------------------------------------------------

  Widget _statusCard(PcState s) {
    final p = Palette.of(context);
    final updated = s.updatedAt;
    String ago(DateTime t) {
      final d = DateTime.now().difference(t);
      if (d.inSeconds < 60) return 'just now';
      if (d.inMinutes < 60) return '${d.inMinutes} min ago';
      if (d.inHours < 24) return '${d.inHours} h ago';
      return DateFormat('EEE d MMM HH:mm').format(t);
    }

    final statusText = switch (s.status) {
      null => null,
      'watching' => 'Watching for you',
      final other => other[0].toUpperCase() + other.substring(1),
    };
    return Section(children: [
      Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(_greeting(), style: TextStyle(fontSize: 13, color: p.muted)),
            const SizedBox(height: 2),
            Text(
              !s.online ? 'Your PC is offline' : (s.present ? 'You\'re at your desk' : 'Freddy is on your PC'),
              style: const TextStyle(fontSize: 21, fontWeight: FontWeight.w700),
            ),
          ]),
        ),
        Icon(s.online ? Icons.desktop_windows_outlined : Icons.desktop_access_disabled_outlined,
            color: s.online ? p.accent : p.muted, size: 26),
      ]),
      const SizedBox(height: 12),
      Wrap(spacing: 6, runSpacing: 6, children: [
        Pill(s.online ? 'Online' : 'Offline', tone: s.online ? Tone.good : Tone.bad),
        if (s.online) Pill(s.present ? 'At desk' : 'Away', tone: s.present ? Tone.good : Tone.neutral),
        if (s.online && statusText != null) Pill(statusText, tone: Tone.info, dot: false),
        // pc_state.quiet is the night quiet that sleep mode turns on; quiet_until is Do not disturb.
        if (s.online && s.quiet) const Pill('Night mode', tone: Tone.info),
        if (s.online && s.quietUntil != null) Pill('Quiet until ${DateFormat.Hm().format(s.quietUntil!)}', tone: Tone.warn),
        if (s.online && s.listening) const Pill('Listening', tone: Tone.accent),
      ]),
      const SizedBox(height: 10),
      Text(
        updated == null
            ? 'Waiting for the PC to report in.'
            : 'Updated ${ago(updated)}'
                '${!s.present && s.lastSeen != null ? ' · last seen at the desk ${ago(s.lastSeen!)}' : ''}',
        style: TextStyle(fontSize: 12, color: p.muted),
      ),
    ]);
  }

  String _greeting() {
    final h = DateTime.now().hour;
    final part = h < 5 ? 'Up late' : h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening';
    return '$part · ${DateFormat('EEE d MMM').format(DateTime.now())}';
  }

  // ---- remote ------------------------------------------------------------------------------------------------

  Widget _remoteCard(PcState s) {
    final p = Palette.of(context);
    final camPaused = s.state['camera_paused'] == true;
    return Card(
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => RemoteScreen(pc: widget.pc))),
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 14, 12, 14),
          child: Row(children: [
            Container(
              width: 44,
              height: 44,
              decoration: BoxDecoration(color: p.accent.withValues(alpha: 0.15), borderRadius: BorderRadius.circular(12)),
              child: Icon(Icons.videocam_outlined, color: p.accent),
            ),
            const SizedBox(width: 14),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                const Text('Remote', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 16)),
                Text(
                  !s.online ? 'Live camera and voice, when the PC is online' : (camPaused ? 'Camera paused · talk to Freddy' : 'Live camera · talk to Freddy'),
                  style: TextStyle(fontSize: 12.5, color: camPaused ? p.warn : p.muted),
                ),
              ]),
            ),
            Icon(Icons.mic_none, color: p.muted, size: 20),
            const SizedBox(width: 4),
            Icon(Icons.chevron_right, color: p.muted),
          ]),
        ),
      ),
    );
  }

  // ---- alarm -------------------------------------------------------------------------------------------------

  Widget _alarmCard(PcState s) {
    final p = Palette.of(context);
    final a = s.alarm;
    final state = a['state'] as String? ?? 'idle';
    final ringing = state == 'ringing', snoozed = state == 'snoozed';
    final next = DateTime.tryParse(a['next'] as String? ?? '');
    final enabled = a['enabled'] == true;
    final spk = s.speaker;
    final check = s.check;

    String when(DateTime t) {
      final now = DateTime.now();
      final days = DateTime(t.year, t.month, t.day).difference(DateTime(now.year, now.month, now.day)).inDays;
      final day = days == 0 ? 'Today' : days == 1 ? 'Tomorrow' : DateFormat('EEEE').format(t);
      return '$day · in ${_left(t.difference(now))}';
    }

    return Section(
      title: 'Wake-up alarm',
      icon: Icons.alarm,
      trailing: Pill(
        ringing ? 'Ringing' : snoozed ? 'Snoozed' : enabled ? 'On' : 'Off',
        tone: ringing ? Tone.bad : snoozed ? Tone.warn : enabled ? Tone.good : Tone.neutral,
      ),
      children: [
        Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
          Text(enabled && next != null ? DateFormat.Hm().format(next) : (a['time'] as String? ?? '--:--'),
              style: TextStyle(
                  fontSize: 44, fontWeight: FontWeight.w700, height: 1, color: enabled ? p.ink : p.muted,
                  fontFeatures: const [FontFeature.tabularFigures()])),
          const SizedBox(width: 12),
          Expanded(
            child: Padding(
              padding: const EdgeInsets.only(bottom: 4),
              child: Text(
                !s.online && a.isEmpty
                    ? 'Shows when the PC is online.'
                    : ringing
                        ? 'Ringing on the PC now'
                        : (enabled && next != null ? when(next) : 'Alarm is off'),
                style: TextStyle(color: ringing ? p.bad : p.ink2, fontSize: 13.5),
              ),
            ),
          ),
        ]),
        if (a['song'] != null) ...[
          const SizedBox(height: 8),
          Row(children: [
            Icon(Icons.music_note, size: 15, color: p.muted),
            const SizedBox(width: 4),
            Expanded(child: Text('${a['song']}', maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(color: p.muted, fontSize: 13))),
          ]),
        ],
        const SizedBox(height: 14),
        if (ringing || snoozed) ...[
          Row(children: [
            Expanded(
              child: FilledButton.icon(
                style: FilledButton.styleFrom(backgroundColor: p.bad, foregroundColor: Colors.white, minimumSize: const Size(0, 52)),
                onPressed: _busy.contains('alarm/stop') ? null : () => _run('alarm/stop', const {}, 'Alarm stopped.'),
                icon: const Icon(Icons.stop_circle_outlined),
                label: const Text('Stop', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
              ),
            ),
            if (ringing) ...[
              const SizedBox(width: 10),
              Expanded(
                child: OutlinedButton.icon(
                  style: OutlinedButton.styleFrom(minimumSize: const Size(0, 52)),
                  onPressed: _busy.contains('alarm/snooze') ? null : () => _run('alarm/snooze', const {}, 'Snoozed.'),
                  icon: const Icon(Icons.snooze),
                  label: const Text('Snooze'),
                ),
              ),
            ],
          ]),
          const SizedBox(height: 10),
        ],
        // Speaker the PC plays the alarm on.
        Container(
          padding: const EdgeInsets.fromLTRB(12, 8, 6, 8),
          decoration: BoxDecoration(color: p.panel2, borderRadius: BorderRadius.circular(10), border: Border.all(color: p.line)),
          child: Row(children: [
            Icon(Icons.speaker_outlined, size: 20, color: spk['connected'] == true ? p.good : p.muted),
            const SizedBox(width: 10),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(_speakerName(spk['name'] as String?), style: const TextStyle(fontWeight: FontWeight.w600)),
                Text(spk['connected'] == true ? 'Connected' : _speakerState(spk['state'] as String?),
                    style: TextStyle(fontSize: 12, color: spk['connected'] == true ? p.good : p.muted)),
              ]),
            ),
            if (spk['connected'] != true)
              TextButton(
                onPressed: !s.online || _busy.contains('speaker/connect')
                    ? null
                    : () => _run('speaker/connect', const {}, 'Asked the PC to connect the speaker.'),
                child: Text(_busy.contains('speaker/connect') ? 'Connecting…' : 'Connect'),
              ),
          ]),
        ),
        const SizedBox(height: 10),
        Row(children: [
          Expanded(
            child: OutlinedButton.icon(
              onPressed: !s.online || _busy.contains('alarm/test') ? null : () => _run('alarm/test', const {}, 'The PC is playing a test alarm.'),
              icon: const Icon(Icons.play_arrow_outlined, size: 20),
              label: const Text('Test on PC'),
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: OutlinedButton.icon(
              onPressed: !s.online || _busy.contains('alarm/check') ? null : _check,
              icon: Icon(Icons.fact_check_outlined, size: 20,
                  color: check == null ? null : (check['ok'] == true ? p.good : p.warn)),
              label: Text(_busy.contains('alarm/check') ? 'Checking…' : 'Check'),
            ),
          ),
        ]),
        if (check != null) ...[
          const SizedBox(height: 8),
          Text(
            'Last check ${_hm(check['at'] as String?)}: ${check['ok'] == true ? 'all good' : 'something needs a look'}',
            style: TextStyle(fontSize: 12, color: check['ok'] == true ? p.muted : p.warn),
          ),
        ],
      ],
    );
  }

  String _speakerName(String? n) =>
      (n ?? 'Speaker').replaceAllMapped(RegExp(r'^Speakers \((.*)\)$'), (m) => m[1]!);
  String _speakerState(String? st) => switch (st) {
        null => 'Not connected',
        'not present' => 'Not connected (off or out of range)',
        final x => x[0].toUpperCase() + x.substring(1),
      };

  String _hm(String? iso) {
    final t = DateTime.tryParse(iso ?? '');
    if (t == null) return '';
    final now = DateTime.now();
    return t.year == now.year && t.month == now.month && t.day == now.day
        ? DateFormat.Hm().format(t)
        : DateFormat('EEE HH:mm').format(t);
  }

  String _left(Duration d) {
    if (d.isNegative) return 'now';
    final h = d.inHours, m = d.inMinutes % 60;
    return h == 0 ? '$m min' : '$h h ${m.toString().padLeft(2, '0')} min';
  }

  // ---- facts -------------------------------------------------------------------------------------------------

  Widget _factsGrid(PcState s) {
    final desk = s.deskMin;
    final tiles = [
      Stat(
        icon: Icons.wb_cloudy_outlined,
        label: 'Weather',
        value: _weatherHead(s.weather),
        sub: [_weatherTail(s.weather), s.place].whereType<String>().where((x) => x.isNotEmpty).join(' · '),
      ),
      Stat(
        icon: Icons.timer_outlined,
        label: 'At the desk today',
        value: desk == null ? '—' : (desk >= 60 ? '${desk ~/ 60} h ${desk % 60} min' : '$desk min'),
      ),
      Stat(
        icon: Icons.nightlight_outlined,
        label: 'Bedtime',
        value: s.bedtime ?? '—',
        sub: 'Tap to change',
        onTap: s.online ? () => _bedtime(s.bedtime) : null,
      ),
      Stat(
        icon: Icons.psychology_outlined,
        label: 'Brain',
        value: s.brain?.split('/').last ?? '—',
        sub: s.listening ? 'Listening for "Freddy"' : 'Not listening',
      ),
    ];
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: LayoutBuilder(builder: (context, c) {
        final w = (c.maxWidth - 10) / 2;
        return Wrap(spacing: 10, runSpacing: 10, children: [for (final t in tiles) SizedBox(width: w, child: t)]);
      }),
    );
  }

  String _weatherHead(String? w) {
    if (w == null || w.isEmpty) return '—';
    final m = RegExp(r'(-?\d+)\s*to\s*(-?\d+)\s*°?C').firstMatch(w);
    return m == null ? w.split(',').first : '${m[1]}–${m[2]}°C';
  }

  String? _weatherTail(String? w) {
    if (w == null || w.isEmpty) return null;
    final t = w.split(',').first.trim();
    return t.isEmpty ? null : t[0].toUpperCase() + t.substring(1);
  }

  // ---- lights ------------------------------------------------------------------------------------------------

  Widget _lightsCard(PcState s) {
    final p = Palette.of(context);
    final lights = _lights.merge(s.lights);
    return Section(
      title: 'Lights',
      icon: Icons.lightbulb_outline,
      trailing: TextButton(
        style: TextButton.styleFrom(
          visualDensity: VisualDensity.compact,
          tapTargetSize: MaterialTapTargetSize.shrinkWrap,
          padding: const EdgeInsets.symmetric(horizontal: 8),
        ),
        onPressed: () => widget.openTab(1),
        child: const Text('All controls'),
      ),
      padding: const EdgeInsets.fromLTRB(16, 14, 8, 8),
      children: [
        if (lights.isEmpty)
          Padding(
            padding: const EdgeInsets.only(bottom: 8, right: 8),
            child: Text(s.online ? 'No lights found yet.' : 'Shows when the PC is online.', style: TextStyle(color: p.muted)),
          ),
        for (final l in lights)
          Row(children: [
            Container(
              width: 14,
              height: 14,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                color: lightSwatch(l) ?? Colors.transparent,
                border: Border.all(color: lightSwatch(l) ?? p.line, width: 1.5),
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(lightName(l), style: const TextStyle(fontWeight: FontWeight.w600)),
                Text(
                  l['ok'] != true ? 'Not answering' : (l['on'] == true ? 'On · ${l['dimming'] ?? 100}%' : 'Off'),
                  style: TextStyle(fontSize: 12, color: l['ok'] != true ? p.warn : p.muted),
                ),
              ]),
            ),
            Switch(
              value: l['ok'] == true && l['on'] == true,
              onChanged: s.online && l['ok'] == true
                  ? (v) async {
                      final err = await _lights.send(l['mac'] as String, {'on': v});
                      if (err != null && mounted) toast(context, err);
                    }
                  : null,
            ),
          ]),
      ],
    );
  }

  // ---- quick actions -----------------------------------------------------------------------------------------

  Future<void> _skip(PcState s) async {
    final on = s.skip == null;
    final r = await _run('alarm/skip', {'on': on});
    if (!mounted || r['ok'] == false) return;
    final day = DateTime.tryParse(r['skip'] as String? ?? '');
    toast(context, on && day != null ? 'Skipping the alarm on ${DateFormat('EEE d MMM').format(day)}.' : 'The next alarm is back on.');
    // The phone's backup alarm follows the skip once Supabase has it.
    Future.delayed(const Duration(seconds: 4), Planner.sync);
  }

  Future<void> _quiet(PcState s) async {
    final p = Palette.of(context);
    final minutes = await showModalBottomSheet<int>(
      context: context,
      showDragHandle: true,
      builder: (context) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(20, 0, 20, 16),
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('Do not disturb', style: Theme.of(context).textTheme.titleLarge),
            const SizedBox(height: 6),
            Text('No greetings, nudges or spoken replies on the PC. The alarm still rings.',
                style: TextStyle(color: p.ink2)),
            const SizedBox(height: 14),
            Wrap(spacing: 8, runSpacing: 8, children: [
              for (final (m, label) in const [(30, '30 min'), (60, '1 h'), (120, '2 h'), (240, '4 h')])
                ActionChip(label: Text(label), onPressed: () => Navigator.pop(context, m)),
              if (s.quietUntil != null)
                ActionChip(
                    avatar: Icon(Icons.close, size: 16, color: p.bad),
                    label: const Text('Off'),
                    onPressed: () => Navigator.pop(context, 0)),
            ]),
          ]),
        ),
      ),
    );
    if (minutes == null) return;
    final r = await _run('quiet', {'minutes': minutes});
    if (!mounted || r['ok'] == false) return;
    final until = DateTime.tryParse(r['until'] as String? ?? '')?.toLocal();
    toast(context, minutes == 0 || until == null ? 'Do not disturb is off.' : 'Quiet until ${DateFormat.Hm().format(until)}.');
  }

  Future<void> _testAlarm() async {
    final yes = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Test the PC alarm?'),
        content: const Text('Freddy rings a short test alarm on the PC now (about 45 s), with the speaker and lights, '
            'then puts everything back.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('Ring it')),
        ],
      ),
    );
    if (yes == true) await _run('alarm/test', const {}, 'Test alarm ringing on the PC.');
  }

  Widget _actionsCard(PcState s) {
    final p = Palette.of(context);
    final skipDay = DateTime.tryParse(s.skip ?? '');
    Widget action(IconData icon, String label, String kind, VoidCallback onTap, {bool active = false}) => Expanded(
          child: OutlinedButton(
            style: OutlinedButton.styleFrom(
              padding: const EdgeInsets.symmetric(vertical: 12, horizontal: 6),
              minimumSize: const Size(0, 72),
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18)),
              backgroundColor: active ? p.accent.withValues(alpha: .20) : p.panel,
              side: BorderSide(color: active ? p.accent.withValues(alpha: .55) : p.line),
            ),
            onPressed: !s.online || _busy.contains(kind) ? null : onTap,
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              _busy.contains(kind)
                  ? const SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2))
                  : Icon(icon, size: 22, color: active ? p.accent : null),
              const SizedBox(height: 4),
              Text(label, textAlign: TextAlign.center, maxLines: 2, style: const TextStyle(fontSize: 12.5)),
            ]),
          ),
        );
    return Section(
      title: 'Quick actions',
      icon: Icons.bolt_outlined,
      children: [
        if (s.quietUntil != null || skipDay != null) ...[
          Wrap(spacing: 6, runSpacing: 6, children: [
            if (s.quietUntil != null) Pill('Quiet until ${DateFormat.Hm().format(s.quietUntil!)}', tone: Tone.info),
            if (skipDay != null) Pill('No alarm ${DateFormat('EEE d MMM').format(skipDay)}', tone: Tone.warn),
          ]),
          const SizedBox(height: 10),
        ],
        Row(children: [
          action(Icons.event_busy_outlined, skipDay == null ? 'Skip next alarm' : 'Unskip alarm', 'alarm/skip',
              () => _skip(s), active: skipDay != null),
          const SizedBox(width: 8),
          action(Icons.do_not_disturb_on_outlined, s.quietUntil == null ? 'Quiet' : 'Quiet ${DateFormat.Hm().format(s.quietUntil!)}',
              'quiet', () => _quiet(s), active: s.quietUntil != null),
          const SizedBox(width: 8),
          action(Icons.notifications_active_outlined, 'Test alarm', 'alarm/test', _testAlarm),
        ]),
        const SizedBox(height: 8),
        Row(children: [
          action(Icons.record_voice_over_outlined, 'Say it', 'say', _say),
          const SizedBox(width: 8),
          action(Icons.waving_hand_outlined, 'Greet me', 'test/greet',
              () => _run('test/greet', const {}, 'Freddy is greeting you on the PC.')),
          const SizedBox(width: 8),
          Expanded(
            child: OutlinedButton(
              style: OutlinedButton.styleFrom(
                padding: const EdgeInsets.symmetric(vertical: 12, horizontal: 6),
                minimumSize: const Size(0, 72),
                shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18)),
              ),
              onPressed: () =>
                  Navigator.push(context, MaterialPageRoute(builder: (_) => FreddySettingsScreen(pc: widget.pc))),
              child: const Column(mainAxisSize: MainAxisSize.min, children: [
                Icon(Icons.tune, size: 22),
                SizedBox(height: 4),
                Text('Settings', style: TextStyle(fontSize: 12.5)),
              ]),
            ),
          ),
        ]),
      ],
    );
  }
}
