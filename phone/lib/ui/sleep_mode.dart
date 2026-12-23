import 'package:intl/intl.dart';
import 'package:material_ui/material_ui.dart';

import '../pc_link.dart';
import '../theme.dart';
import 'glass.dart';
import 'kit.dart';

/// The one-touch Sleep button for Home. While sleep mode is on it turns into "I'm up".
class SleepModeCard extends StatefulWidget {
  const SleepModeCard({super.key, required this.pc, required this.openSettings});

  final PcState pc;
  /// Opens "Bedtime & sleep mode" (bedtime and what sleep mode does).
  final VoidCallback openSettings;

  @override
  State<SleepModeCard> createState() => _SleepModeCardState();
}

class _SleepModeCardState extends State<SleepModeCard> {
  String? _busy;                                    // 'sleep' or 'wakeup' while the PC works on it

  Future<void> _go(String kind) async {
    setState(() => _busy = kind);
    // The good-night routine can include the alarm check, so give the PC up to a minute.
    final r = await PcLink.run(kind, const {}, const Duration(seconds: 60));
    if (!mounted) return;
    setState(() => _busy = null);
    final pcAgrees = widget.pc.sleeping == (kind == 'sleep');
    if (r['ok'] == false && !pcAgrees) {
      toast(context, r['error'] as String? ?? 'That did not work.');
      return;
    }
    if (kind == 'sleep') {
      toast(context, r['already'] == true ? 'Sleep mode was already on.' : 'Sleep mode is on. Good night.');
      return;
    }
    final brief = (r['text'] as String?)?.trim();
    if (brief == null || brief.isEmpty) {
      toast(context, 'Good morning. Sleep mode is off.');
      return;
    }
    await showModalBottomSheet(
      context: context,
      showDragHandle: true,
      isScrollControlled: true,
      builder: (context) => SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(20, 0, 20, 20),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('Good morning', style: Theme.of(context).textTheme.titleLarge),
            const SizedBox(height: 10),
            Text(brief, style: TextStyle(color: Palette.of(context).ink2, height: 1.4)),
          ]),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final s = widget.pc;
    final on = s.sleeping;
    final since = s.sleepSince;
    final busy = _busy != null;

    final summary = on
        ? '${since == null ? 'Sleep mode is on.' : 'Sleeping since ${DateFormat.Hm().format(since)}.'}'
            ' Tap when you\'re up for the morning brief.'
        : [
            if (s.bedtime != null) 'Starts by itself at ${s.bedtime}.',
            sleepSummary(s.sleepSettings),
          ].join(' ');

    return Section(
      title: 'Sleep mode',
      icon: Icons.bedtime_outlined,
      trailing: Row(mainAxisSize: MainAxisSize.min, children: [
        if (on) const Pill('On', tone: Tone.info),
        TextButton.icon(
          style: TextButton.styleFrom(
            visualDensity: VisualDensity.compact,
            tapTargetSize: MaterialTapTargetSize.shrinkWrap,
            padding: const EdgeInsets.symmetric(horizontal: 8),
          ),
          onPressed: widget.openSettings,
          icon: const Icon(Icons.schedule, size: 16),
          label: Text(s.bedtime == null ? 'Bedtime' : 'Bedtime ${s.bedtime}'),
        ),
      ]),
      children: [
        GradientButton(
          height: 58,
          onPressed: !s.online || busy ? null : () => _go(on ? 'wakeup' : 'sleep'),
          icon: busy
              ? SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2.2, color: p.accentInk))
              : Icon(on ? Icons.wb_sunny_outlined : Icons.bedtime, size: 24),
          child: Text(
            _busy == 'sleep'
                ? 'Starting sleep mode…'
                : _busy == 'wakeup'
                    ? 'Waking up…'
                    : (on ? 'I\'m up' : 'Sleep now'),
            style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w700),
          ),
        ),
        const SizedBox(height: 10),
        Text(s.online ? summary : 'Works when the PC is online.', style: TextStyle(fontSize: 12.5, color: p.muted)),
      ],
    );
  }
}

/// One line on what sleep mode will do, e.g. "Camera off · speaker ready · lights fade over 5 min".
String sleepSummary(Map<String, dynamic> st) {
  final lights = switch (st['sleep_lights']) {
    'off' => 'lights off',
    'fade' => 'lights fade over ${st['sleep_lights_fade_min'] ?? 5} min',
    _ => null,
  };
  final parts = [
    if (st['sleep_camera_off'] == true) 'camera off',
    if (st['sleep_speaker_ready'] == true) 'alarm speaker ready',
    ?lights,
    if (st['sleep_mic_off'] == true) 'voice off',
  ];
  if (parts.isEmpty) return '';
  final line = parts.join(' · ');
  return line[0].toUpperCase() + line.substring(1);
}
