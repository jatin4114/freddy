import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../pc_link.dart';
import '../theme.dart';
import 'kit.dart';

/// The dashboard's presets: three whites and six colours.
const lightPresets = <(String, Map<String, dynamic>)>[
  ('Warm', {'temp': 2700}),
  ('Neutral', {'temp': 4000}),
  ('Daylight', {'temp': 6500}),
  ('Red', {'color': '#ff2010'}),
  ('Orange', {'color': '#ff7a00'}),
  ('Green', {'color': '#10d040'}),
  ('Blue', {'color': '#1050ff'}),
  ('Purple', {'color': '#9020ff'}),
  ('Pink', {'color': '#ff3090'}),
];

Color kelvinColor(num k) {
  final t = ((k - 2200) / 4300).clamp(0.0, 1.0);
  int mix(int a, int b) => (a + (b - a) * t).round();
  return Color.fromARGB(255, mix(255, 210), mix(180, 225), mix(107, 255));
}

Color? hexColor(String? s) {
  if (s == null || s.length != 7 || !s.startsWith('#')) return null;
  final v = int.tryParse(s.substring(1), radix: 16);
  return v == null ? null : Color(0xFF000000 | v);
}

String lightName(Map<String, dynamic> l) =>
    (l['name'] as String?)?.trim().isNotEmpty == true ? l['name'] as String : (l['alarm'] == true ? 'Alarm light' : 'Light');

/// The colour a light is showing now, or null when it is off or not answering.
Color? lightSwatch(Map<String, dynamic> l) {
  if (l['ok'] != true || l['on'] != true) return null;
  return hexColor(l['color'] as String?) ?? kelvinColor((l['temp'] as num?) ?? 2700);
}

/// Sends light changes to the PC, and shows them at once while the PC catches up.
class LightControl {
  LightControl(this.onChange);

  final VoidCallback onChange;
  final _pending = <String, (Map<String, dynamic>, DateTime)>{};

  /// pc_state's lights with any change we just sent laid over them (for 15 s, until the PC reports it).
  List<Map<String, dynamic>> merge(List<Map<String, dynamic>> lights) {
    final now = DateTime.now();
    _pending.removeWhere((_, v) => now.difference(v.$2) > const Duration(seconds: 15));
    return [
      for (final l in lights)
        if (_pending[l['mac']] case (final change, _)) {...l, ...change} else l
    ];
  }

  Future<String?> send(String mac, Map<String, dynamic> change) async {
    final shown = {...change};
    if (change.containsKey('color')) shown['temp'] = null;
    if (change.containsKey('temp')) shown['color'] = null;
    if (change.containsKey('dimming') || change.containsKey('color') || change.containsKey('temp')) shown['on'] = true;
    final prev = _pending[mac]?.$1 ?? const {};
    _pending[mac] = ({...prev, ...shown}, DateTime.now());
    onChange();
    final r = await PcLink.run('lights/control', {'mac': mac, ...change});
    if (r['ok'] == false) {
      _pending.remove(mac);
      onChange();
      return r['error'] as String? ?? 'The light did not answer.';
    }
    return null;
  }
}

class LightsTab extends StatefulWidget {
  const LightsTab({super.key, required this.pc});

  final ValueNotifier<PcState> pc;

  @override
  State<LightsTab> createState() => _LightsTabState();
}

class _LightsTabState extends State<LightsTab> {
  late final _ctl = LightControl(() {
    if (mounted) setState(() {});
  });
  bool _refreshing = false;

  Future<void> _refresh() async {
    setState(() => _refreshing = true);
    final r = await PcLink.run('lights/all', const {}, const Duration(seconds: 15));
    if (!mounted) return;
    setState(() => _refreshing = false);
    if (r['ok'] == false) toast(context, r['error'] as String);
  }

  Future<void> _send(String mac, Map<String, dynamic> change) async {
    final err = await _ctl.send(mac, change);
    if (err != null && mounted) toast(context, err);
  }

