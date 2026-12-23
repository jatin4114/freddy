import 'package:flutter_test/flutter_test.dart';
import 'package:freddy_phone/pc_link.dart';
import 'package:freddy_phone/settings_schema.dart';
import 'package:freddy_phone/theme.dart';
import 'package:freddy_phone/ui/freddy_settings.dart';
import 'package:material_ui/material_ui.dart';

/// A slice of the PC's settings_schema (freddy/settings_schema.py), one field of every type.
final schema = [
  {
    'id': 'night', 'page': 'night', 'title': 'Bedtime & sleep mode', 'icon': 'moon',
    'fields': [
      {'key': 'bedtime', 'label': 'Bedtime', 'type': 'time', 'hint': 'Sleep mode starts by itself at this time.'},
      {'key': 'sleep_camera_off', 'label': 'Camera off', 'type': 'switch'},
      {
        'key': 'sleep_lights', 'label': 'Lights', 'type': 'select',
        'options': [
          {'value': 'leave', 'label': 'Leave as they are'},
          {'value': 'off', 'label': 'Turn off'},
          {'value': 'fade', 'label': 'Fade out, then off'},
        ],
      },
      {
        'key': 'sleep_lights_fade_min', 'label': 'Fade over', 'type': 'number', 'min': 1, 'max': 60, 'step': 1,
        'unit': 'min', 'show_if': {'sleep_lights': 'fade'},
      },
    ],
  },
  {
    'id': 'alarm', 'page': 'alarm', 'title': 'Alarm schedule', 'icon': 'alarm',
    'fields': [
      {'key': 'alarm_days', 'label': 'Days', 'type': 'days'},
      {'key': 'alarm_volume_speaker', 'label': 'On the speaker', 'type': 'pair', 'min': 0, 'max': 100, 'step': 1, 'unit': '%'},
      {'key': 'youtube_playlist', 'label': 'YouTube playlist', 'type': 'text', 'placeholder': 'Paste a link'},
      {'key': 'alarm_lights', 'label': 'Alarm lights', 'type': 'lights'},
    ],
  },
  {
    'id': 'camera', 'page': 'camera', 'title': 'Camera & face', 'icon': 'cam',
    'fields': [
      {
        'key': 'desk_face_min', 'label': 'At the desk from', 'type': 'range', 'min': 0.05, 'max': 0.60, 'step': 0.01,
        'scale': 100, 'unit': '% of the picture',
      },
      {
        'key': 'camera_index', 'label': 'Camera', 'type': 'select',
        'options': [
          {'value': 0, 'label': '0 · built-in webcam'},
          {'value': 1, 'label': '1 · Kreo Owl'},
        ],
      },
    ],
  },
];

final values = <String, dynamic>{
  'bedtime': '01:59',
  'sleep_camera_off': true,
  'sleep_lights': 'off',
  'sleep_lights_fade_min': 5,
  'alarm_days': ['mon', 'wed'],
  'alarm_volume_speaker': [8, 20],
  'youtube_playlist': '',
  'alarm_lights': ['9877d5af329a'],
  'desk_face_min': 0.2,
  'camera_index': 1,
};

