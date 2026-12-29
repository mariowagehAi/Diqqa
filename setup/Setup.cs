// Diqqa Setup. Copies the program from Diqqa-N.data next to it, checks every file, adds shortcuts and an entry in Windows' list of programs.
// Diqqa-Update.exe is the same program with a small zip at its own end: only the changed files, for people who have Diqqa already.
// Diqqa-Setup.exe for people outside is the same program with two lists at its end: web.txt, what to download, and all.txt, the files that gives.
// The same file, copied into the program folder as Uninstall.exe, takes it away again. Needs no administrator.
using System; using System.Collections.Generic; using System.Diagnostics; using System.IO; using System.IO.Compression; using System.Linq; using System.Net;
using System.Reflection; using System.Runtime.InteropServices; using System.Runtime.InteropServices.ComTypes; using System.Security.Cryptography; using System.Text; using System.Threading; using System.Threading.Tasks;
using System.Windows; using System.Windows.Controls; using System.Windows.Controls.Primitives; using System.Windows.Input; using System.Windows.Markup;
using System.Windows.Media; using System.Windows.Media.Imaging; using System.Windows.Shapes; using Microsoft.Win32;
using Path = System.IO.Path;
[assembly: AssemblyTitle("Diqqa Setup")] [assembly: AssemblyProduct("Diqqa")] [assembly: AssemblyVersion("1.3.0.0")]

class Item { public string Path, Sha; public long Size; public int Part; }

