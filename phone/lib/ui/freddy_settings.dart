import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../pc_link.dart';
import '../settings_schema.dart';
import '../theme.dart';
import 'glass.dart';
import 'kit.dart';

/// Freddy's settings, drawn from the list the PC sends in pc_state (`settings_schema` and `settings`). Nothing
/// here knows a particular setting: the PC adds one and it appears on the phone and the dashboard together.

IconData groupIcon(String name) => switch (name) {
      'alarm' => Icons.alarm,
      'speaker' => Icons.speaker_outlined,
      'bulb' => Icons.lightbulb_outline,
      'moon' => Icons.bedtime_outlined,
      'cam' => Icons.videocam_outlined,
      'link' => Icons.phonelink_outlined,
      'brain' => Icons.psychology_outlined,
      'mic' => Icons.mic_none,
      'desk' => Icons.desk_outlined,
      _ => Icons.tune,
    };

/// Changes made on this phone that the PC has not confirmed yet. Until pc_state shows the new value (or 20 s
/// pass), the screen keeps showing what was chosen here instead of jumping back.
class SettingsEdits extends ChangeNotifier {
  final _pending = <String, (Object?, DateTime)>{};

  Object? valueOf(String key, Map<String, dynamic> pc) {
    final e = _pending[key];
    if (e == null) return pc[key];
    if (sameValue(pc[key], e.$1) || DateTime.now().difference(e.$2) > const Duration(seconds: 20)) {
      _pending.remove(key);
      return pc[key];
    }
    return e.$1;
  }

  Map<String, dynamic> values(Map<String, dynamic> pc) =>
      {...pc, for (final k in _pending.keys.toList()) k: valueOf(k, pc)};

  /// Checks [v] with the PC's rules, sends it with the `settings` command and shows "Saved" or the PC's error.
  Future<bool> save(BuildContext context, SettingField f, Object? v) async {
    final err = f.check(v);
    if (err != null) {
      toast(context, err);
      return false;
    }
    _pending[f.key] = (v, DateTime.now());
    notifyListeners();
    final r = await PcLink.run('settings', {f.key: v}, const Duration(seconds: 15));
    if (r['ok'] == false) {
      _pending.remove(f.key);
      notifyListeners();
      if (context.mounted) toast(context, r['error'] as String? ?? 'Not saved.');
      return false;
    }
    if (context.mounted) toast(context, 'Saved', short: true);
    return true;
  }

  /// The alarm lights: one light on or off with the existing `lights/alarm` command.
  Future<void> setLight(BuildContext context, List<String> current, String mac, bool on) async {
    final next = [...current.where((m) => m != mac), if (on) mac];
    _pending['alarm_lights'] = (next, DateTime.now());
    notifyListeners();
    final r = await PcLink.run('lights/alarm', {'mac': mac, 'on': on});
    if (r['ok'] == false) {
      _pending.remove('alarm_lights');
      notifyListeners();
      if (context.mounted) toast(context, r['error'] as String? ?? 'Not saved.');
    } else if (context.mounted) {
      toast(context, 'Saved', short: true);
    }
  }
}

/// One settings group (e.g. "Bedtime & sleep mode") as a glass panel that stays live with the PC.
class LiveSettingsGroup extends StatefulWidget {
  const LiveSettingsGroup({super.key, required this.pc, required this.groupId, this.title, this.fields});

  final ValueNotifier<PcState> pc;
  final String groupId;
  final String? title;

  /// Show only these fields (search results); all of the group's fields when null.
  final List<SettingField>? fields;

  @override
  State<LiveSettingsGroup> createState() => _LiveSettingsGroupState();
}

class _LiveSettingsGroupState extends State<LiveSettingsGroup> {
  final _edits = SettingsEdits();

  @override
  void dispose() {
    _edits.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: Listenable.merge([widget.pc, _edits]),
      builder: (context, _) {
        final s = widget.pc.value;
        final g = s.settingsSchema.where((g) => g.id == widget.groupId).firstOrNull;
        if (g == null) return const SizedBox.shrink();
        return SettingsGroupCard(
            group: widget.fields == null ? g : g.withFields(widget.fields!),
            title: widget.title,
            pc: s,
            edits: _edits);
      },
    );
  }
}

