import 'dart:convert';

import 'package:health/health.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'phone_api.dart';

/// One night (a Health Connect sleep session) with minutes per stage.
class Night {
  Night(this.id, this.start, this.end, this.stages, this.segments, this.source, {this.asleep});

  final String id;
  final DateTime start;
  final DateTime end;
  final Map<String, int> stages; // deep, light, rem, awake, asleep (no stage given), out_of_bed, unknown
  final List<Map<String, dynamic>> segments;
  final String source;
  final int? asleep; // minutes asleep, from the seconds, when read from Health Connect; the row's 'minutes' otherwise

  int get inBedMin => end.difference(start).inMinutes;

  /// Time asleep: the stages that are sleep, or the whole session when Samsung Health wrote no stages.
  int get asleepMin {
    if (asleep != null) return asleep!;
    final sleep = ['deep', 'light', 'rem', 'asleep'].fold<int>(0, (t, k) => t + (stages[k] ?? 0));
    return sleep > 0 ? sleep : inBedMin - (stages['awake'] ?? 0);
  }

  bool get hasStages => ['deep', 'light', 'rem'].any((k) => (stages[k] ?? 0) > 0);

  Map<String, dynamic> toRow() => {
        'id': id,
        'start_at': start.toUtc().toIso8601String(),
        'end_at': end.toUtc().toIso8601String(),
        'minutes': asleepMin,
        'stages': stages,
        'segments': segments,
        'source': source,
      };

  static Night fromRow(Map<String, dynamic> r) => Night(
        r['id'] as String,
        DateTime.parse(r['start_at'] as String).toLocal(),
        DateTime.parse(r['end_at'] as String).toLocal(),
        Map<String, int>.from((r['stages'] as Map).map((k, v) => MapEntry(k as String, (v as num).toInt()))),
        List<Map<String, dynamic>>.from((r['segments'] as List).map((e) => Map<String, dynamic>.from(e as Map))),
        r['source'] as String? ?? '',
        asleep: (r['minutes'] as num?)?.toInt(),
      );
}

class SleepReader {
  static final health = Health();
  static final prefs = SharedPreferencesAsync();
  static bool _configured = false;

  static const stageNames = {
    HealthDataType.SLEEP_DEEP: 'deep',
    HealthDataType.SLEEP_LIGHT: 'light',
    HealthDataType.SLEEP_REM: 'rem',
    HealthDataType.SLEEP_AWAKE: 'awake',
    HealthDataType.SLEEP_AWAKE_IN_BED: 'awake',
    HealthDataType.SLEEP_ASLEEP: 'asleep',
    HealthDataType.SLEEP_OUT_OF_BED: 'out_of_bed',
    HealthDataType.SLEEP_UNKNOWN: 'unknown',
  };
  static final types = [HealthDataType.SLEEP_SESSION, ...stageNames.keys];

  static Future<void> _configure() async {
    if (_configured) return;
    await health.configure();
    _configured = true;
  }

  static Future<HealthConnectSdkStatus?> status() async {
    await _configure();
    return health.getHealthConnectSdkStatus();
  }

  static Future<bool> hasPermission() async {
    await _configure();
    return await health.hasPermissions([HealthDataType.SLEEP_SESSION]) ?? false;
  }

  /// Opens Health Connect's permission screen (sleep, read only), then asks for background reads.
  static Future<bool> requestPermission() async {
    await _configure();
    final ok = await health.requestAuthorization(types, permissions: types.map((_) => HealthDataAccess.READ).toList());
    if (ok && await health.isHealthDataInBackgroundAvailable() && !await health.isHealthDataInBackgroundAuthorized()) {
      await health.requestHealthDataInBackgroundAuthorization();
    }
    return ok;
  }

