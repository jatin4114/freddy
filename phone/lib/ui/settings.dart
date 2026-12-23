import 'dart:io';

import 'package:alarm/alarm.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:health/health.dart';
import 'package:material_ui/material_ui.dart';
import 'package:path_provider/path_provider.dart';
import 'package:permission_handler/permission_handler.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

import '../config.dart';
import '../pc_link.dart';
import '../planner.dart';
import '../sleep.dart';
import '../theme.dart';
import 'freddy_settings.dart';
import 'kit.dart';

/// Phone-only settings: the backup alarm's sound and test, and the one-time Android setup.
class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key, required this.pc});

  /// The live PC state, for Freddy's own settings (drawn from the PC's list).
  final ValueNotifier<PcState> pc;

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> with WidgetsBindingObserver {
  final Map<String, bool?> _setup = {};
  String? _sound;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _load();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) _load();         // back from an Android settings screen
  }

  Future<void> _load() async {
    _sound = await Planner.prefs.getString('sound_name');
    await _checkSetup();
    if (mounted) setState(() {});
  }

  AndroidFlutterLocalNotificationsPlugin? get _android =>
      Planner.notifications.resolvePlatformSpecificImplementation<AndroidFlutterLocalNotificationsPlugin>();

  Future<void> _checkSetup() async {
    _setup['notifications'] = await _android?.areNotificationsEnabled();
    _setup['exact'] = await _android?.canScheduleExactNotifications();
    _setup['battery'] = await Permission.ignoreBatteryOptimizations.isGranted;
    try {
      _setup['sleep'] = await SleepReader.hasPermission();
      _setup['sleep_bg'] = await SleepReader.health.isHealthDataInBackgroundAvailable()
          ? await SleepReader.health.isHealthDataInBackgroundAuthorized()
          : null;
    } catch (_) {
      _setup['sleep'] = false;
    }
  }

  Future<void> _fix(String what) async {
    switch (what) {
      case 'notifications':
        await _android?.requestNotificationsPermission();
      case 'exact':
        await _android?.requestExactAlarmsPermission();
      case 'fullscreen':
        await _android?.requestFullScreenIntentPermission();
      case 'battery':
        await Permission.ignoreBatteryOptimizations.request();
      case 'sleep':
        if (await SleepReader.status() == HealthConnectSdkStatus.sdkUnavailable) {
          if (mounted) toast(context, 'Health Connect is not available on this phone.');
          return;
        }
        await SleepReader.requestPermission();
    }
    await _load();
  }

  Future<void> _testAlarm() async {
    final at = DateTime.now().add(const Duration(seconds: 10));
    await Alarm.set(alarmSettings: await Planner.alarmSettings(testAlarmId, at, ymd(at), test: true));
    if (mounted) toast(context, 'Test alarm rings in 10 seconds. Lock the phone to see the full-screen alarm.');
  }

  Future<void> _pickSound() async {
    final picked = await FilePicker.pickFile(type: FileType.audio);
    if (picked == null) return;
    // Keep a copy inside the app, so the alarm still plays if the original file moves.
    final dir = await getApplicationSupportDirectory();
    final ext = picked.extension == null ? '' : '.${picked.extension}';
    final copy = File('${dir.path}/alarm-sound$ext');
    await copy.writeAsBytes(await picked.xFile.readAsBytes());
    await Planner.prefs.setString('sound_path', copy.path);
    await Planner.prefs.setString('sound_name', picked.name);
    await _resetAlarms();
  }

  Future<void> _defaultSound() async {
    await Planner.prefs.remove('sound_path');
    await Planner.prefs.remove('sound_name');
    await _resetAlarms();
  }

  /// Re-set the scheduled backup alarms so they use the new sound.
  Future<void> _resetAlarms() async {
    for (final a in await Alarm.getAlarms()) {
      if (a.id != testAlarmId && a.dateTime.isAfter(DateTime.now()) && !await Alarm.isRinging(a.id)) {
        await Alarm.stop(a.id);
      }
    }
    await Planner.sync();
    await _load();
  }

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final email = Supabase.instance.client.auth.currentUser?.email;
    final done = _setup.entries.where((e) => e.key != 'sleep_bg' && e.value == true).length;

    Widget row(String key, IconData icon, String title, String why) {
      final ok = _setup[key];
      return ListTile(
        contentPadding: EdgeInsets.zero,
        leading: Icon(icon, color: p.ink2),
        title: Text(title),
        subtitle: Text(why),
        trailing: ok == true
            ? Icon(Icons.check_circle, color: p.good)
            : TextButton(onPressed: () => _fix(key), child: const Text('Allow')),
      );
    }

    return Scaffold(
      appBar: AppBar(title: const Text('Settings')),
      body: ListView(padding: const EdgeInsets.fromLTRB(12, 4, 12, 24), children: [
        const Section(title: 'Appearance', icon: Icons.palette_outlined, children: [ThemeChooser()]),
        SettingsGroupLinks(pc: widget.pc),
        Section(title: 'Backup alarm', icon: Icons.alarm, children: [
          Text('When the PC alarm is not stopped in time, this phone rings with this sound, even offline.',
              style: TextStyle(color: p.ink2)),
          const SizedBox(height: 12),
          Container(
            padding: const EdgeInsets.fromLTRB(12, 6, 4, 6),
            decoration: BoxDecoration(color: p.panel2, borderRadius: BorderRadius.circular(16), border: Border.all(color: p.line)),
            child: Row(children: [
              Icon(Icons.music_note_outlined, color: p.muted, size: 20),
              const SizedBox(width: 10),
              Expanded(child: Text(_sound ?? 'Default (upbeat bhangra)', maxLines: 1, overflow: TextOverflow.ellipsis)),
              if (_sound != null) TextButton(onPressed: _defaultSound, child: const Text('Default')),
              TextButton(onPressed: _pickSound, child: const Text('Change')),
            ]),
          ),
          const SizedBox(height: 10),
          OutlinedButton.icon(
              onPressed: _testAlarm, icon: const Icon(Icons.notifications_active_outlined, size: 20), label: const Text('Test the phone alarm')),
        ]),
        Section(
          title: 'Phone setup',
          icon: Icons.verified_user_outlined,
          trailing: Pill('$done of 4 done', tone: done >= 4 ? Tone.good : Tone.warn),
          children: [
            row('notifications', Icons.notifications_outlined, 'Notifications', 'Reminders and the alarm screen.'),
            row('exact', Icons.schedule, 'Alarms and reminders', 'Android needs this to ring on time.'),
            ListTile(
              contentPadding: EdgeInsets.zero,
              leading: Icon(Icons.fullscreen, color: p.ink2),
              title: const Text('Full-screen alarm'),
              subtitle: const Text('Lets the alarm show over the lock screen. Check that it is on.'),
              trailing: TextButton(onPressed: () => _fix('fullscreen'), child: const Text('Open')),
            ),
            row('battery', Icons.battery_charging_full, 'Battery: unrestricted', 'Stops Samsung from putting Freddy to sleep.'),
            row('sleep', Icons.bedtime_outlined, 'Sleep from Health Connect', 'Reads sleep that Samsung Health shares.'),
            if (_setup['sleep'] == true && _setup['sleep_bg'] == false)
              row('sleep', Icons.sync, 'Sleep in the background', 'Lets Freddy send sleep without opening the app.'),
          ],
        ),
        Section(title: 'Account', icon: Icons.person_outline, children: [
          Text(email == null ? 'Signed in.' : 'Signed in as $email', style: TextStyle(color: p.ink2)),
          const SizedBox(height: 4),
          Text('This phone talks to Freddy on your PC through your private Supabase project.',
              style: TextStyle(fontSize: 12.5, color: p.muted)),
        ]),
      ]),
    );
  }
}