static class Core {
    public const string Version = "1.3", Key = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\Diqqa", List = "files.txt";
    public static string Here = AppDomain.CurrentDomain.BaseDirectory;
    static string Local { get { return Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData); } }
    public static string Own { get { return Path.Combine(Local, "Diqqa"); } } // the program's own list and window
    static string Menu { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Diqqa.lnk"); } }
    static string Desk { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "Diqqa.lnk"); } }
    static string Part(int n) { return Path.Combine(Here, "Diqqa-" + n + ".data"); }

    static string Me { get { return Assembly.GetExecutingAssembly().Location; } }
    public static readonly bool Update = HasOwn();
    static bool HasOwn(string name = List) { try { using (var z = ZipFile.OpenRead(Me)) return z.GetEntry(name) != null; } catch { return false; } }
    public static readonly bool Web = HasOwn("web.txt");
    static List<string> Lines(string name) { using (var z = ZipFile.OpenRead(Me)) using (var r = new StreamReader(z.GetEntry(name).Open(), Encoding.UTF8)) return r.ReadToEnd().Split(new[] { '\n' }, StringSplitOptions.RemoveEmptyEntries).ToList(); }
    static Item Row(string s) { var f = s.Split('|'); return new Item { Part = int.Parse(f[0]), Size = long.Parse(f[1]), Sha = f[2], Path = f[3] }; }
    // for an update: rows with part 0 are files to put, rows with part -1 are files the new version no longer has
    static List<Item> Own_() { using (var z = ZipFile.OpenRead(Me)) using (var r = new StreamReader(z.GetEntry(List).Open(), Encoding.UTF8)) return r.ReadToEnd().Split(new[] { '\n' }, StringSplitOptions.RemoveEmptyEntries).Select(Row).ToList(); }
    public static bool Here_(string dir) { return dir != null && File.Exists(Path.Combine(dir, List)) && File.Exists(Path.Combine(dir, "Diqqa.exe")); }

    // every new file is written beside the old one and checked first; only then are they swapped, so a stopped update leaves the old version working
    static void Patch(string dir, Action<double, string> tell, CancellationToken stop) {
        if (!Here_(dir)) throw new Exception("دِقّة مش متسطّب في الفولدر ده. اختار الفولدر اللي فيه البرنامج.");
        if (Running(dir)) throw new Exception("دِقّة مفتوح دلوقتي. اقفله الأول.");
        var all = Own_(); var put = all.Where(i => i.Part == 0).ToList(); long total = Math.Max(1, put.Sum(i => i.Size)), done = 0;
        if (Free(dir) < total + (200L << 20)) throw new Exception("المساحة مش كفاية. محتاج " + Gb(total + (200L << 20)) + " فاضية على الهارد ده.");
        var buf = new byte[1 << 20]; const string New = ".diqqa-new", Old = ".diqqa-old"; var moved = new List<string>();
        try {
            using (var z = ZipFile.OpenRead(Me)) foreach (var i in put) {
                string to = Inside(dir, i.Path); Directory.CreateDirectory(Path.GetDirectoryName(to));
                using (var sha = SHA256.Create()) {
                    using (var a = z.GetEntry(i.Path.Replace('\\', '/')).Open()) using (var b = new FileStream(to + New, FileMode.Create, FileAccess.Write, FileShare.None, 1 << 16)) {
                        int n; while ((n = a.Read(buf, 0, buf.Length)) > 0) { stop.ThrowIfCancellationRequested(); b.Write(buf, 0, n); sha.TransformBlock(buf, 0, n, null, 0); done += n; tell((double)done / total, Size(done) + " من " + Size(total)); }
                    }
                    sha.TransformFinalBlock(buf, 0, 0);
                    if (BitConverter.ToString(sha.Hash).Replace("-", "").ToLowerInvariant() != i.Sha) throw new Exception("ملف التحديث اتنسخ غلط. انسخه تاني من المصدر وجرّب.");
                }
            }
            foreach (var i in put) {
                string to = Inside(dir, i.Path); TryDelete(to + Old);
                if (File.Exists(to)) File.Move(to, to + Old);
                moved.Add(to); File.Move(to + New, to);
            }
        } catch {
            foreach (string to in moved) try { File.Delete(to); if (File.Exists(to + Old)) File.Move(to + Old, to); } catch { }
            foreach (var i in put) { string to = Inside(dir, i.Path); TryDelete(to + New); if (!File.Exists(to) && File.Exists(to + Old)) try { File.Move(to + Old, to); } catch { } }
            throw;
        }
        foreach (string to in moved) TryDelete(to + Old);
        string list = Path.Combine(dir, List); var gone = new HashSet<string>(all.Where(i => i.Part < 0).Select(i => i.Path), StringComparer.OrdinalIgnoreCase);
        foreach (string f in gone) Drop(dir, f);
        File.WriteAllLines(list, File.ReadAllLines(list).Concat(put.Select(i => i.Path)).Where(f => !gone.Contains(f)).Distinct(StringComparer.OrdinalIgnoreCase).ToList());
        try { Directory.Delete(Path.Combine(dir, "__pycache__"), true); } catch { }
        if (string.Equals(Installed(), dir, StringComparison.OrdinalIgnoreCase)) using (var k = Registry.CurrentUser.CreateSubKey(Key)) k.SetValue("DisplayVersion", Version);
    }
    public static string Size(long b) { return b >= 1 << 30 ? Gb(b) : "\u200e" + (b / 1048576.0).ToString("0.0", System.Globalization.CultureInfo.InvariantCulture) + " MB\u200f"; }

    public static List<Item> Read() {
        if (Web) return Lines("all.txt").Select(Row).ToList();
        if (Update) return Own_().Where(i => i.Part == 0).ToList();
        if (!File.Exists(Part(1))) throw new Exception("ملف Diqqa-1.data مش موجود جنب الـ Setup. حط كل الملفات في فولدر واحد وافتح الـ Setup تاني.");
        using (var z = ZipFile.OpenRead(Part(1))) using (var r = new StreamReader(z.GetEntry(List).Open(), Encoding.UTF8)) {
            var l = new List<Item>(); string s;
            while ((s = r.ReadLine()) != null) { var f = s.Split('|'); l.Add(new Item { Part = int.Parse(f[0]), Size = long.Parse(f[1]), Sha = f[2], Path = f[3] }); }
            foreach (int n in l.Select(i => i.Part).Distinct())
                if (!File.Exists(Part(n))) throw new Exception("ملف Diqqa-" + n + ".data ناقص. حط كل الملفات في فولدر واحد وافتح الـ Setup تاني.");
            return l;
        }
    }

    public static string Installed() { using (var k = Registry.CurrentUser.OpenSubKey(Key)) return k == null ? null : k.GetValue("InstallLocation") as string; }
    public static long Free(string dir) { try { return new DriveInfo(Path.GetPathRoot(Path.GetFullPath(dir))).AvailableFreeSpace; } catch { return 0; } }
    public static string Suggest(long need) {
        string old = Installed(); if (old != null) return old;
        if (Update) return new[] { Path.Combine(Local, @"Programs\Diqqa") }.Concat(DriveInfo.GetDrives().Where(x => x.DriveType == DriveType.Fixed && x.IsReady).Select(x => Path.Combine(x.Name, "Diqqa"))).FirstOrDefault(Here_);
        string def = Path.Combine(Local, @"Programs\Diqqa"); if (Free(def) > need + (8L << 30)) return def;
        var d = DriveInfo.GetDrives().Where(x => x.DriveType == DriveType.Fixed && x.IsReady).OrderByDescending(x => x.AvailableFreeSpace).FirstOrDefault();
        return d == null || d.AvailableFreeSpace <= Free(def) ? def : Path.Combine(d.Name, "Diqqa");
    }
    public static bool Running(string dir) {
        foreach (var p in Process.GetProcessesByName("pythonw").Concat(Process.GetProcessesByName("Diqqa")))
            try { if (p.MainModule.FileName.StartsWith(dir + "\\", StringComparison.OrdinalIgnoreCase)) return true; } catch { }
        return false;
    }

    // what the graphics card can do: null text means fine
    public static void WaitClosed(string dir) { for (int i = 0; i < 120 && Running(dir); i++) Thread.Sleep(500); }

    public static bool Never; // a card that will not do at all: then nothing is downloaded. Something the user can put right, such as an old driver, only warns
    static bool Nvidia() { // is there such a card in this PC, even without a working driver?
        try { using (var k = Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"))
            foreach (string n in k.GetSubKeyNames()) try { using (var c = k.OpenSubKey(n)) if (((c.GetValue("DriverDesc") as string) + (c.GetValue("MatchingDeviceId") as string)).ToUpperInvariant().Contains("NVIDIA") || ((c.GetValue("MatchingDeviceId") as string) ?? "").ToUpperInvariant().Contains("VEN_10DE")) return true; } catch { }
        } catch { return true; }
        return false;
    }
    public static string Card(out bool fits) {
        fits = false;
        try {
            var s = new ProcessStartInfo("nvidia-smi", "--query-gpu=name,memory.total,driver_version,compute_cap --format=csv,noheader,nounits") { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true };
            using (var p = Process.Start(s)) {
                var f = p.StandardOutput.ReadLine().Split(','); p.WaitForExit(5000);
                string name = f[0].Replace("NVIDIA", "").Replace("GeForce", "").Trim(); int mb = int.Parse(f[1]); int drv = int.Parse(f[2].Trim().Split('.')[0]);
                double cap = double.Parse(f[3], System.Globalization.CultureInfo.InvariantCulture);
                if (cap < 7.5) { Never = true; return "كارت " + name + " قديم على البرنامج. محتاج GTX 1660 أو RTX 2060 أو أحدث."; }
                if (drv < 580) return "تعريف كارت " + name + " قديم. حدّثه من برنامج NVIDIA App قبل ما تشغّل دِقّة.";
                if (mb < 5500) { Never = true; return "كارت " + name + " ذاكرته " + Math.Round(mb / 1024.0) + " جيجا، والبرنامج محتاج 6."; }
                fits = true; return "كارت " + name + " مناسب";
            }
        } catch { if (Nvidia()) return "تعريف كارت NVIDIA مش شغال. سطّبه من برنامج NVIDIA App قبل ما تشغّل دِقّة."; Never = true; return "مش لاقي كارت NVIDIA على الجهاز ده، والبرنامج مش هيشتغل من غيره."; }
    }

    // a folder that is not ours is never written over
    public static string Target(string dir) {
        if (dir == null) throw new Exception("دِقّة مش متسطّب على الجهاز ده. ده ملف تحديث بس، ومحتاج البرنامج يبقى متسطّب الأول.");
        dir = Path.GetFullPath(dir).TrimEnd('\\');
        if (Update) return Here_(dir) || !Here_(Path.Combine(dir, "Diqqa")) ? dir : Path.Combine(dir, "Diqqa");
        bool ours = File.Exists(Path.Combine(dir, List));
        if (!ours && Directory.Exists(dir) && Directory.EnumerateFileSystemEntries(dir).Any() || dir.Length < 3) dir = Path.Combine(dir, "Diqqa");
        if (dir.Length > 120) throw new Exception("مسار الفولدر طويل أوي. اختار مكان أقصر، زي D:\\Diqqa.");
        return dir;
    }

    public static void Install(string dir, bool desktop, Action<double, string> tell, CancellationToken stop) {
        if (Update) { Patch(dir, tell, stop); return; }
        var items = Read(); long total = items.Sum(i => i.Size), done = 0;
        if (Running(dir)) throw new Exception("دِقّة مفتوح دلوقتي. اقفله الأول.");
        Directory.CreateDirectory(dir); if (Web) { FromWeb(dir, items, tell, stop); Finish(dir, desktop, total); return; }
        long have = items.Sum(i => { var f = new FileInfo(Path.Combine(dir, i.Path)); return f.Exists ? f.Length : 0; });
        if (Free(dir) + have < total + (1L << 30)) throw new Exception("المساحة مش كفاية. محتاج " + Gb(total + (1L << 30)) + " فاضية على الهارد ده.");
        // written first: an interrupted copy can still be found and removed
        var names = new HashSet<string>(items.Select(i => i.Path).Concat(new[] { List, "Uninstall.exe" }), StringComparer.OrdinalIgnoreCase);
        string list = Path.Combine(dir, List);
        if (File.Exists(list)) foreach (string old in File.ReadAllLines(list)) if (!names.Contains(old)) Drop(dir, old);
        File.WriteAllLines(list, names);
        var buf = new byte[1 << 20];
        foreach (var g in items.GroupBy(i => i.Part).OrderBy(g => g.Key))
            using (var z = ZipFile.OpenRead(Part(g.Key))) {
                var by = z.Entries.ToDictionary(e => e.FullName);
                foreach (var i in g) {
                    string to = Inside(dir, i.Path); Directory.CreateDirectory(Path.GetDirectoryName(to));
                    using (var sha = SHA256.Create()) {
                        using (var a = by[i.Path.Replace('\\', '/')].Open()) using (var b = new FileStream(to, FileMode.Create, FileAccess.Write, FileShare.None, 1 << 16)) {
                            int n; while ((n = a.Read(buf, 0, buf.Length)) > 0) {
                                stop.ThrowIfCancellationRequested();
                                b.Write(buf, 0, n); sha.TransformBlock(buf, 0, n, null, 0); done += n; tell((double)done / total, Gb(done) + " من " + Gb(total));
                            }
                        }
                        sha.TransformFinalBlock(buf, 0, 0);
                        if (BitConverter.ToString(sha.Hash).Replace("-", "").ToLowerInvariant() != i.Sha)
                            throw new Exception("ملف Diqqa-" + i.Part + ".data اتنسخ غلط. انسخه تاني من المصدر وجرّب.");
                    }
                }
            }
        Finish(dir, desktop, total);
    }

    // ---- everything from the internet
    class Source { public int N; public string Kind, Sha, Url, Prefix; public long Size; } // 1|zip or file|bytes|sha|address|folder that a zip opens into
    const int Piece = 8 << 20; const long Slice = 192L << 20; // an address with {0} in it is a file kept in slices of this size
    static string Hash(string p, CancellationToken stop) {
        var buf = new byte[1 << 20];
        using (var sha = SHA256.Create()) using (var f = new FileStream(p, FileMode.Open, FileAccess.Read, FileShare.Read, 1 << 16)) {
            int n; while ((n = f.Read(buf, 0, buf.Length)) > 0) { stop.ThrowIfCancellationRequested(); sha.TransformBlock(buf, 0, n, null, 0); }
            sha.TransformFinalBlock(buf, 0, 0); return BitConverter.ToString(sha.Hash).Replace("-", "").ToLowerInvariant();
        }
    }
    static bool Good(string p, long size, string sha, CancellationToken stop) { var f = new FileInfo(p); return f.Exists && f.Length == size && Hash(p, stop) == sha; }

    static void FromWeb(string dir, List<Item> items, Action<double, string> tell, CancellationToken stop) {
        ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12; ServicePointManager.DefaultConnectionLimit = 32; ServicePointManager.Expect100Continue = false;
        var from = Lines("web.txt").Select(s => s.Split('|')).Select(f => new Source { N = int.Parse(f[0]), Kind = f[1], Size = long.Parse(f[2]), Sha = f[3], Url = f[4], Prefix = f[5] }).ToList();
        string tmp = Path.Combine(dir, ".download"); Directory.CreateDirectory(tmp);
        var names = new HashSet<string>(items.Select(i => i.Path).Concat(new[] { List, "Uninstall.exe" }), StringComparer.OrdinalIgnoreCase); string list = Path.Combine(dir, List);
        if (File.Exists(list)) foreach (string old in File.ReadAllLines(list)) if (!names.Contains(old)) Drop(dir, old);
        File.WriteAllLines(list, names);
        long all = from.Sum(s => s.Size), before = 0;
        long room = from.Sum(s => { var d = new FileInfo(Path.Combine(tmp, s.N + ".part")); return File.Exists(Path.Combine(tmp, s.N + ".ok")) ? s.Size : d.Exists ? d.Length : 0; });
        long need = items.Sum(i => i.Size) + from.Where(s => s.Kind == "zip").Select(s => s.Size).DefaultIfEmpty(0).Max() + (1L << 30) - room; if (Free(dir) < need) throw new Exception("المساحة مش كفاية. محتاج " + Gb(need) + " فاضية على الهارد ده.");
        foreach (var s in from) {
            string part = Path.Combine(tmp, s.N + ".part"), ok = Path.Combine(tmp, s.N + ".ok"); var mine = items.Where(i => i.Part == s.N).ToList(); long start = before;
            if (!File.Exists(ok) || !mine.All(i => { var f = new FileInfo(Inside(dir, i.Path)); return f.Exists && f.Length == i.Size; })) {
                TryDelete(ok);
                if (s.Kind == "file" && Good(Inside(dir, mine[0].Path), s.Size, s.Sha, stop)) { }
                else {
                    var clock = Stopwatch.StartNew(); long first = -1;
                    Fetch(s, part, n => {
                        if (first < 0) { first = n; clock.Restart(); }
                        double sec = clock.Elapsed.TotalSeconds, rate = sec > 8 ? (n - first) / sec : 0; long left = all - start - n;
                        tell(0.97 * (start + n) / all, "نزل " + Gb(start + n) + " من " + Gb(all) + (rate > 20000 ? "، وفاضل " + Wait(left / rate) : ""));
                    }, stop);
                    tell(0.97 * (start + s.Size) / all, "بيتأكد إن الملفات نزلت سليمة");
                    if (Hash(part, stop) != s.Sha) { TryDelete(part); TryDelete(part + "s"); throw new Exception("ملف نزل ناقص أو غلط. دوس جرّب تاني وهينزل من جديد."); }
                    if (s.Kind == "file") { string to = Inside(dir, mine[0].Path); Directory.CreateDirectory(Path.GetDirectoryName(to)); TryDelete(to); File.Move(part, to); }
                    else { Open(s, part, dir, mine, stop, t => tell(0.97 * (start + s.Size) / all, t)); TryDelete(part); }
                    TryDelete(part + "s");
                }
                File.WriteAllText(ok, "");
            }
            before += s.Size;
        }
        try { Directory.Delete(tmp, true); } catch { }
        tell(1, "");
    }
    static string Wait(double s) { int m = (int)Math.Ceiling(s / 60); return m < 2 ? "حوالي دقيقة" : m < 90 ? "حوالي \u200e" + m + "\u200f دقيقة" : "حوالي \u200e" + (m / 60.0).ToString("0.0", System.Globalization.CultureInfo.InvariantCulture) + "\u200f ساعة"; }

    static void Open(Source s, string part, string dir, List<Item> mine, CancellationToken stop, Action<string> tell) {
        var buf = new byte[1 << 20]; int done = 0;
        using (var z = ZipFile.OpenRead(part)) {
            var by = z.Entries.ToDictionary(e => e.FullName);
            foreach (var i in mine) {
                string to = Inside(dir, i.Path); Directory.CreateDirectory(Path.GetDirectoryName(to));
                using (var sha = SHA256.Create()) {
                    using (var a = by[i.Path.Substring(s.Prefix.Length).Replace('\\', '/')].Open()) using (var b = new FileStream(to, FileMode.Create, FileAccess.Write, FileShare.None, 1 << 16)) {
                        int n; while ((n = a.Read(buf, 0, buf.Length)) > 0) { stop.ThrowIfCancellationRequested(); b.Write(buf, 0, n); sha.TransformBlock(buf, 0, n, null, 0); }
                    }
                    sha.TransformFinalBlock(buf, 0, 0);
                    if (BitConverter.ToString(sha.Hash).Replace("-", "").ToLowerInvariant() != i.Sha) throw new Exception("ملف اتفك غلط. دوس جرّب تاني.");
                }
                if (++done % 40 == 0) tell("بيفك الملفات");
            }
        }
    }

    // in pieces over several connections; <part>s remembers the pieces that are on the disk, so it goes on after anything
    static void Fetch(Source s, string part, Action<long> tell, CancellationToken stop) {
        int count = (int)((s.Size + Piece - 1) / Piece); string notes = part + "s"; var have = new HashSet<int>();
        if (File.Exists(notes) && File.Exists(part) && new FileInfo(part).Length == s.Size) foreach (string l in File.ReadAllLines(notes)) { int v; if (l.EndsWith(".") && int.TryParse(l.TrimEnd('.'), out v) && v < count) have.Add(v); }
        else { TryDelete(notes); using (var f = File.Create(part)) f.SetLength(s.Size); }
        Func<int, long> size = i => Math.Min(Piece, s.Size - (long)i * Piece); long got = have.Sum(size); tell(got);
        var todo = new System.Collections.Concurrent.ConcurrentQueue<int>(Enumerable.Range(0, count).Where(i => !have.Contains(i))); var door = new object(); Exception bad = null;
        using (var f = new FileStream(part, FileMode.Open, FileAccess.Write, FileShare.Read)) using (var log = new StreamWriter(notes, true)) {
            var line = Enumerable.Range(0, 8).Select(_ => new Thread(() => {
                int i; var buf = new byte[1 << 16];
                while (bad == null && !stop.IsCancellationRequested && todo.TryDequeue(out i)) for (int t = 0; ; t++) {
                    long mine = 0;
                    try {
                        bool cut = s.Url.Contains("{0}"); long at = (long)i * Piece, from = cut ? at % Slice : at;
                        var q = (HttpWebRequest)WebRequest.Create(cut ? s.Url.Replace("{0}", (at / Slice).ToString("00")) : s.Url); q.UserAgent = "Diqqa-Setup"; q.Timeout = q.ReadWriteTimeout = 45000; q.AddRange(from, from + size(i) - 1);
                        var data = new MemoryStream((int)size(i));
                        using (var r = (HttpWebResponse)q.GetResponse()) using (var a = r.GetResponseStream()) {
                            if (r.StatusCode != HttpStatusCode.PartialContent && count > 1) throw new IOException("no ranges");
                            int n; while ((n = a.Read(buf, 0, buf.Length)) > 0) { if (bad != null || stop.IsCancellationRequested) return; data.Write(buf, 0, n); mine += n; lock (door) { got += n; tell(got); } }
                        }
                        if (data.Length != size(i)) throw new IOException("cut short");
                        lock (door) { f.Position = (long)i * Piece; f.Write(data.GetBuffer(), 0, (int)data.Length); f.Flush(true); log.WriteLine(i + "."); log.Flush(); }
                        break;
                    } catch (Exception e) {
                        lock (door) got -= mine;
                        if (e is IOException && Free(part) < (64 << 20) || t >= 7) { bad = e; return; }
                        for (int w = 0; w < 4 + 8 * t && !stop.IsCancellationRequested && bad == null; w++) Thread.Sleep(500);
                    }
                }
            }) { IsBackground = true }).ToList();
            line.ForEach(t => t.Start()); line.ForEach(t => t.Join());
        }
        stop.ThrowIfCancellationRequested();
        if (bad != null) { Trace(bad); throw new Exception("النت وقف أو ضعيف. دوس جرّب تاني وهيكمّل من مكانه، مش من الأول."); }
    }
    static void Trace(Exception e) { try { File.WriteAllText(Path.Combine(Path.GetTempPath(), "diqqa-setup.log"), e.ToString()); } catch { } }

    static void Finish(string dir, bool desktop, long total) {
        string un = Path.Combine(dir, "Uninstall.exe"), me = Assembly.GetExecutingAssembly().Location;
        if (!string.Equals(me, un, StringComparison.OrdinalIgnoreCase)) File.Copy(me, un, true);
        Link(Menu, dir); if (desktop) Link(Desk, dir);
        using (var k = Registry.CurrentUser.CreateSubKey(Key)) {
            k.SetValue("DisplayName", "Diqqa دِقّة"); k.SetValue("DisplayVersion", Version); k.SetValue("DisplayIcon", Path.Combine(dir, "Diqqa.exe"));
            k.SetValue("InstallLocation", dir); k.SetValue("UninstallString", "\"" + un + "\" /uninstall"); k.SetValue("EstimatedSize", (int)(total / 1024), RegistryValueKind.DWord);
            k.SetValue("NoModify", 1, RegistryValueKind.DWord); k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
        }
    }

    public static void Remove(string dir, Action<double, string> tell) {
        if (Running(dir)) throw new Exception("دِقّة مفتوح دلوقتي. اقفله الأول.");
        string list = Path.Combine(dir, List);
        if (!File.Exists(list)) throw new Exception("مش لاقي ملفات البرنامج في الفولدر ده.");
        var files = File.ReadAllLines(list); var dirs = new HashSet<string>(StringComparer.OrdinalIgnoreCase); int n = 0;
        foreach (string f in files) { // only what Setup itself has put there
            string p = Inside(dir, f);
            if (f != List && f != "Uninstall.exe") TryDelete(p);
            for (string d = Path.GetDirectoryName(p); d.Length > dir.Length; d = Path.GetDirectoryName(d)) dirs.Add(d);
            if (++n % 50 == 0) tell((double)n / files.Length, "");
        }
        foreach (string d in dirs.OrderByDescending(x => x.Length)) {
            string c = Path.Combine(d, "__pycache__"); if (Directory.Exists(c)) try { Directory.Delete(c, true); } catch { }
            try { Directory.Delete(d); } catch { } // stays if something else lives there
        }
        try { Directory.Delete(Path.Combine(dir, "__pycache__"), true); } catch { }
        foreach (string d in new[] { "fix", ".download" }) try { Directory.Delete(Path.Combine(dir, d), true); } catch { } // ours, downloaded later
        TryDelete(list); if (Aims(Menu, dir)) TryDelete(Menu);
        try { Directory.Delete(Path.Combine(Own, "window"), true); } catch { } // the window's cache; the list of pictures stays for next time
        if (Aims(Desk, dir)) TryDelete(Desk);
        Registry.CurrentUser.DeleteSubKeyTree(Key, false);
    }
    // the running file cannot delete itself: a hidden shell does it a moment later, and the folder only if empty
    public static void RemoveSelf(string dir) {
        Process.Start(new ProcessStartInfo("cmd.exe", "/d /c ping -n 3 127.0.0.1 >nul & del /q \"" + Path.Combine(dir, "Uninstall.exe") + "\" & rd \"" + dir + "\"") { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Path.GetTempPath() });
    }

    static string Inside(string dir, string rel) {
        string p = Path.GetFullPath(Path.Combine(dir, rel));
        if (!p.StartsWith(dir + "\\", StringComparison.OrdinalIgnoreCase)) throw new Exception("ملف في مكان غلط: " + rel);
        return p;
    }
    static void Drop(string dir, string f) { // the file, and every folder that this leaves empty
        string p = Inside(dir, f); TryDelete(p);
        try { while ((p = Path.GetDirectoryName(p)).Length > dir.TrimEnd('\\').Length) Directory.Delete(p); } catch { }
    }
    static void TryDelete(string p) { try { File.Delete(p); } catch { } }
    // the wide-character interface: the simpler WScript.Shell breaks Arabic folder names on an English Windows
    [ComImport, Guid("00021401-0000-0000-C000-000000000046")] class ShellLink { }
    [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("000214F9-0000-0000-C000-000000000046")] interface IShellLinkW {
        void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder f, int n, IntPtr d, uint flags);
        void GetIDList(out IntPtr p); void SetIDList(IntPtr p);
        void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int n); void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string s);
        void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int n); void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string s);
        void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int n); void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string s);
        void GetHotkey(out short k); void SetHotkey(short k); void GetShowCmd(out int c); void SetShowCmd(int c);
        void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int n, out int i); void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string s, int i);
        void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string s, uint r); void Resolve(IntPtr h, uint f); void SetPath([MarshalAs(UnmanagedType.LPWStr)] string s);
    }
    static void Link(string at, string dir) {
        var l = (IShellLinkW)new ShellLink(); string exe = Path.Combine(dir, "Diqqa.exe");
        l.SetPath(exe); l.SetWorkingDirectory(dir); l.SetIconLocation(exe, 0); l.SetDescription("دِقّة، تكبير الصور"); ((IPersistFile)l).Save(at, true);
    }
    static bool Aims(string at, string dir) {
        try { if (!File.Exists(at)) return false; var l = (IShellLinkW)new ShellLink(); ((IPersistFile)l).Load(at, 0); var b = new StringBuilder(1024); l.GetPath(b, 1024, IntPtr.Zero, 0); return b.ToString().StartsWith(dir + "\\", StringComparison.OrdinalIgnoreCase); } catch { return false; }
    }
    public static string Gb(long b) { return "\u200e" + (b / 1073741824.0).ToString("0.0", System.Globalization.CultureInfo.InvariantCulture) + " GB\u200f"; }
}

