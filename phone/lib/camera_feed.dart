import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:supabase_flutter/supabase_flutter.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

import 'pc_link.dart';
import 'remote.dart';

enum FeedMode { off, connecting, wifi, cloud }

/// The PC's live camera: the Wi-Fi socket when the phone is home, otherwise frames over a private Supabase
/// Realtime channel. Only runs while the Remote screen is visible; [stop] closes everything.
class CameraFeed {
  final frame = ValueNotifier<Uint8List?>(null);
  final status = ValueNotifier<Map<String, dynamic>>(const {});
  final mode = ValueNotifier<FeedMode>(FeedMode.off);
  final error = ValueNotifier<String?>(null);
  final paused = ValueNotifier<bool>(false);          // this stream only, not the camera

  RemoteInfo? _info;
  bool _cloudOnly = false;
  StreamQuality _quality = StreamQuality.normal;
  int _gen = 0;                                        // a newer start() or stop() makes older work give up
  WebSocketChannel? _ws;
  StreamSubscription? _wsSub;
  RealtimeChannel? _ch;
  Timer? _renew, _retry;

  /// The PC's addresses can change while the screen is open; the next (re)connect uses these.
  void update(RemoteInfo info) => _info = info;

  Future<void> start(RemoteInfo info, {required bool cloudOnly, required StreamQuality quality}) async {
    await _close();
    final g = ++_gen;
    _info = info;
    _cloudOnly = cloudOnly;
    _quality = quality;
    paused.value = false;
    error.value = null;
    mode.value = FeedMode.connecting;

    if (!cloudOnly) {
      if (info.urls.isEmpty && info.wifiAllowed) error.value = 'The PC has not shared a Wi-Fi address yet.';
      for (final url in info.urls) {
        WebSocketChannel? ws;
        try {
          ws = WebSocketChannel.connect(url);
          await ws.ready.timeout(const Duration(seconds: 3));
          if (g != _gen) {
            unawaited(ws.sink.close());
            return;
          }
          _ws = ws;
          _wsSub = ws.stream.listen(_onSocket, onDone: () => _lost(g), onError: (_) => _lost(g));
          ws.sink.add(jsonEncode(quality.message));
          error.value = null;
          mode.value = FeedMode.wifi;
          return;
        } catch (e) {
          unawaited(ws?.sink.close());
          error.value = socketError(e);
        }
      }
    }
    if (g != _gen) return;
    if (!info.cloudAllowed) {
      mode.value = FeedMode.off;
      error.value ??= 'Streaming away from home is switched off on the PC.';
      return;
    }
    await _startCloud(g);
  }

  Future<void> stop() async {
    _gen++;
    await _close();
    mode.value = FeedMode.off;
  }

  /// Pauses or resumes this stream (the camera keeps watching).
  Future<void> pause(bool p) async {
    paused.value = p;
    switch (mode.value) {
      case FeedMode.wifi:
        _send({'pause': p});
      case FeedMode.cloud:
        _renew?.cancel();
        if (p) {
          await PcLink.run('camera/cloud', cloudArgs(false));
        } else {
          await PcLink.run('camera/cloud', cloudArgs(true));
          _renew = Timer.periodic(cloudRenew, (_) => PcLink.run('camera/cloud', cloudArgs(true)));
        }
      default:
    }
  }

  /// Pauses or resumes Freddy's camera itself. Returns an error message, or null.
  Future<String?> setCameraPaused(bool p) async {
    if (mode.value == FeedMode.wifi && _ws != null) {
      _send({'camera_paused': p});
      return null;
    }
    final r = await PcLink.run('settings', {'camera_paused': p});
    return r['ok'] == false ? (r['error'] as String? ?? 'That did not work.') : null;
  }

  void setQuality(StreamQuality q) {
    _quality = q;
    if (mode.value == FeedMode.wifi) _send(q.message);
  }

  // ---- Wi-Fi --------------------------------------------------------------------------------------------------

  void _send(Map<String, dynamic> m) {
    try {
      _ws?.sink.add(jsonEncode(m));
    } catch (_) {}
  }