class SettingsGroupCard extends StatelessWidget {
  const SettingsGroupCard({super.key, required this.group, required this.pc, required this.edits, this.title});

  final SettingGroup group;
  final PcState pc;
  final SettingsEdits edits;
  final String? title;

  @override
  Widget build(BuildContext context) {
    final values = edits.values(pc.settings);
    final shown = group.fields.where((f) => f.visible(values)).toList();
    return Section(
      title: title ?? group.title,
      icon: groupIcon(group.icon),
      trailing: pc.online ? null : const Pill('PC offline', tone: Tone.bad),
      children: [
        for (var i = 0; i < shown.length; i++) ...[
          if (i > 0) Divider(height: 18, color: Palette.of(context).line),
          SettingRow(
            key: ValueKey(shown[i].key),
            field: shown[i],
            value: values[shown[i].key],
            enabled: pc.online,
            lights: pc.lights,
            onSave: (v) => edits.save(context, shown[i], v),
            onLight: (mac, on) => edits.setLight(
                context, [for (final m in (values['alarm_lights'] as List? ?? const [])) '$m'], mac, on),
          ),
        ],
      ],
    );
  }
}

/// One setting, drawn from its type. Switches, choices and days save at once; text, times and numbers when
/// editing ends; sliders when the finger lifts. While the user edits it, updates from the PC do not overwrite it.
class SettingRow extends StatefulWidget {
  const SettingRow({
    super.key,
    required this.field,
    required this.value,
    required this.onSave,
    this.onLight,
    this.lights = const [],
    this.enabled = true,
  });

  final SettingField field;
  final Object? value;
  final Future<bool> Function(Object? value) onSave;
  final void Function(String mac, bool on)? onLight;
  final List<Map<String, dynamic>> lights;
  final bool enabled;

  @override
  State<SettingRow> createState() => _SettingRowState();
}

class _SettingRowState extends State<SettingRow> {
  late final _text = TextEditingController(text: _textOf(widget.value));
  late final _text2 = TextEditingController();
  final _focus = FocusNode(), _focus2 = FocusNode();
  Object? _draft;            // the value being edited (slider drag, number steps), not sent yet
  Timer? _debounce;

  SettingField get f => widget.field;

  @override
  void initState() {
    super.initState();
    _syncText();
    _focus.addListener(() {
      if (!_focus.hasFocus) _commitText();
    });
    _focus2.addListener(() {
      if (!_focus2.hasFocus) _commitText();
    });
  }

  @override
  void didUpdateWidget(SettingRow old) {
    super.didUpdateWidget(old);
    if (!_editing) _syncText();
  }

  bool get _editing => _focus.hasFocus || _focus2.hasFocus || _draft != null || (_debounce?.isActive ?? false);

  String _textOf(Object? v) => switch (v) {
        null => '',
        num n => f.type == 'text' ? '$n' : f.show(n).replaceFirst(' ${f.unit ?? '\u0000'}', ''),
        _ => '$v',
      };

  void _syncText() {
    if (f.type == 'pair') {
      final v = widget.value is List ? widget.value as List : const [];
      _text.text = v.isNotEmpty ? _textOf(v[0]) : '';
      _text2.text = v.length > 1 ? _textOf(v[1]) : '';
    } else if (f.type != 'range') {
      _text.text = _textOf(widget.value);
    }
  }

  num? _parse(String s) {
    final n = num.tryParse(s.trim().replaceAll(',', '.'));
    return n == null ? null : f.clamp(n / f.scale);
  }

  Future<void> _commitText() async {
    switch (f.type) {
      case 'text':
        if (_text.text.trim() != '${widget.value ?? ''}'.trim()) await widget.onSave(_text.text.trim());
      case 'number':
        final n = _parse(_text.text);
        if (n == null) {
          _syncText();
        } else if (!sameValue(n, widget.value)) {
          await widget.onSave(n);
        }
      case 'pair':
        final a = _parse(_text.text), b = _parse(_text2.text);
        if (a == null || b == null) {
          _syncText();
        } else if (!sameValue([a, b], widget.value)) {
          await widget.onSave([a, b]);
        }
    }
    _draft = null;
    if (mounted) setState(() {});
  }

