import 'dart:convert';
import 'dart:math';

import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

import 'config.dart';

/// Calls that work without the signed-in session, so the alarm check and the hourly sync can run in the
/// background. Each one carries this phone's random key, which the signed-in app registered once.
class PhoneApi {
  static final prefs = SharedPreferencesAsync();

  static Future<String?> key() => prefs.getString('phone_key');

  static String newKey() {
    final r = Random.secure();
    return base64Url.encode(List<int>.generate(32, (_) => r.nextInt(256))).replaceAll('=', '');
  }

  static Future<dynamic> _rpc(String fn, Map<String, dynamic> args) async {
    final k = await key();
    if (k == null) throw StateError('phone not linked');
    final r = await http
        .post(Uri.parse('$supabaseUrl/rest/v1/rpc/$fn'),
            headers: {'apikey': supabasePublishableKey, 'Content-Type': 'application/json'},
            body: jsonEncode({'p_key': k, ...args}))
        .timeout(const Duration(seconds: 8));
    if (r.statusCode >= 300) throw http.ClientException('$fn: ${r.statusCode} ${r.body}');
    return r.body.isEmpty ? null : jsonDecode(r.body);
  }

  /// Alarm settings, today's PC alarm state and pending reminders. Also tells the PC the app is alive.
  static Future<Map<String, dynamic>> state(DateTime day, {Map<String, dynamic>? info}) async =>
      Map<String, dynamic>.from(await _rpc('phone_state', {'p_date': ymd(day), 'p_info': info}) as Map);

  /// The phone's backup alarm rang, or you stopped or snoozed it (which also stops or snoozes the PC alarm).
  static Future<void> alarm(String date, String event) => _rpc('phone_alarm', {'p_date': date, 'p_event': event});

  static Future<int> sleep(List<Map<String, dynamic>> sessions) async =>
      (await _rpc('phone_sleep', {'p_sessions': sessions}) as num).toInt();

  static Future<void> reminder(String id, String status) =>
      _rpc('phone_reminder', {'p_id': id, 'p_status': status});
}