  void _onSocket(dynamic msg) {
    if (msg is Uint8List) {
      frame.value = msg;
    } else if (msg is List<int>) {
      frame.value = Uint8List.fromList(msg);
    } else if (msg is String) {
      try {
        final m = Map<String, dynamic>.from(jsonDecode(msg) as Map);
        if (m['type'] == 'status') status.value = m;
      } catch (_) {}
    }
  }

  /// The socket dropped: try again in 3 s (Wi-Fi first, then Supabase).
  void _lost(int g) {
    if (g != _gen) return;
    mode.value = FeedMode.connecting;
    _retry?.cancel();
    _retry = Timer(const Duration(seconds: 3), () {
      if (g == _gen && _info != null) start(_info!, cloudOnly: _cloudOnly, quality: _quality);
    });
  }

  // ---- Supabase -----------------------------------------------------------------------------------------------

  Future<void> _startCloud(int g) async {
    await ensureFreshSession();
    if (g != _gen) return;
    final ch = Supabase.instance.client.channel('freddy-cam', opts: const RealtimeChannelConfig(private: true));
    ch
        .onBroadcast(
            event: 'frame',
            callback: (p) {
              final jpg = _inner(p)['jpg'];
              if (jpg is String && !paused.value) {
                try {
                  frame.value = base64Decode(jpg);
                } catch (_) {}
              }
            })
        .onBroadcast(event: 'status', callback: (p) => status.value = _inner(p))
        .subscribe((st, err) {
      if (g != _gen) return;
      if (st == RealtimeSubscribeStatus.channelError || st == RealtimeSubscribeStatus.timedOut) {
        error.value = 'Supabase stream: ${err ?? st.name}';
      }
    });
    _ch = ch;
    final r = await PcLink.run('camera/cloud', cloudArgs(true));
    if (g != _gen) return;
    if (r['ok'] == false) {
      error.value = r['error'] as String? ?? 'The PC did not start the stream.';
      await _close();
      mode.value = FeedMode.off;
      return;
    }
    status.value = {...status.value, ...r};
    mode.value = FeedMode.cloud;
    _renew = Timer.periodic(cloudRenew, (_) => PcLink.run('camera/cloud', cloudArgs(true)));
  }

  /// Broadcast callbacks get `{event, payload, type}`; older clients pass the payload itself.
  static Map<String, dynamic> _inner(Map<String, dynamic> m) =>
      m['payload'] is Map ? Map<String, dynamic>.from(m['payload'] as Map) : m;

  Future<void> _close() async {
    _retry?.cancel();
    final wasCloud = _ch != null && mode.value == FeedMode.cloud;
    _renew?.cancel();
    _renew = null;
    final sub = _wsSub, ws = _ws, ch = _ch;
    _wsSub = null;
    _ws = null;
    _ch = null;
    await sub?.cancel();
    unawaited(ws?.sink.close());
    if (ch != null) unawaited(Supabase.instance.client.removeChannel(ch));
    if (wasCloud && !paused.value) unawaited(PcLink.run('camera/cloud', cloudArgs(false)));
  }

  /// Closes the socket and tells the PC to stop the cloud stream. The notifiers are left to the garbage collector,
  /// because the close finishes after the screen is gone.
  void dispose() {
    _gen++;
    unawaited(_close());
  }
}

/// A short reason the Wi-Fi socket failed.
String socketError(Object e) {
  final s = '$e';
  if (e is TimeoutException) return 'The PC did not answer on Wi-Fi (not on the same network?).';
  if (s.contains('403')) return 'The PC refused the camera key (403).';
  if (s.contains('423')) return 'The Wi-Fi stream is switched off on the PC (423).';
  if (s.contains('Insecure') || s.contains('Cleartext')) return 'Android blocked the plain ws:// connection.';
  final short = s.replaceFirst(RegExp(r'^\w*Exception:\s*'), '');
  return 'Wi-Fi: ${short.length > 90 ? '${short.substring(0, 90)}…' : short}';
}
