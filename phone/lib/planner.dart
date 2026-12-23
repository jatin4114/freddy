import 'dart:convert';
import 'dart:io';
import 'dart:ui';

import 'package:alarm/alarm.dart';
import 'package:android_alarm_manager_plus/android_alarm_manager_plus.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:flutter_timezone/flutter_timezone.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:timezone/data/latest.dart' as tzdata;
import 'package:timezone/timezone.dart' as tz;

import 'config.dart';
import 'phone_api.dart';
import 'sleep.dart';

/// Keeps the phone's backup alarm and reminder notifications in step with Freddy on the PC.
///
/// The phone sets its own alarm for the PC alarm time plus `backup_after_min`, so it rings even when the PC
/// is off or the network is down. [checkLead] before it, a check reads the PC alarm's state: if you already
/// stopped it there, the phone alarm is cancelled; if you snoozed it, the phone alarm moves along.
/// If the check cannot reach Supabase, the phone rings anyway.
class Planner {
  static final prefs = SharedPreferencesAsync();
  static final notifications = FlutterLocalNotificationsPlugin();
  static bool _ready = false;

  /// Set up the plugins this isolate needs. Safe to call more than once.
  static Future<void> init() async {
    if (_ready) return;
    tzdata.initializeTimeZones();
    try {
      final zone = await FlutterTimezone.getLocalTimezone();
      tz.setLocalLocation(tz.getLocation(zone.identifier));
    } catch (_) {
      tz.setLocalLocation(tz.getLocation('Asia/Kolkata'));
    }
    await Alarm.init();
    await notifications.initialize(
      settings: const InitializationSettings(android: AndroidInitializationSettings('@drawable/ic_stat_teddy')),
      onDidReceiveBackgroundNotificationResponse: onNotificationAction,
      onDidReceiveNotificationResponse: onNotificationAction,
    );
    _ready = true;
  }

  // ---- the sync --------------------------------------------------------------------------------------------

  /// Fetch settings, today's PC alarm and reminders; reschedule alarms and reminder notifications;
  /// upload new sleep. Falls back to the last saved state when offline.
  static Future<String> sync({bool background = false}) async {
    await init();
    final now = DateTime.now();
    Map<String, dynamic>? state;
    String result;
    try {
      state = await PhoneApi.state(now, info: {'app': 'freddy-phone', 'background': background});
      await prefs.setString('state', jsonEncode(state));
      await prefs.setString('synced_at', now.toIso8601String());
      result = 'synced';
    } catch (e) {
      final saved = await prefs.getString('state');
      if (saved != null) state = Map<String, dynamic>.from(jsonDecode(saved) as Map);
      result = 'offline: $e';
    }
    if (state != null) {
      await applyAlarms(state, now);
      await scheduleReminders(List<Map<String, dynamic>>.from(
          (state['reminders'] as List? ?? []).map((r) => Map<String, dynamic>.from(r as Map))));
    }
    try {
      await SleepReader.uploadIfDue(background: background);
    } catch (e) {
      debugPrint('sleep upload skipped: $e');
    }
    await prefs.setString('last_sync_result', '${now.toIso8601String()} $result');
    return result;
  }

  // ---- alarms ----------------------------------------------------------------------------------------------