class Wizard : Window {
    T Get<T>(string n) where T : class { return (T)root.FindName(n); }
    FrameworkElement root; string dir; long size; bool busy, again, seen; bool Stopped { get { return Core.Web && Core.Never; } } readonly bool removing; CancellationTokenSource stop = new CancellationTokenSource();

    static string Text(string name) { using (var r = new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream(name), Encoding.UTF8)) return r.ReadToEnd(); }
    static FontFamily Font() { // Windows reads a font only from a file
        string d = Path.Combine(Path.GetTempPath(), "diqqa-setup-font"); Directory.CreateDirectory(d);
        foreach (string f in new[] { "plex-Medium.ttf", "plex-Bold.ttf" })
            try { using (var a = Assembly.GetExecutingAssembly().GetManifestResourceStream(f)) { var had = new FileInfo(Path.Combine(d, f)); if (!had.Exists || had.Length != a.Length) using (var b = File.Create(had.FullName)) a.CopyTo(b); } /* another Setup window may be reading it */ } catch { }
        return new FontFamily(new Uri(d + "\\"), "./#IBM Plex Sans Arabic, ./#IBM Plex Sans Arabic Medium, Segoe UI");
    }

    public Wizard(bool remove, string auto = null) {
        if (auto != null) Loaded += async (s, e) => { // started by the program itself: no questions, and back into it
            dir = auto; Say("بحدّث دِقّة", "ثواني وهيفتح تاني لوحده.");
            foreach (string n in new[] { "setup", "go", "quit" }) Get<FrameworkElement>(n).Visibility = Visibility.Collapsed;
            await Task.Run(() => Core.WaitClosed(auto)); Go(); again = true;
        };
        removing = remove;
        Title = remove ? "مسح دِقّة" : "تسطيب دِقّة"; Width = 620; Height = 520; ResizeMode = ResizeMode.CanMinimize; WindowStartupLocation = WindowStartupLocation.CenterScreen;
        FontFamily = Font(); Background = Brushes.Black; UseLayoutRounding = true;
        root = (FrameworkElement)XamlReader.Parse(Text("setup.xaml")); root.FlowDirection = FlowDirection.RightToLeft; Content = root;
        var icon = new BitmapImage(); icon.BeginInit(); icon.StreamSource = Assembly.GetExecutingAssembly().GetManifestResourceStream("icon.png"); icon.EndInit();
        Icon = icon; Get<Image>("logo").Source = icon;
        Get<Button>("go").Click += (s, e) => Go(); Get<Button>("browse").Click += (s, e) => Browse(); Get<Button>("quit").Click += (s, e) => Close();
        Closing += (s, e) => { if (!busy) return; e.Cancel = true; if (!removing) { stop.Cancel(); Get<TextBlock>("note").Text = "بيقف"; } };
        if (removing) {
            dir = Core.Here.TrimEnd('\\');
            Say("تمسح دِقّة؟", "هنشيل البرنامج من الجهاز. الصور اللي عملتها هتفضل في مكانها."); Get<Button>("go").Content = "امسح"; Get<FrameworkElement>("setup").Visibility = Visibility.Collapsed; Get<Button>("quit").Content = "سيبه"; return;
        }
        try {
            size = Core.Read().Sum(i => i.Size) + (Core.Web ? 2L << 30 : 0); dir = Core.Suggest(size); if (Core.Web) Get<FrameworkElement>("fix").Visibility = Visibility.Visible;
            if (Core.Update) { Title = "تحديث دِقّة"; Get<FrameworkElement>("desk").Visibility = Visibility.Collapsed; Say("تحديث دِقّة", "بيغيّر الملفات الجديدة بس. صورك وإعداداتك زي ما هي."); }
            else Say(Core.Installed() == null ? "تسطيب دِقّة" : "تحديث دِقّة", "بيكبّر الصور ويزوّد التفاصيل الناقصة، وكله على جهازك.");
            if (Core.Update || Core.Installed() != null) Get<Button>("go").Content = "حدّث"; Show(dir);
            bool ok = false; string t = null;
            Task.Run(() => {
                var look = Task.Run(() => { bool f; string x = Core.Card(out f); ok = f; t = x; }); look.Wait(15000); // nvidia-smi can hang
                Dispatcher.BeginInvoke((Action)(() => {
                    seen = true; Get<TextBlock>("card").Text = t ?? "ماقدرتش أعرف نوع كارت الشاشة."; Mark("cardIcon", ok); if (!Core.Update) Show(dir);
                    if (Stopped) Say("الجهاز ده مش مناسب", "كارت الشاشة مش هيشغّل دِقّة، فمش هننزّل حاجة على الفاضي.");
                }));
            });
        } catch (Exception e) { Fail(e); Get<Button>("go").Visibility = Visibility.Collapsed; }
    }
    void Say(string h, string p) { Get<TextBlock>("head").Text = h; Get<TextBlock>("sub").Text = p; }
    void Mark(string n, bool ok) {
        var p = Get<System.Windows.Shapes.Path>(n); p.Stroke = (Brush)root.FindResource(ok ? "good" : "bad");
        p.Data = Geometry.Parse(ok ? "M5,12.6 L9.6,17.2 L19.2,7.4" : "M12,4.2 L20.7,19.5 L3.3,19.5 Z M12,10 L12,14.2 M12,16.8 L12,16.9");
    }
    void Show(string d) {
        if (Core.Update) {
            bool here = Core.Here_(d); Get<TextBlock>("path").Text = d ?? ""; long f = d == null ? 0 : Core.Free(d); bool fit = here && f > size + (200L << 20);
            Get<TextBlock>("space").Text = !here ? "مش لاقي دِقّة هنا. دوس غيّره واختار الفولدر اللي متسطّب فيه." : fit ? "حجم التحديث " + Core.Size(size) + "، والفاضي " + Core.Gb(f) : "المساحة مش كفاية: محتاج " + Core.Size(size + (200L << 20));
            Mark("spaceIcon", fit); Get<Button>("go").IsEnabled = fit; return;
        }
        Get<TextBlock>("path").Text = d; long free = Core.Free(d), need = size + (1L << 30); bool ok = free > need || Core.Installed() == d;
        Get<TextBlock>("space").Text = ok ? "محتاج " + Core.Gb(size) + "، والفاضي " + Core.Gb(free) : "المساحة مش كفاية: محتاج " + Core.Gb(need) + "، والفاضي " + Core.Gb(free);
        Mark("spaceIcon", ok); Get<Button>("go").IsEnabled = ok && (seen || !Core.Web) && !Stopped;
    }
    void Browse() {
        using (var f = new System.Windows.Forms.FolderBrowserDialog { Description = "اختار مكان البرنامج" })
            if (f.ShowDialog() == System.Windows.Forms.DialogResult.OK) try { dir = Core.Target(f.SelectedPath); Show(dir); } catch (Exception e) { Fail(e); }
    }
    void Fail(Exception e) {
        Get<FrameworkElement>("work").Visibility = Visibility.Collapsed; Get<FrameworkElement>("error").Visibility = Visibility.Visible;
        bool io = e is IOException || e is UnauthorizedAccessException;
        Get<TextBlock>("why").Text = e is OperationCanceledException ? (Core.Update ? "وقفت التحديث." : "وقفت التسطيب.") + " تقدر تكمّله بعدين من نفس الملف." : e is InvalidDataException ? "ملفات Diqqa.data اتنسخت غلط. انسخها تاني من المصدر." : io ? "مش قادر أكتب في الفولدر ده. اختار مكان تاني.\n" + e.Message : e.Message;
    }
    async void Go() {
        if (Equals(Get<Button>("go").Tag, "open")) { Process.Start(new ProcessStartInfo(Path.Combine(dir, "Diqqa.exe")) { UseShellExecute = false, WorkingDirectory = dir }); Close(); return; }
        busy = true; stop = new CancellationTokenSource(); bool desk = Get<ToggleButton>("desk").IsChecked == true;
        foreach (string n in new[] { "setup", "error", "go", "quit" }) Get<FrameworkElement>(n).Visibility = Visibility.Collapsed;
        Get<FrameworkElement>("work").Visibility = Visibility.Visible;
        Say(removing ? "بمسح دِقّة" : Core.Update ? "بحدّث دِقّة" : "بسطّب دِقّة", removing ? "" : Core.Update ? "ثواني وهيبقى جاهز." : Core.Web ? "هينزّل كل حاجة لوحده. لو النت قطع هيكمّل من مكانه." : "دقايق وهيبقى جاهز.");
        var last = Stopwatch.StartNew(); Action<double, string> tell = (f, t) => { if (last.ElapsedMilliseconds < 60 && f < 1) return; last.Restart(); Dispatcher.BeginInvoke((Action)(() => { Get<ProgressBar>("bar").Value = f; Get<TextBlock>("pct").Text = "\u200e" + (int)(f * 100) + "%"; if (!stop.IsCancellationRequested) Get<TextBlock>("note").Text = t; })); };
        Exception bad = null;
        try { await Task.Run(() => { if (removing) Core.Remove(dir, tell); else { dir = Core.Target(dir); Core.Install(dir, desk, tell, stop.Token); } }); } catch (Exception e) { bad = e; }
        busy = false; var go = Get<Button>("go"); var quit = Get<Button>("quit"); quit.Visibility = Visibility.Visible; quit.Content = "اقفل";
        if (bad == null && Core.Web && !removing && Get<ToggleButton>("fix").IsChecked == true) try { string d = Path.Combine(dir, "fix"); Directory.CreateDirectory(d); if (!File.Exists(Path.Combine(d, "ready"))) File.WriteAllText(Path.Combine(d, "wanted"), ""); } catch { }
        if (bad != null) { Say(removing ? "ماقدرتش أمسحه" : Core.Update ? "التحديث ماكملش" : "التسطيب ماكملش", Core.Update && !removing ? "النسخة القديمة لسه شغالة زي ما هي." : ""); Fail(bad); go.Visibility = Visibility.Visible; go.Content = "جرّب تاني"; if (!removing) { Get<FrameworkElement>("setup").Visibility = Visibility.Visible; Show(dir); } return; }
        Get<FrameworkElement>("work").Visibility = Visibility.Collapsed; Get<FrameworkElement>("tick").Visibility = Visibility.Visible;
        if (removing) { Say("اتمسح", "صورك لسه في مكانها."); Core.RemoveSelf(dir); }
        else { Say(Core.Update ? "دِقّة اتحدّث" : "دِقّة جاهز", Core.Update ? "افتحه من نفس الأيقونة." : "هتلاقيه في قايمة ابدأ" + (desk ? " وعلى الديسكتوب." : ".")); go.Visibility = Visibility.Visible; go.Tag = "open"; go.Content = "افتح البرنامج"; if (again) { again = false; Go(); } }
    }

    [STAThread] static int Main(string[] a) {
        int q = Array.IndexOf(a, "/quiet"); // Setup.exe /quiet D:\Diqqa   for installing on many PCs
        if (a.Contains("/uninstall") && q >= 0) { try { Core.Remove(Core.Here.TrimEnd('\\'), (f, t) => { }); Core.RemoveSelf(Core.Here.TrimEnd('\\')); return 0; } catch (Exception e) { Log(e); return 1; } }
        int u = Array.IndexOf(a, "/auto"); // Diqqa-Update.exe /auto <folder> [/open]   started by the program as it closes
        if (u >= 0 && a.Length > u + 1) {
            string at = Path.GetFullPath(a[u + 1]).TrimEnd('\\');
            if (a.Contains("/open")) { new Application().Run(new Wizard(false, at)); return 0; }
            try { Core.WaitClosed(at); Core.Install(at, false, (f, t) => { }, CancellationToken.None); return 0; } catch (Exception e) { Log(e); return 1; }
        }
        if (q >= 0) { try { bool fine; if (Core.Web) { string no = Core.Card(out fine); if (Core.Never) throw new Exception(no); } Core.Install(Core.Target(a.Length > q + 1 && !a[q + 1].StartsWith("/") ? a[q + 1] : Core.Suggest(Core.Read().Sum(i => i.Size))), !a.Contains("/nodesktop"), (f, t) => { }, CancellationToken.None); return 0; } catch (Exception e) { Log(e); return 1; } }
        new Application().Run(new Wizard(a.Contains("/uninstall"))); return 0;
    }
    static void Log(Exception e) { File.WriteAllText(Path.Combine(Path.GetTempPath(), "diqqa-setup.log"), e.ToString()); }
}
