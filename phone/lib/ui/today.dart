import 'dart:async';
import 'dart:convert';

import 'package:intl/intl.dart';
import 'package:material_ui/material_ui.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

import '../pc_link.dart';
import '../planner.dart';
import '../sleep.dart';
import '../theme.dart';
import 'kit.dart';
import 'freddy_settings.dart';

const stageColors = {
  'deep': Color(0xFF4C5FD5),
  'light': Color(0xFF6AA8FF),
  'rem': Color(0xFF2EC4D6),
  'awake': Color(0xFFF0A63C),
};

String hm(int min) => min >= 60 ? '${min ~/ 60} h ${(min % 60).toString().padLeft(2, '0')}' : '$min min';

/// The wake-up alarm (shared with the PC), last night's sleep from the watch, and recent nights.
class TodayTab extends StatefulWidget {
  const TodayTab({super.key, required this.pc});

  final ValueNotifier<PcState> pc;

  @override
  State<TodayTab> createState() => _TodayTabState();
}

class _TodayTabState extends State<TodayTab> with WidgetsBindingObserver {
  final _db = Supabase.instance.client;
  Map<String, dynamic>? _settings;
  String? _nextBackup, _lastSync;
  List<Night> _nights = [];
  String _sleepNote = '';
  bool _reading = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _refresh();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) _refresh();
  }

  Future<void> _refresh() async {
    final result = await Planner.sync();
    final p = Planner.prefs;
    final state = await p.getString('state');
    _settings = state == null ? null : Map<String, dynamic>.from((jsonDecode(state) as Map)['settings'] as Map);
    _nextBackup = await p.getString('next_backup');
    _lastSync = result;
    if (mounted) setState(() {});
    await _readSleep();
  }

  Future<void> _readSleep() async {
    if (mounted) setState(() => _reading = true);
    try {
      if (!await SleepReader.hasPermission()) {
        _nights = await SleepReader.cached();
        _sleepNote = 'Allow sleep access in phone settings (top right) to read your watch\'s sleep.';
      } else {
        _nights = await SleepReader.read(days: 7);
        if (_nights.isEmpty) {
          _sleepNote = 'No sleep in Health Connect yet. Samsung Health shares it after the watch syncs: '
              'open Samsung Health, then pull to refresh here.';
        } else {
          final n = await SleepReader.upload(_nights);
          _sleepNote = 'Sent to Freddy · $n night${n == 1 ? '' : 's'}';
        }
      }
    } catch (e) {
      _sleepNote = 'Could not read sleep: $e';
    }
    if (mounted) setState(() => _reading = false);
  }

  Future<void> _saveSettings(Map<String, dynamic> change) async {
    try {
      await _db.from('alarm_settings').update({...change, 'updated_by': 'phone'}).eq('id', 1);
      if (mounted) toast(context, 'Saved. Freddy on the PC has it within a second.');
    } catch (e) {
      if (mounted) toast(context, 'Could not save: $e');
    }
    await _refresh();
  }

  Future<void> _pickTime() async {
    final parts = (_settings?['alarm_time'] as String? ?? '08:00').split(':');
    final t = await showTimePicker(
        context: context,
        helpText: 'Wake-up time',
        initialTime: TimeOfDay(hour: int.parse(parts[0]), minute: int.parse(parts[1])));
    if (t == null) return;
    await _saveSettings({
      'alarm_time': '${t.hour.toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')}',
      'enabled': true
    });
  }

  @override
  Widget build(BuildContext context) {
    return RefreshIndicator(
      onRefresh: _refresh,
      child: ListView(padding: const EdgeInsets.fromLTRB(12, 4, 12, 24), children: [
        _wakeCard(),
        // Bedtime and what sleep mode does: the PC's "night" settings group, the same as on the dashboard.
        LiveSettingsGroup(pc: widget.pc, groupId: 'night'),
        _sleepCard(),
        if (_nights.length > 1) _recentCard(),
      ]),
    );
  }

  Widget _wakeCard() {
    final p = Palette.of(context);
    final s = _settings;
    final on = s?['enabled'] == true;
    final next = _nextBackup == null || _nextBackup!.isEmpty ? null : DateTime.parse(_nextBackup!);
    final backup = (s?['backup_after_min'] as num?)?.toInt() ?? 3;
    return Section(
      title: 'Wake-up',
      icon: Icons.wb_twilight,
      trailing: s == null ? null : Switch(value: on, onChanged: (v) => _saveSettings({'enabled': v})),
      children: [
        InkWell(
          onTap: s == null ? null : _pickTime,
          borderRadius: BorderRadius.circular(8),
          child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
            Text(s?['alarm_time'] as String? ?? '--:--',
                style: TextStyle(
                    fontSize: 52, height: 1, fontWeight: FontWeight.w700, color: on ? p.ink : p.muted,
                    fontFeatures: const [FontFeature.tabularFigures()])),
            const SizedBox(width: 8),
            Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Icon(Icons.edit_outlined, size: 18, color: p.muted),
            ),
          ]),
        ),
        const SizedBox(height: 10),
        Text(
          s == null
              ? 'Not synced yet. Pull down to sync.'
              : on
                  ? 'The PC plays your playlist. If it is not stopped within $backup min, this phone rings.'
                  : 'The alarm is off.',
          style: TextStyle(color: p.ink2),
        ),
        const SizedBox(height: 12),
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
          decoration: BoxDecoration(color: p.panel2, borderRadius: BorderRadius.circular(10), border: Border.all(color: p.line)),
          child: Row(children: [
            Icon(Icons.phone_android, size: 18, color: next == null ? p.muted : p.good),
            const SizedBox(width: 10),
            Expanded(
              child: Text(
                next == null ? 'No phone backup scheduled' : 'Phone backup · ${DateFormat('EEE HH:mm').format(next)}',
                style: const TextStyle(fontWeight: FontWeight.w600),
              ),
            ),
            Text(_lastSync == null ? 'syncing…' : _lastSync!, style: TextStyle(fontSize: 12, color: p.muted)),
          ]),
        ),
      ],
    );
  }

  Widget _sleepCard() {
    final p = Palette.of(context);
    final n = SleepReader.lastNight(_nights);
    return Section(
      title: 'Last night',
      icon: Icons.bedtime_outlined,
      trailing: SizedBox(
        width: 32,
        height: 32,
        child: _reading
            ? const Padding(padding: EdgeInsets.all(8), child: CircularProgressIndicator(strokeWidth: 2))
            : IconButton(
                padding: EdgeInsets.zero,
                iconSize: 20,
                onPressed: _readSleep,
                icon: Icon(Icons.refresh, color: p.muted),
              ),
      ),
      children: [
        if (n == null)
          Text('No sleep from last night yet. The watch usually syncs it mid-morning.', style: TextStyle(color: p.ink2))
        else ...[
          Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
            Text(hm(n.asleepMin), style: const TextStyle(fontSize: 40, height: 1, fontWeight: FontWeight.w700)),
            const SizedBox(width: 10),
            Padding(
              padding: const EdgeInsets.only(bottom: 4),
              child: Text('asleep', style: TextStyle(color: p.muted)),
            ),
          ]),
          const SizedBox(height: 6),
          Text('${DateFormat('EEE HH:mm').format(n.start)} → ${DateFormat('HH:mm').format(n.end)} · ${hm(n.inBedMin)} in bed',
              style: TextStyle(color: p.ink2)),
          const SizedBox(height: 14),
          if (n.hasStages) ...[
            ClipRRect(
              borderRadius: BorderRadius.circular(6),
              child: SizedBox(
                height: 12,
                child: Row(children: [
                  for (final k in ['deep', 'light', 'rem', 'awake'])
                    if ((n.stages[k] ?? 0) > 0) Expanded(flex: n.stages[k]!, child: Container(color: stageColors[k])),
                ]),
              ),
            ),
            const SizedBox(height: 12),
            Row(children: [
              for (final k in ['deep', 'light', 'rem', 'awake'])
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Row(children: [
                      Container(
                          width: 8, height: 8, decoration: BoxDecoration(color: stageColors[k], shape: BoxShape.circle)),
                      const SizedBox(width: 5),
                      Text(k == 'rem' ? 'REM' : k[0].toUpperCase() + k.substring(1),
                          style: TextStyle(fontSize: 12, color: p.muted)),
                    ]),
                    const SizedBox(height: 3),
                    Text(hm(n.stages[k] ?? 0), style: const TextStyle(fontWeight: FontWeight.w600)),
                  ]),
                ),
            ]),
          ] else
            Text('Samsung Health shared only the total, no stages.', style: TextStyle(color: p.muted)),
        ],
        const SizedBox(height: 12),
        Text(_sleepNote, style: TextStyle(fontSize: 12, color: p.muted)),
      ],
    );
  }

  Widget _recentCard() {
    final p = Palette.of(context);
    final nights = [..._nights]..sort((a, b) => b.end.compareTo(a.end));
    final most = nights.map((n) => n.asleepMin).fold<int>(1, (a, b) => a > b ? a : b);
    return Section(title: 'Recent nights', icon: Icons.insights_outlined, children: [
      for (final n in nights.take(7))
        Padding(
          padding: const EdgeInsets.symmetric(vertical: 5),
          child: Row(children: [
            SizedBox(
                width: 44, child: Text(DateFormat('EEE').format(n.end), style: TextStyle(color: p.ink2, fontSize: 13))),
            Expanded(
              child: LayoutBuilder(
                builder: (context, c) => Align(
                  alignment: Alignment.centerLeft,
                  child: Container(
                    height: 10,
                    width: c.maxWidth * n.asleepMin / most,
                    decoration: BoxDecoration(
                      borderRadius: BorderRadius.circular(5),
                      color: n.asleepMin >= 420 ? p.good : n.asleepMin >= 330 ? p.accent : p.bad,
                    ),
                  ),
                ),
              ),
            ),
            SizedBox(
                width: 64,
                child: Text(hm(n.asleepMin),
                    textAlign: TextAlign.right, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600))),
          ]),
        ),
      const SizedBox(height: 6),
      Text('Green is 7 h or more, amber 5.5 to 7 h, red under 5.5 h.', style: TextStyle(fontSize: 12, color: p.muted)),
    ]);
  }
}
