import 'package:flutter_test/flutter_test.dart';
import 'package:freddy_phone/remote.dart';

void main() {
  group('wake phrase', () {
    test('a phrase that starts with Freddy gives the command after it', () {
      expect(afterWakeWord('Freddy what reminders do I have'), 'what reminders do I have');
      expect(afterWakeWord('freddie, turn the lights off'), 'turn the lights off');
      expect(afterWakeWord('Hey Freddy: what time is it'), 'what time is it');
      expect(afterWakeWord('FREDY. list'), 'list');
      expect(afterWakeWord('ok fready lights on'), 'lights on');
    });

    test('a bare Freddy is an empty command', () {
      expect(afterWakeWord('Freddy'), '');
      expect(afterWakeWord('freddy?'), '');
    });

    test('phrases not for Freddy are ignored', () {
      expect(afterWakeWord('what reminders do I have'), isNull);
      expect(afterWakeWord('I told my brother about freddy yesterday'), isNull);   // too late in the phrase
      expect(afterWakeWord('Fredrick said hi'), isNull);                            // whole words only
      expect(afterWakeWord(''), isNull);
    });

    test('hold-to-talk strips a leading Freddy and keeps everything else', () {
      expect(stripWakeWord('Freddy what is my workout'), 'what is my workout');
      expect(stripWakeWord('  what is my workout '), 'what is my workout');
    });
  });

  test('voice and cloud command args', () {
    expect(voiceArgs('Freddy, what reminders do I have'), {'text': 'what reminders do I have'});
    expect(voiceArgs('list'), {'text': 'list'});
    expect(cloudArgs(true), {'seconds': 60});
    expect(cloudArgs(false), {'on': false});
    expect(cloudRenew < const Duration(seconds: 60), isTrue);
  });

  test('stream quality messages', () {
    expect(StreamQuality.low.message, {'fps': 4, 'width': 320, 'quality': 70});
    expect(StreamQuality.normal.message, {'fps': 8, 'width': 640, 'quality': 70});
    expect(StreamQuality.high.message, {'fps': 12, 'width': 960, 'quality': 80});
  });

  group('socket addresses', () {
    test('the token is added to each LAN address', () {
      final urls = socketUrls(['ws://192.168.68.106:8766/camera'], 'a b&c');
      expect(urls, hasLength(1));
      expect(urls.first.host, '192.168.68.106');
      expect(urls.first.port, 8766);
      expect(urls.first.path, '/camera');
      expect(urls.first.queryParameters['t'], 'a b&c');
    });

    test('plain ws:// only to private addresses', () {
      final urls = socketUrls([
        'ws://10.0.0.5:8766/camera',
        'ws://172.20.1.2:8766/camera',
        'ws://8.8.8.8:8766/camera',
        'ws://example.com:8766/camera',
        'wss://example.com/camera',
        'http://192.168.1.2/camera',
        'not a url',
      ], 'k');
      expect([for (final u in urls) u.host], ['10.0.0.5', '172.20.1.2', 'example.com']);
      expect(urls.last.scheme, 'wss');
    });

    test('private host check', () {
      expect(isPrivateHost('192.168.68.106'), isTrue);
      expect(isPrivateHost('172.15.0.1'), isFalse);
      expect(isPrivateHost('172.31.255.1'), isTrue);
      expect(isPrivateHost('freddy-pc.local'), isTrue);
      expect(isPrivateHost('100.101.5.9'), isTrue);         // Tailscale
      expect(isPrivateHost('100.63.0.1'), isFalse);
      expect(isPrivateHost('100.128.0.1'), isFalse);
      expect(isPrivateHost('1.2.3'), isFalse);
    });

    test('remote info from pc_state', () {
      final r = RemoteInfo({
        'lan': ['ws://192.168.68.106:8766/camera'],
        'token': 'tok',
        'camera': true,
        'cloud': false,
        'cloud_fps': 2,
      });
      expect(r.urls.single.queryParameters['t'], 'tok');
      expect(r.cloudAllowed, isFalse);
      expect(RemoteInfo({'lan': ['ws://192.168.68.106:8766/camera'], 'camera': false, 'token': 't'}).urls, isEmpty);
      expect(RemoteInfo(const {}).urls, isEmpty);
    });
  });

  test('camera status line', () {
    expect(cameraLine({'alarm': 'ringing', 'paused': true}), 'Alarm ringing on the PC');
    expect(cameraLine({'paused': true}), 'Camera paused');
    expect(cameraLine({'quiet': true}), startsWith('Night quiet'));
    expect(cameraLine({'present': true, 'camera': 'watching'}), 'You are at the desk');
    expect(cameraLine({'camera': 'watching'}), 'Watching the desk');
    expect(cameraLine({'camera': 'night quiet'}), 'Night quiet');
  });

  group('voice requests that need a yes', () {
    test('overheard good night asks before starting sleep mode', () {
      expect(riskyAction('good night so save your work and get some'), 'start sleep mode');
      expect(riskyAction('Goodnight'), 'start sleep mode');
      expect(riskyAction('time for bed, going to bed now'), 'start sleep mode');
      expect(riskyAction('sleep mode on'), 'start sleep mode');
    });

    test('I am up and wake up ask before ending sleep mode', () {
      expect(riskyAction("I'm up"), 'end sleep mode');
      expect(riskyAction('im awake'), 'end sleep mode');
      expect(riskyAction('wake up'), 'end sleep mode');
    });

    test('alarm changes ask first', () {
      expect(riskyAction('snooze'), 'change an alarm');
      expect(riskyAction('stop'), 'change an alarm');
      expect(riskyAction('turn off my alarm'), 'change an alarm');
      expect(riskyAction('set an alarm for 7'), 'change an alarm');
    });

    test('ordinary questions go straight through', () {
      expect(riskyAction('what reminders do I have'), isNull);
      expect(riskyAction('when is my next alarm'), isNull);
      expect(riskyAction('turn the lights on'), isNull);
      expect(riskyAction('what is the weather'), isNull);
    });
  });
}