  /// − / + on a number: change it here, send it once the taps stop.
  void _step(TextEditingController c, int dir) {
    final cur = _parse(c.text) ?? (f.min ?? 0);
    final next = f.clamp(cur + dir * (f.step ?? 1));
    c.text = _textOf(next);
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 900), _commitText);
    setState(() {});
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _text.dispose();
    _text2.dispose();
    _focus.dispose();
    _focus2.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final head = Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
      Text(f.label, style: TextStyle(fontSize: 15, fontWeight: FontWeight.w600, color: p.ink)),
      if (f.hint != null) ...[
        const SizedBox(height: 2),
        Text(f.hint!, style: TextStyle(fontSize: 12.5, color: p.muted, height: 1.3)),
      ],
    ]);
    final on = widget.enabled;
    switch (f.type) {
      case 'switch':
        return Row(children: [
          Expanded(child: head),
          Switch(value: widget.value == true, onChanged: on ? (v) => widget.onSave(v) : null),
        ]);
      case 'select':
        final cur = f.optionFor(widget.value);
        return Row(children: [
          Expanded(child: head),
          const SizedBox(width: 10),
          Flexible(
            child: DropdownButton<int>(
              isExpanded: true,
              isDense: true,
              underline: const SizedBox(),
              borderRadius: BorderRadius.circular(16),
              value: cur == null ? null : f.options.indexOf(cur),
              hint: Text('${widget.value ?? 'Choose'}', style: TextStyle(color: p.muted)),
              items: [
                for (var i = 0; i < f.options.length; i++)
                  DropdownMenuItem(
                      value: i,
                      child: Text(f.options[i].label,
                          overflow: TextOverflow.ellipsis, textAlign: TextAlign.end, style: TextStyle(color: p.ink))),
              ],
              onChanged: on ? (i) => i == null ? null : widget.onSave(f.options[i].value) : null,
            ),
          ),
        ]);
      case 'time':
        final t = '${widget.value ?? ''}';
        return Row(children: [
          Expanded(child: head),
          OutlinedButton.icon(
            icon: const Icon(Icons.schedule, size: 18),
            label: Text(t.isEmpty ? 'Set' : t, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
            onPressed: !on
                ? null
                : () async {
                    final parts = (t.isEmpty ? '07:00' : t).split(':');
                    final picked = await showTimePicker(
                      context: context,
                      helpText: f.label,
                      initialTime: TimeOfDay(hour: int.tryParse(parts[0]) ?? 7, minute: int.tryParse(parts.last) ?? 0),
                    );
                    if (picked == null) return;
                    await widget.onSave(
                        '${picked.hour.toString().padLeft(2, '0')}:${picked.minute.toString().padLeft(2, '0')}');
                  },
          ),
        ]);
      case 'days':
        final days = [for (final d in (widget.value as List? ?? const [])) '$d'];
        return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          head,
          const SizedBox(height: 8),
          Wrap(spacing: 6, runSpacing: 6, children: [
            for (final d in weekDays)
              FilterChip(
                showCheckmark: false,
                label: Text(d[0].toUpperCase() + d.substring(1)),
                selected: days.contains(d),
                onSelected: !on
                    ? null
                    : (sel) => widget.onSave(orderDays(sel ? [...days, d] : days.where((x) => x != d))),
              ),
          ]),
        ]);
      case 'text':
        return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          head,
          const SizedBox(height: 8),
          TextField(
            controller: _text,
            focusNode: _focus,
            enabled: on,
            textInputAction: TextInputAction.done,
            onSubmitted: (_) => _focus.unfocus(),
            decoration: InputDecoration(isDense: true, hintText: f.placeholder),
          ),
        ]);
      case 'number':
        return Row(children: [
          Expanded(child: head),
          const SizedBox(width: 8),
          _stepper(p, _text, _focus, on),
        ]);
      case 'pair':
        return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          head,
          const SizedBox(height: 8),
          Row(children: [
            _stepper(p, _text, _focus, on, unit: false),
            Padding(padding: const EdgeInsets.symmetric(horizontal: 8), child: Icon(Icons.arrow_forward, size: 18, color: p.muted)),
            _stepper(p, _text2, _focus2, on),
          ]),
        ]);
      case 'range':
        final v = ((_draft ?? widget.value) as num?) ?? f.min ?? 0;
        final lo = (f.min ?? 0).toDouble(), hi = (f.max ?? 100).toDouble();
        final st = (f.step ?? 1).toDouble();
        return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(child: head),
            Text(f.show(v), style: TextStyle(fontWeight: FontWeight.w700, color: p.ink)),
          ]),
          Slider(
            min: lo,
            max: hi,
            divisions: st > 0 ? ((hi - lo) / st).round().clamp(1, 1000) : null,
            value: v.toDouble().clamp(lo, hi),
            onChanged: on ? (x) => setState(() => _draft = f.clamp(x)) : null,
            onChangeEnd: on
                ? (x) async {
                    final n = f.clamp(x);
                    if (!sameValue(n, widget.value)) await widget.onSave(n);
                    if (mounted) setState(() => _draft = null);
                  }
                : null,
          ),
        ]);
      case 'lights':
        final chosen = [for (final m in (widget.value as List? ?? const [])) '$m'];
        return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          head,
          const SizedBox(height: 8),
          if (widget.lights.isEmpty)
            Text('No lights found yet. They show here once the PC has found them.',
                style: TextStyle(fontSize: 12.5, color: p.muted))
          else
            Wrap(spacing: 6, runSpacing: 6, children: [
              for (final l in widget.lights)
                FilterChip(
                  avatar: Icon(Icons.lightbulb_outline, size: 16, color: p.ink2),
                  label: Text('${l['name'] ?? l['mac']}'),
                  selected: chosen.contains('${l['mac']}'),
                  onSelected: !on ? null : (sel) => widget.onLight?.call('${l['mac']}', sel),
                ),
            ]),
        ]);
      default:
        return Row(children: [Expanded(child: head), Text('${widget.value ?? ''}', style: TextStyle(color: p.ink2))]);
    }
  }

  Widget _stepper(Palette p, TextEditingController c, FocusNode focus, bool on, {bool unit = true}) {
    Widget btn(IconData i, int dir) => SizedBox(
          width: 34,
          height: 34,
          child: IconButton.filledTonal(
            padding: EdgeInsets.zero,
            iconSize: 18,
            style: IconButton.styleFrom(backgroundColor: p.panel2, foregroundColor: p.ink),
            onPressed: on ? () => _step(c, dir) : null,
            icon: Icon(i),
          ),
        );
    return Row(mainAxisSize: MainAxisSize.min, children: [
      btn(Icons.remove, -1),
      SizedBox(
        width: 58,
        child: TextField(
          controller: c,
          focusNode: focus,
          enabled: on,
          textAlign: TextAlign.center,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          textInputAction: TextInputAction.done,
          onSubmitted: (_) => focus.unfocus(),
          style: TextStyle(fontWeight: FontWeight.w700, color: p.ink),
          decoration: const InputDecoration(
              isDense: true, contentPadding: EdgeInsets.symmetric(horizontal: 4, vertical: 8), filled: false,
              border: InputBorder.none, enabledBorder: InputBorder.none),
        ),
      ),
      btn(Icons.add, 1),
      if (unit && f.unit != null) ...[
        const SizedBox(width: 6),
        ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 82),
          child: Text(f.unit!, style: TextStyle(fontSize: 12, color: p.muted), maxLines: 2),
        ),
      ],
    ]);
  }
}

