import 'dart:async';

import 'package:supabase_flutter/supabase_flutter.dart';

import 'settings_schema.dart';

/// Sleep mode settings as the PC ships them (the same as the good-night routine before sleep mode existed).
const sleepDefaults = <String, dynamic>{
  'sleep_say_goodnight': true,
  'sleep_notify_phone': true,
  'sleep_camera_off': true,
  'sleep_speaker_ready': true,
  'sleep_alarm_check': true,
  'sleep_lights': 'leave',
  'sleep_lights_fade_min': 5,
  'sleep_mic_off': false,
};

/// What the PC last told us about itself (the one `pc_state` row), plus when.
class PcState {
  PcState(this.state, this.updatedAt);

  final Map<String, dynamic> state;
  final DateTime? updatedAt;

  static final empty = PcState(const {}, null);

  /// The PC writes at least once a minute; older than 2 minutes means it is off or offline.
  bool get online => updatedAt != null && DateTime.now().difference(updatedAt!) < const Duration(minutes: 2);

  Map<String, dynamic> _map(String k) => Map<String, dynamic>.from(state[k] as Map? ?? const {});

  Map<String, dynamic> get alarm => _map('alarm');
  Map<String, dynamic> get speaker => _map('speaker');
  Map<String, dynamic>? get check => state['check'] == null ? null : _map('check');
  List<Map<String, dynamic>> get lights =>
      [for (final l in (state['lights'] as List? ?? const [])) Map<String, dynamic>.from(l as Map)];

  bool get present => state['present'] == true;
  /// The night quiet that sleep mode turns on (camera off, no greetings). Not Do not disturb: see [quietUntil].
  bool get quiet => state['quiet'] == true;
  bool get listening => state['listening'] == true;
  String? get status => state['status'] as String?;
  String? get bedtime => state['bedtime'] as String?;
  String? get brain => state['brain'] as String?;
  int? get deskMin => (state['desk_today_min'] as num?)?.toInt();
  DateTime? get lastSeen => DateTime.tryParse(state['last_seen'] as String? ?? '');

  /// Sleep mode: `{active, since, settings}`. It starts at bedtime, from chat "good night" or the Sleep button.
  Map<String, dynamic> get sleep => _map('sleep');
  bool get sleeping => sleep['active'] == true;
  DateTime? get sleepSince => DateTime.tryParse(sleep['since'] as String? ?? '')?.toLocal();
  Map<String, dynamic> get sleepSettings =>
      {...sleepDefaults, ...Map<String, dynamic>.from(sleep['settings'] as Map? ?? const {})};

  /// Every setting the PC lets the phone change, grouped like the dashboard, and their current values.
  List<SettingGroup> get settingsSchema => parseSchema(state['settings_schema']);
  Map<String, dynamic> get settings => Map<String, dynamic>.from(state['settings'] as Map? ?? const {});

  /// The date ("YYYY-MM-DD") whose alarm is skipped, or null.
  String? get skip => state['skip'] as String?;

  /// Do not disturb until then (greetings and nudges off; the alarm still rings), or null.
  DateTime? get quietUntil {
    final q = DateTime.tryParse(state['quiet_until'] as String? ?? '')?.toLocal();
    return q != null && q.isAfter(DateTime.now()) ? q : null;
  }

  String? get weather => state['weather'] as String?;
  String? get place => (state['place'] as String?)?.replaceAll(' (from Windows location)', '');
}

/// Refreshes the sign-in first if it has expired (it does after an hour in the background), so a realtime
/// subscription is not refused with "InvalidJWTToken".
Future<void> ensureFreshSession() async {
  final auth = Supabase.instance.client.auth;
  final s = auth.currentSession;
  if (s != null && s.isExpired) {
    try {
      await auth.refreshSession();
    } catch (_) {}
  }
}

/// A realtime stream that heals itself: it waits for a fresh sign-in before subscribing, subscribes again
/// 3 s after an error, and again whenever the sign-in token is refreshed.
Stream<T> liveStream<T>(Stream<T> Function() open) {
  late final StreamController<T> out;
  StreamSubscription<T>? sub;
  StreamSubscription<AuthState>? auth;
  Timer? retry;
  var closed = false, generation = 0;

  Future<void> connect() async {
    final mine = ++generation;                     // a newer connect() wins if two overlap
    retry?.cancel();
    final old = sub;
    sub = null;
    await old?.cancel();
    await ensureFreshSession();
    if (closed || mine != generation) return;
    sub = open().listen(out.add, onError: (_) {
      retry?.cancel();
      if (!closed) retry = Timer(const Duration(seconds: 3), connect);
    });
  }

  out = StreamController<T>(
    onListen: () {
      connect();
      auth = Supabase.instance.client.auth.onAuthStateChange.listen((e) {
        if (e.event == AuthChangeEvent.tokenRefreshed || e.event == AuthChangeEvent.signedIn) connect();
      });
    },
    onCancel: () async {
      closed = true;
      retry?.cancel();
      await auth?.cancel();
      await sub?.cancel();
    },
  );
  return out.stream;
}

/// The live link to Freddy on the PC, over the Supabase realtime websocket:
/// the PC's state streams in, and commands go out and come back with a result in about a second.
class PcLink {
  static SupabaseClient get _db => Supabase.instance.client;

  static Stream<PcState> state() =>
      liveStream(() => _db.from('pc_state').stream(primaryKey: ['id']).eq('id', 1)).map((rows) {
        if (rows.isEmpty) return PcState.empty;
        final r = rows.first;
        return PcState(Map<String, dynamic>.from(r['state'] as Map? ?? const {}),
            DateTime.tryParse(r['updated_at'] as String? ?? '')?.toLocal());
      });

  /// Runs one of the dashboard's API paths on the PC (e.g. `lights/control`) and waits for its result.
  /// Never throws: a failure comes back as `{ok: false, error: ...}`.
  static Future<Map<String, dynamic>> run(String kind, [Map<String, dynamic> args = const {},
      Duration timeout = const Duration(seconds: 10)]) async {
    try {
      await ensureFreshSession();
      final row = await _db.from('commands').insert({'kind': kind, 'args': args}).select('id').single();
      final id = row['id'] as int;
      final done = await _db
          .from('commands')
          .stream(primaryKey: ['id'])
          .eq('id', id)
          .map((rows) => rows.isEmpty ? null : rows.first['result'])
          .firstWhere((r) => r != null)
          .timeout(timeout);
      final result = Map<String, dynamic>.from(done as Map);
      result['ok'] ??= true;
      return result;
    } on TimeoutException {
      return {'ok': false, 'error': 'The PC did not answer. Is it on?'};
    } catch (e) {
      return {'ok': false, 'error': '$e'};
    }
  }
}
