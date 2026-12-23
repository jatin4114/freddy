import 'package:material_ui/material_ui.dart';

import '../theme.dart';
import 'glass.dart';

/// A glass panel with a small uppercase title, an optional icon and a trailing widget.
class Section extends StatelessWidget {
  const Section({super.key, this.title, this.icon, this.trailing, required this.children, this.padding});

  final String? title;
  final IconData? icon;
  final Widget? trailing;
  final List<Widget> children;
  final EdgeInsets? padding;

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return GlassPanel(
      margin: const EdgeInsets.only(bottom: 12),
      child: Padding(
        padding: padding ?? const EdgeInsets.fromLTRB(16, 14, 16, 16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          if (title != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 10),
              child: ConstrainedBox(
                constraints: const BoxConstraints(minHeight: 28),
                child: Row(children: [
                  if (icon != null) ...[Icon(icon, size: 16, color: p.muted), const SizedBox(width: 6)],
                  Text(title!.toUpperCase(),
                      style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w700, letterSpacing: .9, color: p.muted)),
                  const Spacer(),
                  ?trailing,
                ]),
              ),
            ),
          ...children,
        ]),
      ),
    );
  }
}

enum Tone { good, warn, bad, info, accent, neutral }

/// A small rounded status pill, like the dashboard's chips.
class Pill extends StatelessWidget {
  const Pill(this.text, {super.key, this.tone = Tone.neutral, this.dot = true});

  final String text;
  final Tone tone;
  final bool dot;

  static Color colorOf(Palette p, Tone t) => switch (t) {
        Tone.good => p.good,
        Tone.warn => p.warn,
        Tone.bad => p.bad,
        Tone.info => p.info,
        Tone.accent => p.accent,
        Tone.neutral => p.muted,
      };

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final c = colorOf(p, tone);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 4),
      decoration: BoxDecoration(
        color: c.withValues(alpha: .13),
        borderRadius: BorderRadius.circular(99),
        border: Border.all(color: c.withValues(alpha: .28)),
      ),
      child: Row(mainAxisSize: MainAxisSize.min, children: [
        if (dot) ...[
          Container(width: 6, height: 6, decoration: BoxDecoration(color: c, shape: BoxShape.circle)),
          const SizedBox(width: 6),
        ],
        Text(text, style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: tone == Tone.neutral ? p.ink2 : c)),
      ]),
    );
  }
}

/// A small labelled value, for the grid of facts on Home.
class Stat extends StatelessWidget {
  const Stat({super.key, required this.label, required this.value, this.icon, this.sub, this.onTap});

  final String label, value;
  final String? sub;
  final IconData? icon;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return Material(
      color: p.panel2,
      borderRadius: BorderRadius.circular(16),
      child: InkWell(
        borderRadius: BorderRadius.circular(16),
        onTap: onTap,
        child: Container(
          padding: const EdgeInsets.fromLTRB(12, 10, 12, 12),
          decoration: BoxDecoration(borderRadius: BorderRadius.circular(16), border: Border.all(color: p.line)),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              if (icon != null) ...[Icon(icon, size: 14, color: p.muted), const SizedBox(width: 5)],
              Expanded(
                  child: Text(label,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(fontSize: 12, color: p.muted, fontWeight: FontWeight.w500))),
            ]),
            const SizedBox(height: 6),
            Text(value,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(fontSize: 17, fontWeight: FontWeight.w700, color: p.ink)),
            if (sub != null) ...[
              const SizedBox(height: 2),
              Text(sub!, maxLines: 2, overflow: TextOverflow.ellipsis, style: TextStyle(fontSize: 12, color: p.muted)),
            ],
          ]),
        ),
      ),
    );
  }
}

/// A small message at the bottom; [short] for quick confirmations like "Saved".
void toast(BuildContext context, String s, {bool short = false}) {
  if (!context.mounted) return;
  ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(content: Text(s), duration: Duration(milliseconds: short ? 1200 : 3000)));
}

/// Freddy's logo: Teddy, the bear in headphones (assets/teddy-mark.png, from brand/teddy on the PC).
class TeddyMark extends StatelessWidget {
  const TeddyMark({super.key, this.size = 28});

  final double size;

  @override
  Widget build(BuildContext context) => Image.asset('assets/teddy-mark.png',
      width: size, height: size, fit: BoxFit.contain, filterQuality: FilterQuality.medium, semanticLabel: 'Freddy');
}
