/// Freddy's Supabase project. Pass your own when building:
///   `flutter build apk --dart-define=SUPABASE_URL=https://REF.supabase.co --dart-define=SUPABASE_KEY=sb_publishable_...`
/// The publishable key is meant to ship in apps: row-level security only lets your own login
/// (or this phone's key) see anything.
const supabaseUrl = String.fromEnvironment('SUPABASE_URL');
const supabasePublishableKey = String.fromEnvironment('SUPABASE_KEY');
/// Alarm ids: the backup alarm of a day is its yyMMdd number, the check before it that plus [checkOffset].
const checkOffset = 1000000;
const periodicSyncId = 7;
const testAlarmId = 999999;

/// The check runs this long before the phone's backup alarm.
const checkLead = Duration(seconds: 25);

const days = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];

int dayId(DateTime d) => (d.year % 100) * 10000 + d.month * 100 + d.day;

String ymd(DateTime d) =>
    '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';
