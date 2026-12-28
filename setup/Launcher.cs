// Diqqa.exe: starts the program with its own Python and says so if it cannot start.
using System; using System.Diagnostics; using System.IO; using System.Reflection; using System.Windows.Forms;
[assembly: AssemblyTitle("Diqqa")] [assembly: AssemblyProduct("Diqqa")] [assembly: AssemblyVersion("1.3.0.0")]
static class Launcher {
    [STAThread] static void Main() {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        var s = new ProcessStartInfo(Path.Combine(root, @"python\pythonw.exe"), "-I \"" + Path.Combine(root, "app.py") + "\"") { UseShellExecute = false, WorkingDirectory = root };
        int code;
        try { using (var p = Process.Start(s)) { p.WaitForExit(); code = p.ExitCode; } } catch (Exception) { code = -1; }
        if (code != 0) MessageBox.Show("البرنامج ماقدرش يفتح.\n\nجرّب تسطّبه تاني من ملف Setup. لو فضلت المشكلة، ابعت الملف ده للي بعتلك البرنامج:\n" +
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Diqqa\log.txt"),
            "دِقّة", MessageBoxButtons.OK, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button1, MessageBoxOptions.RtlReading | MessageBoxOptions.RightAlign);
    }
}
