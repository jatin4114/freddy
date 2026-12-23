import 'dart:async';

import 'package:alarm/alarm.dart';
import 'package:intl/intl.dart';
import 'package:material_ui/material_ui.dart';

import '../config.dart';
import '../main.dart';
import '../phone_api.dart';
import '../planner.dart';
import '../theme.dart';

/// Full-screen ring: big Stop and Snooze. Stop here also stops the PC alarm; Snooze also snoozes it.
class RingScreen extends StatefulWidget {
  const RingScreen({super.key, required this.alarm});

  final AlarmSettings alarm;

  /// Alarms this screen already reported, so the app does not report them twice.
  static final handled = <int>{};
  static final _open = <int, BuildContext>{};

  static void closeIfOpen(int id) {
    final ctx = _open.remove(id);
    if (ctx != null && ctx.mounted) Navigator.of(ctx).pop();
  }

  @override
  State<RingScreen> createState() => _RingScreenState();
}

class _RingScreenState extends State<RingScreen> {
  late final _p = payloadOf(widget.alarm);
  bool get _test => _p.test == true || widget.alarm.id == testAlarmId;

  @override
  void initState() {
    super.initState();
    RingScreen._open[widget.alarm.id] = context;
  }

  @override
  void dispose() {
    RingScreen._open.remove(widget.alarm.id);
    super.dispose();
  }

  Future<void> _stop() async {
    RingScreen.handled.add(widget.alarm.id);
    await Alarm.stop(widget.alarm.id);
    if (!_test) {
      unawaited(PhoneApi.alarm(_p.date, 'stopped').catchError((_) {}));
      unawaited(Planner.sync());
    }
    if (mounted) Navigator.of(context).pop();
  }

  Future<void> _snooze() async {
    RingScreen.handled.add(widget.alarm.id);
    final min = widget.alarm.androidSnoozeDuration?.inMinutes ?? 10;
    await Alarm.stop(widget.alarm.id);
    await Alarm.set(
        alarmSettings: widget.alarm.copyWith(dateTime: DateTime.now().add(Duration(minutes: min))));
    if (!_test) unawaited(PhoneApi.alarm(_p.date, 'snoozed').catchError((_) {}));
    if (mounted) Navigator.of(context).pop();
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final min = widget.alarm.androidSnoozeDuration?.inMinutes ?? 10;
    return PopScope(
      canPop: false,
      child: Scaffold(
        backgroundColor: Palette.dark.bg,
        body: Container(
          decoration: const BoxDecoration(
            gradient: RadialGradient(
              center: Alignment(0, -0.35),
              radius: 0.9,
              colors: [Color(0x55F0A63C), Color(0x000E1116)],
            ),
          ),
          child: SafeArea(
          child: Padding(
            padding: const EdgeInsets.all(28),
            child: Column(children: [
              const Spacer(),
              Icon(Icons.alarm, size: 40, color: Palette.dark.accent),
              const SizedBox(height: 8),
              Text(DateFormat.Hm().format(DateTime.now()),
                  style: t.displayLarge?.copyWith(fontSize: 92, fontWeight: FontWeight.w700, color: Palette.dark.ink)),
              const SizedBox(height: 12),
              Text(_test ? 'Test alarm' : 'Wake up!', style: t.headlineMedium),
              const SizedBox(height: 8),
              Text(_test ? 'This is how the backup alarm sounds.' : 'Your PC alarm went unanswered.',
                  style: t.bodyLarge, textAlign: TextAlign.center),
              const Spacer(),
              SizedBox(
                width: double.infinity,
                height: 72,
                child: FilledButton(
                    style: FilledButton.styleFrom(
                        backgroundColor: Palette.dark.accent,
                        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18))),
                    onPressed: _stop,
                    child: Text('Stop',
                        style: t.headlineSmall?.copyWith(color: Palette.dark.accentInk, fontWeight: FontWeight.w700))),
              ),
              const SizedBox(height: 16),
              SizedBox(
                width: double.infinity,
                height: 56,
                child: OutlinedButton(
                    style: OutlinedButton.styleFrom(
                        foregroundColor: Palette.dark.ink,
                        side: BorderSide(color: Palette.dark.line),
                        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18))),
                    onPressed: _snooze,
                    child: Text('Snooze $min min', style: const TextStyle(fontSize: 17))),
              ),
              const SizedBox(height: 24),
            ]),
          ),
        ),
        ),
      ),
    );
  }
}