  Future<void> _rename(Map<String, dynamic> l) async {
    final text = TextEditingController(text: lightName(l));
    final name = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Rename light'),
        content: TextField(controller: text, autofocus: true, decoration: const InputDecoration(labelText: 'Name')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(context, text.text.trim()), child: const Text('Save')),
        ],
      ),
    );
    if (name == null || name.isEmpty) return;
    final r = await PcLink.run('lights/name', {'mac': l['mac'], 'name': name});
    if (mounted) toast(context, r['ok'] == false ? r['error'] as String : 'Renamed to $name.');
  }

  Future<void> _setAlarm(Map<String, dynamic> l, bool on) async {
    final r = await PcLink.run('lights/alarm', {'mac': l['mac'], 'on': on});
    if (mounted) {
      toast(context, r['ok'] == false ? r['error'] as String : (on ? '${lightName(l)} now wakes you with the alarm.' : '${lightName(l)} stays off with the alarm.'));
    }
  }

  @override
  Widget build(BuildContext context) {
    return ValueListenableBuilder(
      valueListenable: widget.pc,
      builder: (context, s, _) {
        final lights = _ctl.merge(s.lights);
        return RefreshIndicator(
          onRefresh: _refresh,
          child: ListView(padding: const EdgeInsets.fromLTRB(12, 4, 12, 24), children: [
            if (!s.online)
              const Padding(
                padding: EdgeInsets.only(bottom: 12),
                child: Section(children: [
                  Text('The PC is offline, so the lights cannot be changed from here right now.'),
                ]),
              ),
            if (lights.isEmpty)
              Section(children: [
                Text(s.online ? 'No lights found yet.' : 'Lights show up here when the PC is online.'),
                const SizedBox(height: 10),
                OutlinedButton.icon(
                  onPressed: _refreshing ? null : _refresh,
                  icon: const Icon(Icons.search, size: 18),
                  label: Text(_refreshing ? 'Looking…' : 'Look for lights'),
                ),
              ]),
            for (final l in lights) _LightCard(
              light: l,
              enabled: s.online,
              onChange: (c) => _send(l['mac'] as String, c),
              onRename: () => _rename(l),
              onAlarm: (v) => _setAlarm(l, v),
            ),
            if (lights.isNotEmpty)
              Center(
                child: TextButton.icon(
                  onPressed: _refreshing ? null : _refresh,
                  icon: const Icon(Icons.refresh, size: 18),
                  label: Text(_refreshing ? 'Asking the lights…' : 'Read the lights again'),
                ),
              ),
          ]),
        );
      },
    );
  }
}

class _LightCard extends StatefulWidget {
  const _LightCard({
    required this.light,
    required this.enabled,
    required this.onChange,
    required this.onRename,
    required this.onAlarm,
  });

  final Map<String, dynamic> light;
  final bool enabled;
  final void Function(Map<String, dynamic>) onChange;
  final VoidCallback onRename;
  final void Function(bool) onAlarm;

  @override
  State<_LightCard> createState() => _LightCardState();
}

class _LightCardState extends State<_LightCard> {
  double? _dim, _temp;          // while dragging

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final l = widget.light;
    final ok = l['ok'] == true, on = l['on'] == true;
    final color = hexColor(l['color'] as String?);
    final swatch = lightSwatch(l);
    final dim = _dim ?? ((l['dimming'] as num?)?.toDouble() ?? 100).clamp(10, 100).toDouble();
    final temp = _temp ?? ((l['temp'] as num?)?.toDouble() ?? 2700).clamp(2200, 6500).toDouble();
    final live = widget.enabled && ok;