/// All of Freddy's settings with search, or one group when [groupId] is given.
class FreddySettingsScreen extends StatefulWidget {
  const FreddySettingsScreen({super.key, required this.pc, this.groupId});

  final ValueNotifier<PcState> pc;
  final String? groupId;

  @override
  State<FreddySettingsScreen> createState() => _FreddySettingsScreenState();
}

class _FreddySettingsScreenState extends State<FreddySettingsScreen> {
  final _search = TextEditingController();

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return ValueListenableBuilder(
      valueListenable: widget.pc,
      builder: (context, s, _) {
        final all = s.settingsSchema;
        final one = widget.groupId == null ? null : all.where((g) => g.id == widget.groupId).firstOrNull;
        final groups = one != null ? [one] : searchSchema(all, _search.text);
        return Scaffold(
          appBar: AppBar(title: Text(one?.title ?? 'Freddy settings'), actions: const [ThemeButton(), SizedBox(width: 6)]),
          body: ListView(padding: const EdgeInsets.fromLTRB(12, 4, 12, 32), children: [
            if (all.isEmpty)
              GlassPanel(
                padding: const EdgeInsets.all(18),
                child: Text(
                    s.online
                        ? 'Waiting for Freddy on the PC to send its settings. Restart Freddy if this stays.'
                        : 'Freddy on the PC is offline. Its settings show here once it is back.',
                    style: TextStyle(color: p.ink2)),
              ),
            if (one == null && all.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(bottom: 12),
                child: TextField(
                  controller: _search,
                  onChanged: (_) => setState(() {}),
                  decoration: InputDecoration(
                    prefixIcon: const Icon(Icons.search),
                    hintText: 'Search settings',
                    suffixIcon: _search.text.isEmpty
                        ? null
                        : IconButton(
                            icon: const Icon(Icons.close),
                            onPressed: () => setState(_search.clear),
                          ),
                  ),
                ),
              ),
            for (final g in groups)
              LiveSettingsGroup(
                key: ValueKey('${g.id}:${_search.text}'),
                pc: widget.pc,
                groupId: g.id,
                fields: one == null && _search.text.trim().isNotEmpty ? g.fields : null,
              ),
            if (one == null && all.isNotEmpty && groups.isEmpty)
              Padding(
                padding: const EdgeInsets.all(24),
                child: Center(child: Text('Nothing matches "${_search.text}".', style: TextStyle(color: p.muted))),
              ),
          ]),
        );
      },
    );
  }
}