  /// The phone backup rings the next two alarm days need: (date, ring time). Also the ids to leave alone:
  /// once the phone alarm has rung for a day, its own Stop and Snooze decide what happens. A day whose alarm
  /// was skipped (`settings.skip_date`) gets no ring.
  static (List<(DateTime, DateTime)>, Set<int>) plan(Map<String, dynamic> state, DateTime now) {
    final s = Map<String, dynamic>.from(state['settings'] as Map? ?? {});
    final ev = state['event'] == null ? null : Map<String, dynamic>.from(state['event'] as Map);
    final keep = <int>{};
    if (ev != null && ev['phone_rang_at'] != null && ev['phone_stopped_at'] == null) {
      keep.add(dayId(DateTime.parse(ev['alarm_date'] as String)));
    }
    if (s['enabled'] != true) return (<(DateTime, DateTime)>[], keep);
    final parts = (s['alarm_time'] as String? ?? '08:00').split(':');
    final backup = Duration(minutes: (s['backup_after_min'] as num? ?? 3).toInt());
    final on = List<String>.from(s['days'] as List? ?? days);
    // "Skip next alarm" on the PC or the phone: no backup ring that day either.
    final skip = s['skip_date'] as String?;
    final out = <(DateTime, DateTime)>[];
    for (var i = 0; i < 5 && out.length < 2; i++) {
      final day = DateTime(now.year, now.month, now.day + i);
      if (!on.contains(days[day.weekday - 1]) || ymd(day) == skip) continue;
      var ring = DateTime(day.year, day.month, day.day, int.parse(parts[0]), int.parse(parts[1])).add(backup);
      if (ev != null && ev['alarm_date'] == ymd(day)) {
        final pcDone = ev['state'] == 'stopped' || ev['state'] == 'timeout';
        if (pcDone || ev['phone_stopped_at'] != null) continue;     // you are up
        if (ev['state'] == 'snoozed' && ev['snooze_until'] != null) {
          final until = DateTime.parse(ev['snooze_until'] as String).toLocal().add(backup);
          if (until.isAfter(ring)) ring = until;
        }
      }
      out.add((day, ring));
    }
    return (out, keep);
  }

  static Future<void> applyAlarms(Map<String, dynamic> state, DateTime now) async {
    final (rings, keep) = plan(state, now);
    final want = {for (final (day, ring) in rings) dayId(day): (day, ring)};
    final snooze = ((state['settings'] as Map?)?['snooze_min'] as num? ?? 10).toInt();
    // The alarm plugin caches its list per isolate, so the background check may not see alarms the app set.
    // `planned` (id -> ring time) is our own record, read fresh in every isolate.
    final planned = Map<String, String>.from(jsonDecode(await prefs.getString('planned') ?? '{}') as Map);
    final have = {for (final a in await Alarm.getAlarms()) a.id: a.dateTime};
    final ids = {...have.keys, ...planned.keys.map(int.parse)}..remove(testAlarmId);
    final checks = Set<String>.from(await prefs.getStringList('checks') ?? <String>[]);

    for (final id in ids) {
      if (keep.contains(id)) continue;
      final current = have[id] ?? DateTime.tryParse(planned['$id'] ?? '');
      if (current == null || await Alarm.isRinging(id)) continue;
      final w = want[id];
      if (w == null) {
        // Not needed any more (stopped on the PC, alarm off, day removed).
        if (current.isAfter(now)) {
          await Alarm.stop(id);
          await AndroidAlarmManager.cancel(id + checkOffset);
          checks.remove('$id');
        }
        if (current.isBefore(now.subtract(const Duration(days: 1))) || current.isAfter(now)) planned.remove('$id');
      } else if (w.$2.isAfter(now) && current != w.$2 && current.isAfter(now)) {
        await _set(id, w.$1, w.$2, snooze);                      // time changed (new alarm time, PC snooze)
        await _check(id, w.$2, checks);
        planned['$id'] = w.$2.toIso8601String();
      }
    }
    for (final MapEntry(key: id, value: (day, ring)) in want.entries) {
      if (ids.contains(id) || keep.contains(id) || !ring.isAfter(now.add(const Duration(seconds: 5)))) continue;
      await _set(id, day, ring, snooze);
      await _check(id, ring, checks);
      planned['$id'] = ring.toIso8601String();
    }
    await prefs.setString('planned', jsonEncode(planned));
    await prefs.setStringList('checks', checks.toList());
    final next = want.values.where((w) => w.$2.isAfter(now)).map((w) => w.$2).toList()..sort();
    await prefs.setString('next_backup', next.isEmpty ? '' : next.first.toIso8601String());
  }

  static Future<void> _check(int id, DateTime ring, Set<String> checks) async {
    final at = ring.subtract(checkLead);
    if (!at.isAfter(DateTime.now())) return;
    await AndroidAlarmManager.oneShotAt(at, id + checkOffset, alarmCheck,
        alarmClock: true, allowWhileIdle: true, exact: true, wakeup: true, rescheduleOnReboot: true);
    checks.add('$id');
  }

