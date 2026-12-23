/// Freddy's settings as the PC describes them in `pc_state.state.settings_schema`: the phone and the dashboard
/// draw their settings panels from this one list, so they cannot drift apart. Kept free of Flutter so it can be
/// unit-tested. The PC checks every change again (`settings_schema.clean` on the PC); [SettingField.check] only
/// catches the obvious mistakes early, with the same rules.

library;

const weekDays = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];

class SettingOption {
  const SettingOption(this.value, this.label);

  /// An int or a string, exactly as the PC sent it: sent back unchanged.
  final Object? value;
  final String label;
}

class SettingField {
  SettingField({
    required this.key,
    required this.label,
    required this.type,
    this.hint,
    this.unit,
    this.placeholder,
    this.min,
    this.max,
    this.step,
    this.scale = 1,
    this.options = const [],
    this.showIf = const {},
  });

  factory SettingField.fromMap(Map m) => SettingField(
        key: '${m['key']}',
        label: '${m['label'] ?? m['key']}',
        type: '${m['type'] ?? 'text'}',
        hint: m['hint'] as String?,
        unit: m['unit'] as String?,
        placeholder: m['placeholder'] as String?,
        min: m['min'] as num?,
        max: m['max'] as num?,
        step: m['step'] as num?,
        scale: (m['scale'] as num?) ?? 1,
        options: [
          for (final o in (m['options'] as List? ?? const []))
            if (o is Map) SettingOption(o['value'], '${o['label'] ?? o['value']}'),
        ],
        showIf: Map<String, dynamic>.from(m['show_if'] as Map? ?? const {}),
      );

  /// switch, text, time, days, number, range, pair, select, lights.
  final String key, label, type;
  final String? hint, unit, placeholder;
  final num? min, max, step;

  /// A stored fraction shown as a percentage: shown = stored × scale.
  final num scale;
  final List<SettingOption> options;

  /// {otherKey: value}: only shown while settings[otherKey] == value.
  final Map<String, dynamic> showIf;

  bool visible(Map<String, dynamic> values) => showIf.entries.every((e) => sameValue(values[e.key], e.value));

  /// Whole numbers when the step and minimum are whole, like the PC.
  bool get whole => (step ?? 1) == (step ?? 1).roundToDouble() && (min ?? 0) == (min ?? 0).roundToDouble();

  /// [v] kept inside min..max and stored as an int when the field counts in whole numbers.
  num clamp(num v) {
    var x = v.toDouble();
    if (min != null && x < min!) x = min!.toDouble();
    if (max != null && x > max!) x = max!.toDouble();
    return whole && x == x.roundToDouble() ? x.round() : double.parse(x.toStringAsFixed(3));
  }

  /// A number as the user sees it: scaled, rounded to the step, with the unit.
  String show(Object? v) {
    if (v is! num) return v == null ? '' : '$v';
    final shown = v * scale;
    final s = scale != 1 || whole ? shown.round().toString() : _trim(shown);
    return unit == null ? s : '$s ${unit!}';
  }

  /// The PC's rules, checked here first so a mistake is shown at once. Returns the error, or null when fine.
  String? check(Object? v) {
    switch (type) {
      case 'time':
        final m = RegExp(r'^(\d{1,2}):(\d{2})$').firstMatch('${v ?? ''}'.trim());
        if (m == null || int.parse(m[1]!) > 23 || int.parse(m[2]!) > 59) return '$label: use a time like 07:30';
      case 'number' || 'range':
        if (v is! num) return '$label: needs a number';
        if ((min != null && v < min!) || (max != null && v > max!)) return '$label: ${_range()}';
      case 'pair':
        if (v is! List || v.length != 2 || v.any((x) => x is! num)) return '$label: needs two numbers';
        for (final x in v.cast<num>()) {
          if ((min != null && x < min!) || (max != null && x > max!)) return '$label: ${_range()}';
        }
      case 'select':
        if (!options.any((o) => sameValue(o.value, v))) return '$label: not one of the choices';
      case 'days':
        if (v is! List || v.any((d) => !weekDays.contains('$d'))) return '$label: pick days of the week';
      case 'text':
        if ('${v ?? ''}'.length > 300) return '$label: too long';
    }
    return null;
  }

  String _range() {
    final lo = show(min);
    return '${unit == null ? lo : lo.replaceFirst(' $unit', '')} to ${show(max)}';
  }

  /// The option chosen for [v], matched the way the PC does (as text, so 1 and "1" are the same).
  SettingOption? optionFor(Object? v) {
    for (final o in options) {
      if (sameValue(o.value, v)) return o;
    }
    return null;
  }
}

class SettingGroup {
  SettingGroup({required this.id, required this.page, required this.title, required this.icon, required this.fields});

  factory SettingGroup.fromMap(Map m) => SettingGroup(
        id: '${m['id']}',
        page: '${m['page'] ?? m['id']}',
        title: '${m['title'] ?? m['id']}',
        icon: '${m['icon'] ?? ''}',
        fields: [for (final f in (m['fields'] as List? ?? const [])) if (f is Map) SettingField.fromMap(f)],
      );

  final String id, page, title, icon;
  final List<SettingField> fields;

  SettingGroup withFields(List<SettingField> f) => SettingGroup(id: id, page: page, title: title, icon: icon, fields: f);
}

List<SettingGroup> parseSchema(Object? raw) =>
    [for (final g in (raw as List? ?? const [])) if (g is Map) SettingGroup.fromMap(g)];

/// The groups and fields that match [query] (label, hint, unit or group title), case-insensitive.
List<SettingGroup> searchSchema(List<SettingGroup> groups, String query) {
  final q = query.trim().toLowerCase();
  if (q.isEmpty) return groups;
  return [
    for (final g in groups)
      if (g.title.toLowerCase().contains(q))
        g
      else if (g.fields.where((f) => [f.label, f.hint ?? '', f.unit ?? '', f.key].any((s) => s.toLowerCase().contains(q)))
          case final hits when hits.isNotEmpty)
        g.withFields(hits.toList()),
  ];
}

/// Two setting values are the same when they read the same as text (true == true, 1 == "1").
bool sameValue(Object? a, Object? b) => '$a' == '$b';

/// The days in Monday-first order, without repeats.
List<String> orderDays(Iterable<String> days) => [for (final d in weekDays) if (days.contains(d)) d];

String _trim(num n) {
  final s = n.toStringAsFixed(2);
  return s.contains('.') ? s.replaceFirst(RegExp(r'\.?0+$'), '') : s;
}
