import 'package:flutter_test/flutter_test.dart';
import 'package:freddy_phone/sleep.dart';

void main() {
  final t0 = DateTime.utc(2026, 12, 15, 18);
  DateTime at(int secs) => t0.add(Duration(seconds: secs));

  test('30-second stages are added in seconds, then rounded once', () {
    // Three 30 s awake moments around 61 min of light sleep.
    final n = SleepReader.night('n1', at(0), at(3750), [
      ('awake', at(0), at(30)),
      ('light', at(30), at(1830)),
      ('awake', at(1830), at(1860)),
      ('light', at(1860), at(3690)),
      ('awake', at(3690), at(3720)),
    ], 'test');
    expect(n.stages['awake'], 2);        // 90 s = 1.5 min rounds up; the old per-stage rounding gave 0
    expect(n.stages['light'], 61);
    expect(n.asleepMin, 61);
    expect(n.toRow()['minutes'], 61);
    expect([for (final s in n.segments) s['stage']], ['awake', 'light', 'awake', 'light', 'awake']);
  });

  test('many short sleep stages do not lose minutes', () {
    // 120 stages of 30 s each = 60 min of deep sleep; rounding each down would have given 0.
    final n = SleepReader.night('n2', at(0), at(3600), [
      for (var i = 0; i < 120; i++) ('deep', at(i * 30), at(i * 30 + 30)),
    ], 'test');
    expect(n.stages['deep'], 60);
    expect(n.asleepMin, 60);
  });

  test('a night with no stages counts the whole session', () {
    final n = SleepReader.night('n3', at(0), at(7 * 3600), const [], 'test');
    expect(n.hasStages, isFalse);
    expect(n.asleepMin, 7 * 60);
  });

  test('a saved row shows its stored minutes', () {
    final row = SleepReader.night('n4', at(0), at(3750), [('light', at(0), at(3660))], 'test').toRow()
      ..['minutes'] = 430;
    expect(Night.fromRow(row).asleepMin, 430);
  });
}