  /// One night from its stage intervals `(stage, from, to)`. Stage lengths are added up in seconds and rounded to
  /// minutes once: Samsung Health writes 30-second stages, and rounding each one down lost about half an hour a
  /// night (most awake moments counted as 0).
  static Night night(String id, DateTime start, DateTime end, List<(String, DateTime, DateTime)> stages, String source) {
    final secs = <String, int>{};
    for (final (name, from, to) in stages) {
      secs[name] = (secs[name] ?? 0) + to.difference(from).inSeconds;
    }
    final segments = <Map<String, dynamic>>[
      for (final (name, from, to) in stages)
        {'stage': name, 'start': from.toUtc().toIso8601String(), 'end': to.toUtc().toIso8601String()}
    ]..sort((a, b) => (a['start'] as String).compareTo(b['start'] as String));
    final asleep = (['deep', 'light', 'rem', 'asleep'].fold<int>(0, (t, k) => t + (secs[k] ?? 0)) / 60).round();
    return Night(id, start, end, secs.map((k, v) => MapEntry(k, (v / 60).round())), segments, source,
        asleep: asleep > 0 ? asleep : null);
  }

  /// Sleep sessions that ended in the last [days] days, newest first.
  static Future<List<Night>> read({int days = 3}) async {
    await _configure();
    final now = DateTime.now();
    final points = await health.getHealthDataFromTypes(
        types: types, startTime: now.subtract(Duration(days: days)), endTime: now);
    final sessions = points.where((p) => p.type == HealthDataType.SLEEP_SESSION).toList();
    final stagePoints = points.where((p) => p.type != HealthDataType.SLEEP_SESSION).toList()
      ..sort((a, b) => a.dateFrom.compareTo(b.dateFrom));
    (String, DateTime, DateTime) stage(HealthDataPoint p) => (stageNames[p.type]!, p.dateFrom, p.dateTo);
    final nights = <Night>[
      for (final s in sessions)
        night(s.uuid, s.dateFrom, s.dateTo, [
          for (final p in stagePoints)
            if (!p.dateFrom.isBefore(s.dateFrom) && !p.dateTo.isAfter(s.dateTo)) stage(p)
        ], s.sourceName),
    ];
    // Samsung Health can also write a stages-only night with no session around it.
    if (sessions.isEmpty && stagePoints.isNotEmpty) {
      final first = stagePoints.first, last = stagePoints.last;
      nights.add(night('stages-${first.uuid}', first.dateFrom, last.dateTo, [for (final p in stagePoints) stage(p)],
          first.sourceName));
    }
    nights.sort((a, b) => b.end.compareTo(a.end));
    return nights;
  }

  /// Last night: the newest session that ended in the last 20 hours.
  static Night? lastNight(List<Night> nights) {
    final cutoff = DateTime.now().subtract(const Duration(hours: 20));
    for (final n in nights) {
      if (n.end.isAfter(cutoff)) return n;
    }
    return null;
  }

  /// Read and upload new nights to Freddy. Returns how many rows Supabase took.
  static Future<int> upload(List<Night> nights) async {
    if (nights.isEmpty) return 0;
    final n = await PhoneApi.sleep(nights.map((x) => x.toRow()).toList());
    await prefs.setString('sleep_uploaded_at', DateTime.now().toIso8601String());
    await prefs.setString('sleep_cache', jsonEncode(nights.map((x) => x.toRow()).toList()));
    return n;
  }

  static Future<List<Night>> cached() async {
    final s = await prefs.getString('sleep_cache');
    if (s == null) return [];
    return (jsonDecode(s) as List).map((r) => Night.fromRow(Map<String, dynamic>.from(r as Map))).toList();
  }

  /// From the hourly sync: at most every 30 minutes, and only with permission.
  static Future<void> uploadIfDue({bool background = false}) async {
    final last = await prefs.getString('sleep_uploaded_at');
    if (last != null && DateTime.now().difference(DateTime.parse(last)) < const Duration(minutes: 30)) return;
    if (!await hasPermission()) return;
    if (background && !await health.isHealthDataInBackgroundAuthorized()) return;
    await upload(await read());
  }
}
