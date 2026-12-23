import 'package:intl/intl.dart';
import 'package:material_ui/material_ui.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

import '../pc_link.dart';
import '../planner.dart';
import '../theme.dart';
import 'kit.dart';

/// Reminders shared with Freddy on the PC. The phone rings them itself, so they work with the PC off.
class RemindersTab extends StatefulWidget {
  const RemindersTab({super.key});

  @override
  State<RemindersTab> createState() => _RemindersTabState();
}

class _RemindersTabState extends State<RemindersTab> {
  final _db = Supabase.instance.client;
  late final _stream = liveStream(() => _db.from('reminders').stream(primaryKey: ['id']).order('due_at'));
  String? _lastSig;

  Future<void> _setStatus(String id, String status) async {
    try {
      await _db.from('reminders').update({'status': status}).eq('id', id);
    } catch (e) {
      _toast('Could not save: $e');
    }
  }

  void _toast(String s) {
    if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(s)));
  }

  Future<void> _add() async {
    final text = TextEditingController();
    final now = DateTime.now();
    var due = DateTime(now.year, now.month, now.day, now.hour + 1);
    final ok = await showDialog<bool>(
      context: context,
      builder: (context) => StatefulBuilder(builder: (context, setLocal) {
        return AlertDialog(
          title: const Text('New reminder'),
          content: Column(mainAxisSize: MainAxisSize.min, children: [
            TextField(controller: text, autofocus: true, decoration: const InputDecoration(labelText: 'What')),
            const SizedBox(height: 12),
            Row(children: [
              TextButton(
                onPressed: () async {
                  final d = await showDatePicker(
                      context: context, initialDate: due, firstDate: now, lastDate: now.add(const Duration(days: 365)));
                  if (d != null) setLocal(() => due = DateTime(d.year, d.month, d.day, due.hour, due.minute));
                },
                child: Text(DateFormat('EEE d MMM').format(due)),
              ),
              TextButton(
                onPressed: () async {
                  final t = await showTimePicker(context: context, initialTime: TimeOfDay.fromDateTime(due));
                  if (t != null) setLocal(() => due = DateTime(due.year, due.month, due.day, t.hour, t.minute));
                },
                child: Text(DateFormat.Hm().format(due)),
              ),
            ]),
          ]),
          actions: [
            TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('Add')),
          ],
        );
      }),
    );
    if (ok != true || text.text.trim().isEmpty) return;
    try {
      await _db.from('reminders').insert(
          {'text': text.text.trim(), 'due_at': due.toUtc().toIso8601String(), 'source': 'phone'});
    } catch (e) {
      _toast('Could not save: $e');
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return Scaffold(
      floatingActionButton: FloatingActionButton.extended(
          onPressed: _add, icon: const Icon(Icons.add), label: const Text('Reminder')),
      body: StreamBuilder<List<Map<String, dynamic>>>(
        stream: _stream,
        builder: (context, snap) {
          if (snap.hasError) return Center(child: Text('${snap.error}'));
          if (!snap.hasData) return const Center(child: CircularProgressIndicator());
          final all = snap.data!;
          // Keep the phone's notifications in step with every change.
          final sig = all.map((r) => '${r['id']}${r['status']}${r['due_at']}').join();
          if (sig != _lastSig) {
            _lastSig = sig;
            Planner.scheduleReminders(all);
          }
          final cutoff = DateTime.now().subtract(const Duration(days: 1));
          final shown = all.where((r) {
            final due = DateTime.parse(r['due_at'] as String).toLocal();
            return r['status'] == 'pending' || (r['status'] == 'sent' && due.isAfter(cutoff));
          }).toList();
          if (shown.isEmpty) {
            return Center(
                child: Padding(
              padding: const EdgeInsets.all(24),
              child: Column(mainAxisSize: MainAxisSize.min, children: [
                Icon(Icons.task_alt, size: 40, color: p.muted),
                const SizedBox(height: 10),
                Text('Nothing to remember.', style: TextStyle(color: p.ink2, fontSize: 16)),
                const SizedBox(height: 4),
                Text('Add one here, or tell Freddy in Chat.', style: TextStyle(color: p.muted)),
              ]),
            ));
          }
          final now = DateTime.now();
          final endOfToday = DateTime(now.year, now.month, now.day + 1);
          DateTime due(Map r) => DateTime.parse(r['due_at'] as String).toLocal();
          final groups = <(String, List<Map<String, dynamic>>)>[
            ('Earlier', shown.where((r) => due(r).isBefore(now)).toList()),
            ('Today', shown.where((r) => !due(r).isBefore(now) && due(r).isBefore(endOfToday)).toList()),
            ('Later', shown.where((r) => !due(r).isBefore(endOfToday)).toList()),
          ];
          return ListView(
            padding: const EdgeInsets.fromLTRB(12, 4, 12, 96),
            children: [
              for (final (title, rows) in groups)
                if (rows.isNotEmpty)
                  Section(
                    title: title,
                    trailing: Text('${rows.length}', style: TextStyle(color: p.muted, fontSize: 12)),
                    padding: const EdgeInsets.fromLTRB(8, 12, 8, 6),
                    children: [
                      for (final r in rows)
                        Dismissible(
                          key: ValueKey(r['id']),
                          background: Container(
                            alignment: Alignment.centerRight,
                            padding: const EdgeInsets.only(right: 16),
                            decoration: BoxDecoration(color: p.bad.withValues(alpha: .15), borderRadius: BorderRadius.circular(8)),
                            child: Icon(Icons.delete_outline, color: p.bad),
                          ),
                          onDismissed: (_) => _setStatus(r['id'] as String, 'cancelled'),
                          child: CheckboxListTile(
                            value: false,
                            dense: true,
                            contentPadding: const EdgeInsets.symmetric(horizontal: 4),
                            onChanged: (_) => _setStatus(r['id'] as String, 'done'),
                            title: Text(r['text'] as String, style: TextStyle(fontSize: 15, color: p.ink)),
                            subtitle: Text(_when(due(r)) + (r['status'] == 'sent' ? ' · rang' : ''),
                                style: TextStyle(color: due(r).isBefore(now) ? p.warn : p.muted)),
                            controlAffinity: ListTileControlAffinity.leading,
                          ),
                        ),
                    ],
                  ),
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text('Tick to finish, swipe to cancel. The phone rings them even with the PC off.',
                    textAlign: TextAlign.center, style: TextStyle(fontSize: 12, color: p.muted)),
              ),
            ],
          );
        },
      ),
    );
  }

  String _when(DateTime d) {
    final now = DateTime.now();
    final today = DateTime(now.year, now.month, now.day);
    final day = DateTime(d.year, d.month, d.day);
    final hm = DateFormat.Hm().format(d);
    if (day == today) return 'Today $hm';
    if (day == today.add(const Duration(days: 1))) return 'Tomorrow $hm';
    return '${DateFormat('EEE d MMM').format(d)} $hm';
  }
}