/// The list of Freddy's settings groups, each opening its own page; for the phone's Settings screen.
class SettingsGroupLinks extends StatelessWidget {
  const SettingsGroupLinks({super.key, required this.pc});

  final ValueNotifier<PcState> pc;

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return ValueListenableBuilder(
      valueListenable: pc,
      builder: (context, s, _) => Section(title: 'Freddy on the PC', icon: Icons.computer_outlined, children: [
        ListTile(
          contentPadding: EdgeInsets.zero,
          leading: const Icon(Icons.search),
          title: const Text('All settings'),
          subtitle: const Text('Every setting, with search'),
          trailing: const Icon(Icons.chevron_right),
          onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => FreddySettingsScreen(pc: pc))),
        ),
        for (final g in s.settingsSchema)
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: Icon(groupIcon(g.icon)),
            title: Text(g.title),
            subtitle: Text('${g.fields.length} settings', style: TextStyle(color: p.muted)),
            trailing: const Icon(Icons.chevron_right),
            onTap: () =>
                Navigator.push(context, MaterialPageRoute(builder: (_) => FreddySettingsScreen(pc: pc, groupId: g.id))),
          ),
        if (s.settingsSchema.isEmpty)
          Text('Shows here once Freddy on the PC has sent its settings.', style: TextStyle(color: p.muted)),
      ]),
    );
  }
}

/// Auto / Light / Dark in one tap (app bars).
class ThemeButton extends StatelessWidget {
  const ThemeButton({super.key});

  @override
  Widget build(BuildContext context) => ValueListenableBuilder(
        valueListenable: ThemeController.mode,
        builder: (context, m, _) => IconButton(
          tooltip: 'Theme: ${ThemeController.label(m)}',
          icon: Icon(ThemeController.icon(m)),
          onPressed: ThemeController.cycle,
        ),
      );
}

/// Auto / Light / Dark as three choices (the Settings screen).
class ThemeChooser extends StatelessWidget {
  const ThemeChooser({super.key});

  @override
  Widget build(BuildContext context) => ValueListenableBuilder(
        valueListenable: ThemeController.mode,
        builder: (context, m, _) => SizedBox(
          width: double.infinity,
          child: SegmentedButton<ThemeMode>(
            showSelectedIcon: false,
            segments: [
              for (final t in ThemeMode.values)
                ButtonSegment(value: t, label: Text(ThemeController.label(t)), icon: Icon(ThemeController.icon(t), size: 18)),
            ],
            selected: {m},
            onSelectionChanged: (v) => ThemeController.set(v.first),
          ),
        ),
      );
}