    return Card(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 12, 8, 12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            AnimatedContainer(
              duration: const Duration(milliseconds: 250),
              width: 34,
              height: 34,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                color: swatch ?? p.panel2,
                border: Border.all(color: swatch == null ? p.line : swatch.withValues(alpha: .6)),
                boxShadow: swatch == null ? null : [BoxShadow(color: swatch.withValues(alpha: .45), blurRadius: 14)],
              ),
              child: Icon(on ? Icons.lightbulb : Icons.lightbulb_outline,
                  size: 18, color: swatch == null ? p.muted : Colors.black.withValues(alpha: .55)),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: InkWell(
                onTap: widget.enabled ? widget.onRename : null,
                borderRadius: BorderRadius.circular(6),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(lightName(l), style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
                  const SizedBox(height: 2),
                  Text(
                      [
                        l['kind'] ?? 'Light',
                        if (!ok) 'not answering' else if (!on) 'off' else if (color != null) 'colour' else '${temp.round()} K',
                        if (ok && on) '${dim.round()}%',
                      ].join(' · '),
                      style: TextStyle(fontSize: 12.5, color: ok ? p.muted : p.warn)),
                ]),
              ),
            ),
            Switch(value: ok && on, onChanged: live ? (v) => widget.onChange({'on': v}) : null),
          ]),
          if (!ok)
            Padding(
              padding: const EdgeInsets.only(top: 8, right: 8),
              child: Text('Not answering. Switched off at the wall?', style: TextStyle(color: p.warn, fontSize: 13)),
            ),
          if (ok) ...[
            const SizedBox(height: 6),
            _sliderRow(p, Icons.brightness_6_outlined, '${dim.round()}%', Slider(
              value: dim,
              min: 10,
              max: 100,
              divisions: 18,
              onChanged: live ? (v) => setState(() => _dim = v) : null,
              onChangeEnd: (v) {
                widget.onChange({'dimming': v.round()});
                setState(() => _dim = null);
              },
            )),
            _sliderRow(p, Icons.thermostat_outlined, color == null ? '${temp.round()}K' : '—', SliderTheme(
              data: SliderTheme.of(context).copyWith(
                activeTrackColor: kelvinColor(temp),
                thumbColor: kelvinColor(temp),
                inactiveTrackColor: p.line,
              ),
              child: Slider(
                value: temp,
                min: 2200,
                max: 6500,
                divisions: 43,
                onChanged: live ? (v) => setState(() => _temp = v) : null,
                onChangeEnd: (v) {
                  widget.onChange({'temp': (v / 100).round() * 100});
                  setState(() => _temp = null);
                },
              ),
            )),
            const SizedBox(height: 4),
            SizedBox(
              height: 36,
              child: ListView(scrollDirection: Axis.horizontal, children: [
                for (final (name, change) in lightPresets) _preset(p, name, change, live),
              ]),
            ),
          ],
          Padding(
            padding: const EdgeInsets.only(top: 4),
            child: Row(children: [
              Icon(Icons.alarm, size: 16, color: p.muted),
              const SizedBox(width: 6),
              Expanded(child: Text('Turn on with the alarm and sunrise', style: TextStyle(fontSize: 13, color: p.ink2))),
              Checkbox(value: l['alarm'] == true, onChanged: widget.enabled ? (v) => widget.onAlarm(v == true) : null),
            ]),
          ),
        ]),
      ),
    );
  }

  Widget _sliderRow(Palette p, IconData icon, String value, Widget slider) => Row(children: [
        Icon(icon, size: 18, color: p.muted),
        Expanded(child: slider),
        SizedBox(width: 52, child: Text(value, style: TextStyle(fontSize: 12.5, color: p.ink2))),
      ]);

  Widget _preset(Palette p, String name, Map<String, dynamic> change, bool live) {
    final c = change.containsKey('color') ? hexColor(change['color'] as String)! : kelvinColor(change['temp'] as int);
    final l = widget.light;
    final active = l['on'] == true &&
        (change.containsKey('color')
            ? (l['color'] as String?)?.toLowerCase() == change['color']
            : l['color'] == null && l['temp'] == change['temp']);
    return Padding(
      padding: const EdgeInsets.only(right: 6),
      child: Material(
        color: active ? p.accent.withValues(alpha: .14) : p.panel2,
        shape: StadiumBorder(side: BorderSide(color: active ? p.accent : p.line)),
        child: InkWell(
          customBorder: const StadiumBorder(),
          onTap: live ? () => widget.onChange(change) : null,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 10),
            child: Row(children: [
              Container(width: 12, height: 12, decoration: BoxDecoration(color: c, shape: BoxShape.circle)),
              const SizedBox(width: 6),
              Text(name, style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w500, color: p.ink)),
            ]),
          ),
        ),
      ),
    );
  }
}