  static Future<void> _set(int id, DateTime day, DateTime at, int snoozeMin) async {
    await Alarm.set(alarmSettings: await alarmSettings(id, at, ymd(day), snoozeMin: snoozeMin));
  }

  static Future<AlarmSettings> alarmSettings(int id, DateTime at, String date,
      {int snoozeMin = 10, bool test = false}) async {
    final custom = await prefs.getString('sound_path');
    final sound = custom != null && File(custom).existsSync() ? custom : 'assets/alarm.mp3';
    return AlarmSettings(
      id: id,
      dateTime: at,
      assetAudioPath: sound,
      loopAudio: true,
      vibrate: true,
      warningNotificationOnKill: false,
      androidFullScreenIntent: true,
      androidSnoozeDuration: Duration(minutes: snoozeMin),
      payload: jsonEncode({'date': date, 'test': test}),
      volumeSettings: VolumeSettings.fade(
          volume: 1.0, fadeDuration: const Duration(seconds: 15), volumeEnforced: true),
      notificationSettings: NotificationSettings(
        title: test ? 'Freddy: test alarm' : 'Freddy: WAKE UP',
        body: test ? 'This is how the backup alarm sounds.' : 'The PC alarm has been ringing for a while.',
        stopButton: 'Stop',
        androidSnoozeButton: 'Snooze $snoozeMin min',
        androidStopAlarmOnDismiss: false,
      ),
    );
  }

  // ---- reminders -------------------------------------------------------------------------------------------

  static int _notifId(String uuid) => (uuid.hashCode & 0x3fffffff) + 1000;

  static Future<void> scheduleReminders(List<Map<String, dynamic>> reminders) async {
    final old = await prefs.getStringList('reminder_notifs') ?? <String>[];
    for (final id in old) {
      await notifications.cancel(id: int.parse(id));
    }
    final now = DateTime.now();
    final ids = <String>[];
    const details = NotificationDetails(
      android: AndroidNotificationDetails('reminders', 'Reminders',
          channelDescription: "Freddy's reminders", importance: Importance.high, priority: Priority.high,
          actions: [AndroidNotificationAction('done', 'Done', cancelNotification: true)]),
    );
    for (final r in reminders.where((r) => r['status'] == 'pending').take(45)) {
      final due = DateTime.parse(r['due_at'] as String).toLocal();
      if (!due.isAfter(now)) continue;
      final id = _notifId(r['id'] as String);
      await notifications.zonedSchedule(
        id: id,
        scheduledDate: tz.TZDateTime.from(due, tz.local),
        notificationDetails: details,
        androidScheduleMode: AndroidScheduleMode.exactAllowWhileIdle,
        title: 'Freddy: reminder',
        body: r['text'] as String,
        payload: r['id'] as String,
      );
      ids.add('$id');
    }
    await prefs.setStringList('reminder_notifs', ids);
  }
}

// ---- background entry points (each runs in its own isolate) ------------------------------------------------

Future<void> _bgInit() async {
  WidgetsFlutterBinding.ensureInitialized();
  DartPluginRegistrant.ensureInitialized();
}

/// Runs [checkLead] before a backup alarm: cancels or moves it if the PC alarm was stopped or snoozed.
@pragma('vm:entry-point')
Future<void> alarmCheck(int checkId) async {
  await _bgInit();
  final result = await Planner.sync(background: true);
  await Planner.prefs.setString('last_check', '${DateTime.now().toIso8601String()} ${checkId - checkOffset} $result');
}

/// About once an hour: keeps tomorrow's alarm, reminders and sleep in step even if the app is never opened.
@pragma('vm:entry-point')
Future<void> periodicSync() async {
  await _bgInit();
  await Planner.sync(background: true);
}

/// "Done" on a reminder notification.
@pragma('vm:entry-point')
Future<void> onNotificationAction(NotificationResponse response) async {
  if (response.actionId != 'done' || response.payload == null) return;
  DartPluginRegistrant.ensureInitialized();
  try {
    await PhoneApi.reminder(response.payload!, 'done');
  } catch (e) {
    debugPrint('could not mark reminder done: $e');
  }
}
