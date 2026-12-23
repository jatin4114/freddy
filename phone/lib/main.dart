import 'dart:async';
import 'dart:convert';

import 'package:alarm/alarm.dart';
import 'package:alarm/utils/alarm_set.dart';
import 'package:android_alarm_manager_plus/android_alarm_manager_plus.dart';
import 'package:material_ui/material_ui.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

import 'config.dart';
import 'phone_api.dart';
import 'planner.dart';
import 'theme.dart';
import 'ui/glass.dart';
import 'ui/home.dart';
import 'ui/ring.dart';
import 'ui/sign_in.dart';

final navigatorKey = GlobalKey<NavigatorState>();

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await Supabase.initialize(url: supabaseUrl, publishableKey: supabasePublishableKey);
  await AndroidAlarmManager.initialize();
  await Planner.init();
  await ThemeController.load();
  if (await PhoneApi.key() != null) await startBackground();
  runApp(const FreddyApp());
}

/// The hourly sync, and a first sync now. Called at start and right after signing in.
Future<void> startBackground() async {
  await AndroidAlarmManager.periodic(const Duration(hours: 1), periodicSyncId, periodicSync,
      allowWhileIdle: true, rescheduleOnReboot: true);
  unawaited(Planner.sync());
}

class FreddyApp extends StatefulWidget {
  const FreddyApp({super.key});

  @override
  State<FreddyApp> createState() => _FreddyAppState();
}

class _FreddyAppState extends State<FreddyApp> with WidgetsBindingObserver {
  StreamSubscription<AlarmSet>? _ringing;
  final _seen = <int>{};

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _ringing = Alarm.ringing.listen(_onRinging);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _ringing?.cancel();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      // checkAlarm re-arms what this isolate's cache remembers; the sync then cancels what is no longer needed.
      Alarm.checkAlarm().then((_) => PhoneApi.key()).then((k) async {
        if (k != null) await Planner.sync();
      });
    }
  }

  /// Shows the ring screen, and tells Freddy when the phone alarm rang or was stopped from the notification.
  Future<void> _onRinging(AlarmSet set) async {
    for (final a in set.alarms) {
      if (_seen.add(a.id)) {
        final p = payloadOf(a);
        if (p.test != true) unawaited(PhoneApi.alarm(p.date, 'rang').catchError((_) {}));
        navigatorKey.currentState?.push(MaterialPageRoute(builder: (_) => RingScreen(alarm: a)));
      }
    }
    for (final id in _seen.toList()) {
      if (set.alarms.any((a) => a.id == id)) continue;
      _seen.remove(id);
      if (RingScreen.handled.remove(id)) continue;          // the ring screen already reported it
      // Stopped or snoozed from the notification buttons.
      final again = await Alarm.getAlarm(id);
      final date = again != null ? payloadOf(again).date : ymd(DateTime.now());
      if (id != testAlarmId) {
        unawaited(PhoneApi.alarm(date, again != null ? 'snoozed' : 'stopped').catchError((_) {}));
      }
      RingScreen.closeIfOpen(id);
    }
  }

  @override
  Widget build(BuildContext context) {
    return ValueListenableBuilder(
      valueListenable: ThemeController.mode,
      builder: (context, mode, _) => MaterialApp(
        title: 'Freddy',
        navigatorKey: navigatorKey,
        debugShowCheckedModeBanner: false,
        theme: freddyTheme(Brightness.light),
        darkTheme: freddyTheme(Brightness.dark),
        themeMode: mode,
        builder: (context, child) => OrbBackground(child: child ?? const SizedBox()),   // glass needs something behind it
        home: const Gate(),
      ),
    );
  }
}

({String date, bool? test}) payloadOf(AlarmSettings a) {
  try {
    final m = jsonDecode(a.payload ?? '{}') as Map;
    return (date: m['date'] as String? ?? ymd(a.dateTime), test: m['test'] as bool?);
  } catch (_) {
    return (date: ymd(a.dateTime), test: null);
  }
}

/// Signed in and linked: home. Otherwise: sign-in.
class Gate extends StatefulWidget {
  const Gate({super.key});

  @override
  State<Gate> createState() => _GateState();
}

class _GateState extends State<Gate> {
  bool? _linked;

  @override
  void initState() {
    super.initState();
    _check();
  }

  Future<void> _check() async {
    final linked = Supabase.instance.client.auth.currentSession != null && await PhoneApi.key() != null;
    if (mounted) setState(() => _linked = linked);
  }

  @override
  Widget build(BuildContext context) {
    if (_linked == null) return const Scaffold(body: Center(child: CircularProgressIndicator()));
    if (_linked!) return const Home();
    return SignInScreen(onDone: () async {
      await startBackground();
      await _check();
    });
  }
}
