import 'pc_link.dart';

/// The plain rules behind the Remote screen: wake phrase, command args, socket addresses, stream quality.
/// Kept free of Flutter so they can be unit-tested.

final _wake = RegExp(r'\b(freddy|freddie|freddi|fredy|fredi|fready)\b', caseSensitive: false);

/// What follows "Freddy" in a heard phrase. Null when the phrase does not start with the wake word (it must begin
/// within the first 12 characters, so "hey Freddy, …" counts); an empty string for a bare "Freddy".
String? afterWakeWord(String heard) {
  final m = _wake.firstMatch(heard);
  if (m == null || m.start > 12) return null;
  return heard.substring(m.end).replaceFirst(RegExp(r'^[\s,.:;!?-]+'), '').trim();
}

/// Hold-to-talk text with a leading "Freddy" taken off, if it has one.
String stripWakeWord(String heard) => afterWakeWord(heard) ?? heard.trim();

/// Args for the `voice` command.
Map<String, dynamic> voiceArgs(String heard) => {'text': stripWakeWord(heard)};

/// Phrases that could start or end sleep mode or touch an alarm. The Remote screen asks before sending these, because
/// the mic also hears a TV, a video or another person.
final _risky = <(RegExp, String)>[
  (RegExp(r'\b(good ?night|night night|sleep|bed ?time|go(ing)? to bed)\b', caseSensitive: false), 'start sleep mode'),
  (RegExp(r"\b(i'?m up|i am up|i'?m awake|i am awake|wake ?up|good morning)\b", caseSensitive: false), 'end sleep mode'),
  (
    RegExp(
      r'\b(snooze|dismiss)\b|^\s*stop\b|'
      r'\b(stop|cancel|silence|turn off|switch off|disable|skip|delete|remove|change|move|set)\b.*\balarms?\b',
      caseSensitive: false,
    ),
    'change an alarm',
  ),
];

/// What a voice request might do that needs a yes first ("start sleep mode", "end sleep mode", "change an alarm"),
/// or null when it can be sent straight away.
String? riskyAction(String text) {
  for (final (re, what) in _risky) {
    if (re.hasMatch(text)) return what;
  }
  return null;
}

/// Args for the `camera/cloud` command: keep the Supabase stream going for a minute, or stop it.
Map<String, dynamic> cloudArgs(bool on) => on ? {'seconds': 60} : {'on': false};

/// How often the Supabase stream is renewed while the screen is open (it runs for 60 s per request).
const cloudRenew = Duration(seconds: 45);

enum StreamQuality {
  low('Low', 320, 4),
  normal('Normal', 640, 8),
  high('High', 960, 12);

  const StreamQuality(this.label, this.width, this.fps);
  final String label;
  final int width, fps;

  /// The socket message that sets this quality.
  Map<String, dynamic> get message => {'fps': fps, 'width': width, 'quality': this == high ? 80 : 70};
}

/// True for loopback, private LAN and Tailscale addresses (10/8, 172.16/12, 192.168/16, 100.64/10, and `.local`
/// names). Tailscale traffic is encrypted end to end, so ws:// to a 100.64/10 address does not leave the token in
/// the clear either.
bool isPrivateHost(String host) {
  if (host == 'localhost' || host.endsWith('.local')) return true;
  final p = host.split('.').map(int.tryParse).toList();
  if (p.length != 4 || p.any((x) => x == null || x < 0 || x > 255)) return false;
  final a = p[0]!, b = p[1]!;
  return a == 10 || a == 127 || (a == 192 && b == 168) || (a == 172 && b >= 16 && b <= 31) ||
      (a == 100 && b >= 64 && b <= 127);
}

/// The PC's Wi-Fi camera addresses with the token added. Only ws:// to private addresses (and any wss://) are kept:
/// the token must never leave the home network in the clear.
List<Uri> socketUrls(List<String> lan, String token) => [
      for (final u in lan)
        if (Uri.tryParse(u) case final uri?)
          if ((uri.scheme == 'ws' && isPrivateHost(uri.host)) || uri.scheme == 'wss')
            uri.replace(queryParameters: {...uri.queryParameters, 't': token}),
    ];

/// The PC's remote settings from `pc_state.state.remote`.
class RemoteInfo {
  RemoteInfo(Map<String, dynamic> r)
      : lan = [for (final u in (r['lan'] as List? ?? const [])) '$u'],
        token = r['token'] as String? ?? '',
        wifiAllowed = r['camera'] != false,
        cloudAllowed = r['cloud'] != false,
        cloudFps = (r['cloud_fps'] as num?)?.toInt() ?? 2,
        watching = (r['watching'] as num?)?.toInt() ?? 0;

  factory RemoteInfo.of(PcState s) => RemoteInfo(Map<String, dynamic>.from(s.state['remote'] as Map? ?? const {}));

  final List<String> lan;
  final String token;
  final bool wifiAllowed, cloudAllowed;
  final int cloudFps, watching;

  List<Uri> get urls => token.isEmpty || !wifiAllowed ? const [] : socketUrls(lan, token);
}

/// One line for the camera's state, from a status message (Wi-Fi or Supabase) or `pc_state`.
String cameraLine(Map<String, dynamic> st) {
  if (st['alarm'] == 'ringing') return 'Alarm ringing on the PC';
  if (st['paused'] == true) return 'Camera paused';
  if (st['quiet'] == true) return 'Night quiet: no greetings or nudges';
  if (st['present'] == true) return 'You are at the desk';
  final c = st['camera'] as String?;
  if (c == null || c.isEmpty) return 'Camera on';
  return c == 'watching' ? 'Watching the desk' : c[0].toUpperCase() + c.substring(1);
}
