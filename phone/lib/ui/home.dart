import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../pc_link.dart';
import '../theme.dart';
import 'chat.dart';
import 'freddy_settings.dart';
import 'glass.dart';
import 'home_tab.dart';
import 'kit.dart';
import 'lights.dart';
import 'reminders.dart';
import 'remote_screen.dart';
import 'settings.dart';
import 'today.dart';

/// The app shell: one live link to the PC shared by every tab, and the bottom navigation.
class Home extends StatefulWidget {
  const Home({super.key});

  @override
  State<Home> createState() => _HomeState();
}

class _HomeState extends State<Home> with WidgetsBindingObserver {
  int _tab = 0;
  final pc = ValueNotifier<PcState>(PcState.empty);
  StreamSubscription<PcState>? _sub;
  Timer? _tick;

  static const _titles = ['Freddy', 'Lights', 'Sleep', 'Reminders', 'Chat'];

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _listen();
    // Re-check "online" every 20 s even when nothing arrives, so a PC that went off shows as offline.
    _tick = Timer.periodic(const Duration(seconds: 20), (_) => pc.value = PcState(pc.value.state, pc.value.updatedAt));
  }

  void _listen() {
    _sub?.cancel();
    _sub = PcLink.state().listen((s) => pc.value = s);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) _listen();      // the websocket may have closed in the background
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _sub?.cancel();
    _tick?.cancel();
    pc.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return Scaffold(
      appBar: AppBar(
        titleSpacing: 20,
        title: Row(children: [
          if (_tab == 0) ...[
            const TeddyMark(size: 30),
            const SizedBox(width: 10),
          ],
          Text(_titles[_tab]),
        ]),
        actions: [
          ValueListenableBuilder(
            valueListenable: pc,
            builder: (context, s, _) => Padding(
              padding: const EdgeInsets.only(right: 4),
              child: Tooltip(
                message: s.online ? 'PC online' : 'PC offline',
                child: Icon(Icons.circle, size: 10, color: s.online ? p.good : p.bad),
              ),
            ),
          ),
          IconButton(
            tooltip: 'Remote: camera and voice',
            icon: const Icon(Icons.videocam_outlined),
            onPressed: () => Navigator.push(context, MaterialPageRoute(builder: (_) => RemoteScreen(pc: pc))),
          ),
          const ThemeButton(),
          IconButton(
            tooltip: 'Settings',
            icon: const Icon(Icons.tune),
            onPressed: () => Navigator.push(context, MaterialPageRoute(builder: (_) => SettingsScreen(pc: pc))),
          ),
          const SizedBox(width: 6),
        ],
      ),
      body: IndexedStack(index: _tab, children: [
        HomeTab(pc: pc, openTab: (i) => setState(() => _tab = i)),
        LightsTab(pc: pc),
        TodayTab(pc: pc),
        const RemindersTab(),
        const ChatTab(),
      ]),
      bottomNavigationBar: GlassBar(
          child: NavigationBar(
        selectedIndex: _tab,
        onDestinationSelected: (i) => setState(() => _tab = i),
        destinations: const [
          NavigationDestination(
              icon: Icon(Icons.space_dashboard_outlined), selectedIcon: Icon(Icons.space_dashboard), label: 'Home'),
          NavigationDestination(icon: Icon(Icons.lightbulb_outline), selectedIcon: Icon(Icons.lightbulb), label: 'Lights'),
          NavigationDestination(icon: Icon(Icons.bedtime_outlined), selectedIcon: Icon(Icons.bedtime), label: 'Sleep'),
          NavigationDestination(icon: Icon(Icons.checklist), label: 'Reminders'),
          NavigationDestination(
              icon: Icon(Icons.chat_bubble_outline), selectedIcon: Icon(Icons.chat_bubble), label: 'Chat'),
        ],
      )),
    );
  }
}