void main() {
  group('schema', () {
    final groups = parseSchema(schema);

    test('groups and fields come through with their types', () {
      expect(groups.map((g) => g.id), ['night', 'alarm', 'camera']);
      expect(groups.expand((g) => g.fields).map((f) => f.type).toSet(),
          {'time', 'switch', 'select', 'number', 'days', 'pair', 'text', 'lights', 'range'});
      final fade = groups[0].fields[3];
      expect((fade.min, fade.max, fade.step, fade.unit), (1, 60, 1, 'min'));
    });

    test('show_if hides a field until the other setting matches', () {
      final fade = groups[0].fields[3];
      expect(fade.visible(values), isFalse);
      expect(fade.visible({...values, 'sleep_lights': 'fade'}), isTrue);
    });

    test('values are checked with the PC\'s rules', () {
      final f = {for (final x in groups.expand((g) => g.fields)) x.key: x};
      expect(f['bedtime']!.check('23:30'), isNull);
      expect(f['bedtime']!.check('25:00'), contains('use a time like'));
      expect(f['sleep_lights_fade_min']!.check(61), contains('1 to 60 min'));
      expect(f['sleep_lights_fade_min']!.check(10), isNull);
      expect(f['alarm_volume_speaker']!.check([8, 20]), isNull);
      expect(f['alarm_volume_speaker']!.check([8, 120]), isNotNull);
      expect(f['sleep_lights']!.check('fade'), isNull);
      expect(f['sleep_lights']!.check('dim'), contains('not one of the choices'));
      expect(f['camera_index']!.check(1), isNull);                  // int options are matched as sent
      expect(f['alarm_days']!.check(['mon', 'xyz']), isNotNull);
    });

    test('numbers are clamped and shown like the dashboard', () {
      final f = {for (final x in groups.expand((g) => g.fields)) x.key: x};
      expect(f['sleep_lights_fade_min']!.clamp(90), 60);
      expect(f['sleep_lights_fade_min']!.clamp(7), isA<int>());
      expect(f['desk_face_min']!.show(0.2), '20 % of the picture');    // stored fraction, shown as a percent
      expect(f['desk_face_min']!.clamp(0.234), 0.234);
      expect(f['camera_index']!.optionFor(1)!.label, '1 · Kreo Owl');
    });

    test('search finds fields by label or hint, and whole groups by title', () {
      expect(searchSchema(groups, 'fade').single.fields.single.key, 'sleep_lights_fade_min');
      expect(searchSchema(groups, 'starts by itself').single.fields.single.key, 'bedtime');
      expect(searchSchema(groups, 'camera &').single.fields.length, 2);
      expect(searchSchema(groups, 'nothing like this'), isEmpty);
      expect(searchSchema(groups, ''), groups);
    });

    test('days keep Monday-first order', () {
      expect(orderDays(['sun', 'mon', 'wed']), ['mon', 'wed', 'sun']);
    });

    test('pc_state carries the schema, values, skip and quiet', () {
      final s = PcState({
        'settings_schema': schema,
        'settings': values,
        'skip': '2026-12-25',
        'quiet_until': DateTime.now().add(const Duration(hours: 1)).toUtc().toIso8601String(),
      }, DateTime.now());
      expect(s.settingsSchema.length, 3);
      expect(s.settings['bedtime'], '01:59');
      expect(s.skip, '2026-12-25');
      expect(s.quietUntil, isNotNull);
      expect(PcState({'quiet_until': '2020-01-01T00:00:00Z'}, DateTime.now()).quietUntil, isNull);
    });
  });

  group('drawing', () {
    Widget app(Widget child) => MaterialApp(
          theme: freddyTheme(Brightness.dark),
          home: Scaffold(body: SingleChildScrollView(child: child)),
        );

    testWidgets('a group draws every visible field from the schema', (tester) async {
      final pc = PcState({
        'settings_schema': schema,
        'settings': values,
        'lights': [
          {'mac': '9877d5af329a', 'name': 'Bedroom'},
          {'mac': 'tuya:abc', 'name': 'room lamp'},
        ],
      }, DateTime.now());
      for (final g in pc.settingsSchema) {
        await tester.pumpWidget(app(SettingsGroupCard(group: g, pc: pc, edits: SettingsEdits())));
        for (final f in g.fields) {
          expect(find.text(f.label), f.visible(values) ? findsOneWidget : findsNothing, reason: f.key);
        }
      }
      // the last group drawn: camera, with the scaled range and the int select
      expect(find.text('20 % of the picture'), findsOneWidget);
      expect(find.text('1 · Kreo Owl'), findsOneWidget);
    });

    testWidgets('the alarm group shows days, the volume pair and the light chips', (tester) async {
      final pc = PcState({
        'settings_schema': schema,
        'settings': values,
        'lights': [
          {'mac': '9877d5af329a', 'name': 'Bedroom'},
          {'mac': 'tuya:abc', 'name': 'room lamp'},
        ],
      }, DateTime.now());
      await tester.pumpWidget(app(SettingsGroupCard(group: pc.settingsSchema[1], pc: pc, edits: SettingsEdits())));
      expect(find.text('Mon'), findsOneWidget);
      expect(find.text('Sun'), findsOneWidget);
      expect(find.text('Bedroom'), findsOneWidget);
      expect(find.text('room lamp'), findsOneWidget);
      expect(find.text('8'), findsOneWidget);
      expect(find.text('20'), findsOneWidget);
      final chips = tester.widgetList<FilterChip>(find.byType(FilterChip)).toList();
      expect(chips.where((c) => c.selected).length, 3);        // Mon, Wed and the Bedroom light
    });

    testWidgets('fade minutes appear when the lights fade', (tester) async {
      final pc = PcState({
        'settings_schema': schema,
        'settings': {...values, 'sleep_lights': 'fade'},
      }, DateTime.now());
      await tester.pumpWidget(app(SettingsGroupCard(group: pc.settingsSchema[0], pc: pc, edits: SettingsEdits())));
      expect(find.text('Fade over'), findsOneWidget);
      expect(find.text('01:59'), findsOneWidget);
    });

    testWidgets('text fields show their value from pc_state, also when it arrives late or changes', (tester) async {
      final text = {
        'id': 'sound', 'page': 'alarm', 'title': 'Alarm sound', 'icon': 'speaker',
        'fields': [
          {'key': 'youtube_playlist', 'label': 'YouTube playlist', 'type': 'text', 'placeholder': 'Paste a link'},
          {'key': 'alarm_speaker', 'label': 'Speaker', 'type': 'text'},
          {'key': 'fallback_speaker', 'label': 'Fallback', 'type': 'text'},
          {'key': 'mic', 'label': 'Microphone', 'type': 'text'},
          {'key': 'user_name', 'label': 'Your name', 'type': 'text'},
        ],
      };
      const real = {
        'youtube_playlist': 'PLDL1LmzYahkcwTMCkYg9wizbtcB_30yax',
        'alarm_speaker': 'SoundRum',
        'fallback_speaker': 'Speakers (Realtek',
        'mic': 'Kreo Owl',
        'user_name': 'Jatin',
      };
      String shown(String label) => tester
          .widget<TextField>(find.descendant(
              of: find.ancestor(of: find.text(label), matching: find.byType(SettingRow)),
              matching: find.byType(TextField)))
          .controller!
          .text;

      // The first pc_state can come without the schema: the group appears once it arrives.
      final pc = ValueNotifier(PcState(const {}, DateTime.now()));
      await tester.pumpWidget(app(LiveSettingsGroup(pc: pc, groupId: 'sound')));
      expect(find.byType(SettingRow), findsNothing);
      pc.value = PcState({'settings_schema': [text], 'settings': real}, DateTime.now());
      await tester.pump();
      expect(shown('YouTube playlist'), real['youtube_playlist']);
      expect(shown('Speaker'), 'SoundRum');
      expect(shown('Fallback'), 'Speakers (Realtek');
      expect(shown('Microphone'), 'Kreo Owl');
      expect(shown('Your name'), 'Jatin');

      // A change made elsewhere (the dashboard) shows up here.
      pc.value = PcState({'settings_schema': [text], 'settings': {...real, 'alarm_speaker': 'JBL Go'}}, DateTime.now());
      await tester.pump();
      expect(shown('Speaker'), 'JBL Go');

      // An empty value shows the placeholder.
      pc.value = PcState({'settings_schema': [text], 'settings': {...real, 'youtube_playlist': ''}}, DateTime.now());
      await tester.pump();
      expect(shown('YouTube playlist'), '');
    });
  });
}
