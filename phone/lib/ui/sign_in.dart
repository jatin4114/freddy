import 'package:material_ui/material_ui.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

import '../phone_api.dart';
import 'kit.dart';

/// Sign in once with the code from Freddy's dashboard on the PC (no email is sent).
class SignInScreen extends StatefulWidget {
  const SignInScreen({super.key, required this.onDone});

  final Future<void> Function() onDone;

  @override
  State<SignInScreen> createState() => _SignInScreenState();
}

class _SignInScreenState extends State<SignInScreen> {
  final _email = TextEditingController();
  final _code = TextEditingController();
  String? _error;
  bool _busy = false;

  Future<void> _signIn() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    final client = Supabase.instance.client;
    try {
      final email = _email.text.trim().toLowerCase();
      final code = _code.text.trim();
      try {
        await client.auth.verifyOTP(email: email, token: code, type: OtpType.magiclink);
      } on AuthException {
        await client.auth.verifyOTP(email: email, token: code, type: OtpType.email);
      }
      // A random key for this phone, so the alarm check works without the login session.
      final key = PhoneApi.newKey();
      await client.rpc('register_phone', params: {'p_key': key, 'p_name': 'Samsung phone'});
      await PhoneApi.prefs.setString('phone_key', key);
      await widget.onDone();
    } catch (e) {
      setState(() => _error = e is AuthException ? e.message : '$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Scaffold(
      body: SafeArea(
        child: ListView(padding: const EdgeInsets.all(24), children: [
          const SizedBox(height: 48),
          const Align(alignment: Alignment.centerLeft, child: TeddyMark(size: 72)),
          const SizedBox(height: 20),
          Text('Freddy', style: t.displaySmall?.copyWith(fontWeight: FontWeight.w700)),
          const SizedBox(height: 8),
          Text('On the PC, open Freddy\'s dashboard (127.0.0.1:8765), find "Freddy phone app", type your email '
              'and press "Get sign-in code". Then type the same email and the code here.',
              style: t.bodyMedium),
          const SizedBox(height: 24),
          TextField(
              controller: _email,
              keyboardType: TextInputType.emailAddress,
              autofillHints: const [AutofillHints.email],
              decoration: const InputDecoration(labelText: 'Email', border: OutlineInputBorder())),
          const SizedBox(height: 12),
          TextField(
              controller: _code,
              keyboardType: TextInputType.number,
              decoration: const InputDecoration(labelText: 'Sign-in code', border: OutlineInputBorder())),
          const SizedBox(height: 16),
          if (_error != null) Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
          const SizedBox(height: 8),
          FilledButton(onPressed: _busy ? null : _signIn, child: Text(_busy ? 'Signing in…' : 'Sign in')),
        ]),
      ),
    );
  }
}
