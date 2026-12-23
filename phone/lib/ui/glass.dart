import 'dart:async';
import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:material_ui/material_ui.dart';

import '../theme.dart';

/// The "liquid glass" pieces: slow colour orbs behind every screen, translucent panels that blur and saturate
/// what is behind them, a bright gradient rim and a soft top sheen. Only panels blur, never list rows, so
/// scrolling stays smooth.

/// A colour matrix that raises saturation by [s] (1 = unchanged).
List<double> saturation(double s) {
  const r = .2126, g = .7152, b = .0722;
  final i = 1 - s;
  return [
    i * r + s, i * g, i * b, 0, 0, //
    i * r, i * g + s, i * b, 0, 0,
    i * r, i * g, i * b + s, 0, 0,
    0, 0, 0, 1, 0,
  ];
}

/// The page behind the app: the background colour and four large, soft colour orbs that drift very slowly.
/// They move a little four times a second (not every frame), and stand still when the app is in the
/// background or the phone asks for less motion.
class OrbBackground extends StatefulWidget {
  const OrbBackground({super.key, required this.child});

  final Widget child;

  @override
  State<OrbBackground> createState() => _OrbBackgroundState();
}

class _OrbBackgroundState extends State<OrbBackground> with WidgetsBindingObserver {
  final _t = ValueNotifier<double>(0);
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _start();
  }

  void _start() {
    _timer?.cancel();
    _timer = Timer.periodic(const Duration(milliseconds: 250), (_) => _t.value += .25);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      _start();
    } else {
      _timer?.cancel();
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _timer?.cancel();
    _t.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final still = MediaQuery.maybeDisableAnimationsOf(context) ?? false;
    return ColoredBox(
      color: p.bg,
      child: Stack(fit: StackFit.expand, children: [
        RepaintBoundary(
          child: ValueListenableBuilder(
            valueListenable: _t,
            builder: (context, t, _) => CustomPaint(painter: _Orbs(p.orbs, still ? 0 : t)),
          ),
        ),
        widget.child,
      ]),
    );
  }
}

class _Orbs extends CustomPainter {
  _Orbs(this.colors, this.t);

  final List<Color> colors;
  final double t;

  // Where each orb sits (fractions of the screen), how big it is, and how fast it drifts (radians a second).
  static const _spots = [(.15, .12, .75, .021), (.92, .30, .70, .017), (.10, .72, .80, .015), (.85, .92, .72, .019)];

  @override
  void paint(Canvas canvas, Size size) {
    for (var i = 0; i < colors.length && i < _spots.length; i++) {
      final (x, y, r, speed) = _spots[i];
      final a = t * speed + i * 1.7;
      final c = Offset(size.width * (x + .06 * math.sin(a)), size.height * (y + .04 * math.cos(a * 1.3)));
      final radius = size.width * r;
      canvas.drawCircle(
        c,
        radius,
        Paint()
          ..shader = ui.Gradient.radial(c, radius, [colors[i], colors[i].withValues(alpha: 0)], [0, 1]),
      );
    }
  }

  @override
  bool shouldRepaint(_Orbs old) => old.t != t || old.colors != colors;
}

/// A glass panel: blur and saturation of what is behind, a low white fill with a top sheen, and a 1 px rim that
/// is brightest at the top left. Use for cards and bars, not for rows inside them ([blur] false for those).
class GlassPanel extends StatelessWidget {
  const GlassPanel({
    super.key,
    required this.child,
    this.radius = 22,
    this.padding,
    this.margin,
    this.blur = true,
    this.tint,
    this.onTap,
  });

  final Widget child;
  final double radius;
  final EdgeInsetsGeometry? padding, margin;
  final bool blur;
  final Color? tint;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final dark = Theme.of(context).brightness == Brightness.dark;
    final shape = BorderRadius.circular(radius);
    final fill = tint ?? p.panel;
    Widget body = DecoratedBox(
      decoration: BoxDecoration(
        borderRadius: shape,
        gradient: LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          stops: const [0, .45, 1],
          colors: [
            Color.alphaBlend(Colors.white.withValues(alpha: dark ? .07 : .22), fill), // the sheen
            fill,
            fill,
          ],
        ),
      ),
      child: Padding(padding: padding ?? EdgeInsets.zero, child: child),
    );
    if (onTap != null) {
      body = Material(
          type: MaterialType.transparency,
          child: InkWell(borderRadius: shape, onTap: onTap, child: body));
    }
    body = CustomPaint(foregroundPainter: _Rim(radius, p.rim, dark), child: body);
    if (blur) {
      body = BackdropFilter(
        filter: ui.ImageFilter.compose(
          outer: ui.ColorFilter.matrix(saturation(dark ? 1.6 : 1.4)),
          inner: ui.ImageFilter.blur(sigmaX: 24, sigmaY: 24),
        ),
        child: body,
      );
    }
    return Padding(
      padding: margin ?? EdgeInsets.zero,
      child: ClipRRect(borderRadius: shape, child: body),
    );
  }
}

class _Rim extends CustomPainter {
  _Rim(this.radius, this.color, this.dark);

  final double radius;
  final Color color;
  final bool dark;

  @override
  void paint(Canvas canvas, Size size) {
    final rect = Offset.zero & size;
    final rr = RRect.fromRectAndRadius(rect.deflate(.5), Radius.circular(radius));
    canvas.drawRRect(
      rr,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1
        ..shader = LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [color, color.withValues(alpha: color.a * .25), color.withValues(alpha: color.a * (dark ? .35 : .6))],
          stops: const [0, .55, 1],
        ).createShader(rect),
    );
  }

  @override
  bool shouldRepaint(_Rim old) => old.radius != radius || old.color != color;
}

/// The primary pill button: the blue-to-violet accent gradient.
class GradientButton extends StatelessWidget {
  const GradientButton({super.key, required this.onPressed, required this.child, this.icon, this.height = 52});

  final VoidCallback? onPressed;
  final Widget child;
  final Widget? icon;
  final double height;

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final on = onPressed != null;
    return Opacity(
      opacity: on ? 1 : .5,
      child: DecoratedBox(
        decoration: ShapeDecoration(
          shape: const StadiumBorder(),
          gradient: p.accentGradient,
          shadows: [BoxShadow(color: p.accent2.withValues(alpha: .28), blurRadius: 22, spreadRadius: -4, offset: const Offset(0, 8))],
        ),
        child: Material(
          type: MaterialType.transparency,
          child: InkWell(
            customBorder: const StadiumBorder(),
            onTap: onPressed,
            child: SizedBox(
              height: height,
              child: DefaultTextStyle.merge(
                style: TextStyle(color: p.accentInk, fontWeight: FontWeight.w700, fontSize: 16),
                child: IconTheme.merge(
                  data: IconThemeData(color: p.accentInk),
                  child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
                    if (icon != null) ...[icon!, const SizedBox(width: 8)],
                    child,
                  ]),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// A glass bottom bar: the navigation bar on blurred glass with a rim along the top.
class GlassBar extends StatelessWidget {
  const GlassBar({super.key, required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return ClipRect(
      child: BackdropFilter(
        filter: ui.ImageFilter.blur(sigmaX: 24, sigmaY: 24),
        child: DecoratedBox(
          decoration: BoxDecoration(color: p.panel, border: Border(top: BorderSide(color: p.line))),
          child: child,
        ),
      ),
    );
  }
}
