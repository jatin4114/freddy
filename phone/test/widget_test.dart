import 'package:flutter_test/flutter_test.dart';
import 'package:freddy_phone/planner.dart';

Map<String, dynamic> state(
        {bool enabled = true, String time = '08:00', List<String>? days, Map<String, dynamic>? event, String? skip}) =>
    {
      'settings': {
        'enabled': enabled,
        'alarm_time': time,
        'days': days ?? ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'],
        'backup_after_min': 3,
        'snooze_min': 10,
        'skip_date': skip,
      },
      'event': event,
    };

void main() {
  // Monday 15 Dec 2026, 07:00
  final now = DateTime(2026, 12, 15, 7);

  test('rings 3 min after the PC alarm, today and tomorrow', () {
    final (rings, keep) = Planner.plan(state(), now);
    expect(rings.map((r) => r.$2), [DateTime(2026, 12, 15, 8, 3), DateTime(2026, 12, 16, 8, 3)]);
    expect(keep, isEmpty);
  });

  test('alarm off: nothing', () {
    expect(Planner.plan(state(enabled: false), now).$1, isEmpty);
  });

  test('only the chosen days', () {
    final (rings, _) = Planner.plan(state(days: ['wed']), now);
    expect(rings.map((r) => r.$2), [DateTime(2026, 12, 16, 8, 3)]);
  });

  test('PC alarm stopped today: skip today', () {
    final (rings, _) = Planner.plan(
        state(event: {'alarm_date': '2026-12-15', 'state': 'stopped'}), DateTime(2026, 12, 15, 8, 1));
    expect(rings.first.$2, DateTime(2026, 12, 16, 8, 3));
  });

  test('PC alarm snoozed: phone backup moves after the snooze', () {
    final until = DateTime(2026, 12, 15, 8, 11).toUtc().toIso8601String();
    final (rings, _) = Planner.plan(
        state(event: {'alarm_date': '2026-12-15', 'state': 'snoozed', 'snooze_until': until}),
        DateTime(2026, 12, 15, 8, 2));
    expect(rings.first.$2, DateTime(2026, 12, 15, 8, 14));
  });

  test('PC still ringing: phone rings', () {
    final (rings, _) = Planner.plan(
        state(event: {'alarm_date': '2026-12-15', 'state': 'ringing'}), DateTime(2026, 12, 15, 8, 2));
    expect(rings.first.$2, DateTime(2026, 12, 15, 8, 3));
  });

  test('phone already rang: leave its own snooze alone', () {
    final (_, keep) = Planner.plan(
        state(event: {'alarm_date': '2026-12-15', 'state': 'snoozed', 'phone_rang_at': '2026-12-15T02:33:00Z'}),
        DateTime(2026, 12, 15, 8, 5));
    expect(keep, {261215});
  });

  test('skipped alarm: no backup ring that day, the next alarm day instead', () {
    final (rings, _) = Planner.plan(state(skip: '2026-12-15'), now);
    expect(rings.map((r) => r.$2), [DateTime(2026, 12, 16, 8, 3), DateTime(2026, 12, 17, 8, 3)]);
  });

  test('skipping tomorrow keeps today', () {
    final (rings, _) = Planner.plan(state(skip: '2026-12-16'), now);
    expect(rings.map((r) => r.$2), [DateTime(2026, 12, 15, 8, 3), DateTime(2026, 12, 17, 8, 3)]);
  });

  test('skipping the only alarm day of the week leaves nothing for the days ahead', () {
    final (rings, _) = Planner.plan(state(days: ['wed'], skip: '2026-12-16'), now);
    expect(rings, isEmpty);
  });
}
