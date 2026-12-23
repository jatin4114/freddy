import 'package:intl/intl.dart';
import 'package:material_ui/material_ui.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

import '../pc_link.dart';
import '../theme.dart';
import '../voice.dart';

/// Talk to Freddy on the PC: the same things you type in ntfy ("remind me in 20 min to drink water",
/// "alarm 6:30", "list", "stop"). Freddy's good-night and morning lines show up here too.
class ChatTab extends StatefulWidget {
  const ChatTab({super.key});

  @override
  State<ChatTab> createState() => _ChatTabState();
}

class _ChatTabState extends State<ChatTab> {
  final _db = Supabase.instance.client;
  late final _stream =
      liveStream(() => _db.from('messages').stream(primaryKey: ['id']).order('id', ascending: false).limit(100));
  final _text = TextEditingController();
  bool _dictating = false;

  @override
  void dispose() {
    if (_dictating) Voice.stopAll();
    super.dispose();
  }

  /// Dictates into the text box; you still check it and press send.
  Future<void> _dictate() async {
    if (_dictating) {
      await Voice.finish();
      return;
    }
    final before = _text.text.trim();
    String join(String t) => before.isEmpty ? t : '$before $t';
    setState(() => _dictating = true);
    final heard = await Voice.listen(
      listenFor: const Duration(seconds: 45),
      pauseFor: const Duration(seconds: 4),
      onPartial: (t) {
        if (mounted && _dictating) _text.text = join(t);
      },
    );
    if (!mounted) return;
    setState(() => _dictating = false);
    if (heard.isNotEmpty) {
      _text.text = join(heard);
      _text.selection = TextSelection.collapsed(offset: _text.text.length);
    } else if (Voice.lastError != null && Voice.lastError != 'error_no_match') {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Could not hear that (${Voice.lastError}).')));
    }
  }

  Future<void> _send([String? preset]) async {
    final text = (preset ?? _text.text).trim();
    if (text.isEmpty) return;
    _text.clear();
    try {
      await ensureFreshSession();
      await _db.from('messages').insert({'sender': 'me', 'text': text});
    } catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Not sent: $e')));
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return Column(children: [
      Expanded(
        child: StreamBuilder<List<Map<String, dynamic>>>(
          stream: _stream,
          builder: (context, snap) {
            if (snap.hasError) return Center(child: Text('${snap.error}'));
            final msgs = snap.data ?? [];
            if (msgs.isEmpty) {
              return Center(
                  child: Padding(
                padding: const EdgeInsets.all(24),
                child: Column(mainAxisSize: MainAxisSize.min, children: [
                  Icon(Icons.forum_outlined, size: 40, color: p.muted),
                  const SizedBox(height: 10),
                  Text('Say hi to Freddy.', style: TextStyle(color: p.ink2, fontSize: 16)),
                ]),
              ));
            }
            // Thinking only for a fresh question: an old unanswered one means the PC was off.
            final waiting = msgs.first['sender'] == 'me' &&
                DateTime.now().difference(DateTime.parse(msgs.first['created_at'] as String)) < const Duration(seconds: 90);
            return ListView.builder(
              reverse: true,
              padding: const EdgeInsets.all(12),
              itemCount: msgs.length + (waiting ? 1 : 0),
              itemBuilder: (context, i) {
                if (waiting && i == 0) {
                  return Padding(
                      padding: const EdgeInsets.fromLTRB(4, 8, 4, 4),
                      child: Row(children: [
                        SizedBox(width: 12, height: 12, child: CircularProgressIndicator(strokeWidth: 1.6, color: p.muted)),
                        const SizedBox(width: 8),
                        Text('Freddy is thinking…', style: TextStyle(fontSize: 12.5, color: p.muted)),
                      ]));
                }
                final m = msgs[i - (waiting ? 1 : 0)];
                final mine = m['sender'] == 'me';
                final at = DateTime.parse(m['created_at'] as String).toLocal();
                return Align(
                  alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
                  child: Container(
                    margin: const EdgeInsets.symmetric(vertical: 4),
                    padding: const EdgeInsets.fromLTRB(14, 10, 14, 8),
                    constraints: BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.8),
                    decoration: BoxDecoration(
                      color: mine ? p.accent : p.panel,
                      border: mine ? null : Border.all(color: p.line),
                      borderRadius: BorderRadius.only(
                        topLeft: const Radius.circular(16),
                        topRight: const Radius.circular(16),
                        bottomLeft: Radius.circular(mine ? 16 : 4),
                        bottomRight: Radius.circular(mine ? 4 : 16),
                      ),
                    ),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
                      Align(
                        alignment: Alignment.centerLeft,
                        child: Text(m['text'] as String,
                            style: TextStyle(color: mine ? p.accentInk : p.ink, fontSize: 15, height: 1.3)),
                      ),
                      const SizedBox(height: 4),
                      Text(DateFormat('EEE HH:mm').format(at),
                          style: TextStyle(fontSize: 10.5, color: mine ? p.accentInk.withValues(alpha: .65) : p.muted)),
                    ]),
                  ),
                );
              },
            );
          },
        ),
      ),
      SizedBox(
        height: 40,
        child: ListView(
          scrollDirection: Axis.horizontal,
          padding: const EdgeInsets.symmetric(horizontal: 12),
          children: [
            for (final q in const ['list', "what's my workout?", 'remind me in 20 min to drink water', 'alarm 8:00'])
              Padding(
                padding: const EdgeInsets.only(right: 6),
                child: ActionChip(
                  label: Text(q, style: TextStyle(fontSize: 12.5, color: p.ink2)),
                  backgroundColor: p.panel,
                  side: BorderSide(color: p.line),
                  shape: const StadiumBorder(),
                  onPressed: () => q.startsWith('remind') || q.startsWith('alarm')
                      ? _text.text = q
                      : _send(q),
                ),
              ),
          ],
        ),
      ),
      SafeArea(
        top: false,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(12, 6, 12, 10),
          child: Row(children: [
            Expanded(
              child: TextField(
                controller: _text,
                textInputAction: TextInputAction.send,
                minLines: 1,
                maxLines: 4,
                onSubmitted: (_) => _send(),
                decoration: InputDecoration(
                  hintText: _dictating ? 'Listening…' : 'Message Freddy',
                  suffixIcon: IconButton(
                    tooltip: _dictating ? 'Stop dictating' : 'Dictate',
                    onPressed: _dictate,
                    icon: Icon(_dictating ? Icons.stop_circle_outlined : Icons.mic_none, color: _dictating ? p.bad : p.muted),
                  ),
                  contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
                  border: OutlineInputBorder(borderRadius: BorderRadius.circular(24), borderSide: BorderSide(color: p.line)),
                  enabledBorder:
                      OutlineInputBorder(borderRadius: BorderRadius.circular(24), borderSide: BorderSide(color: p.line)),
                  focusedBorder:
                      OutlineInputBorder(borderRadius: BorderRadius.circular(24), borderSide: BorderSide(color: p.accent)),
                ),
              ),
            ),
            const SizedBox(width: 8),
            IconButton.filled(
              onPressed: _send,
              style: IconButton.styleFrom(backgroundColor: p.accent, foregroundColor: p.accentInk, fixedSize: const Size(46, 46)),
              icon: const Icon(Icons.arrow_upward),
            ),
          ]),
        ),
      ),
    ]);
  }
}
