import 'package:flutter_test/flutter_test.dart';
import 'package:freddy_phone/pc_link.dart';
import 'package:freddy_phone/ui/sleep_mode.dart';

void main() {
  test('sleep settings fall back to the PC defaults', () {
    final s = PcState({
      'sleep': {
        'active': true,
        'since': '2026-12-15T20:30:00+00:00',
        'settings': {'sleep_lights': 'fade'},
      },
    }, DateTime.now());
    expect(s.sleeping, isTrue);
    expect(s.sleepSince, isNotNull);
    expect(s.sleepSettings['sleep_lights'], 'fade');
    expect(s.sleepSettings['sleep_camera_off'], isTrue);
    expect(s.sleepSettings['sleep_lights_fade_min'], 5);
  });

  test('no sleep block means sleep mode is off with defaults', () {
    final s = PcState(const {}, null);
    expect(s.sleeping, isFalse);
    expect(s.sleepSince, isNull);
    expect(s.sleepSettings, sleepDefaults);
  });

  test('summary says what sleep mode will do', () {
    expect(sleepSummary(sleepDefaults), 'Camera off · alarm speaker ready');
    expect(sleepSummary({...sleepDefaults, 'sleep_lights': 'fade', 'sleep_lights_fade_min': 10, 'sleep_mic_off': true}),
        'Camera off · alarm speaker ready · lights fade over 10 min · voice off');
  });
}
