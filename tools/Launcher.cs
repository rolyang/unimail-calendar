using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("UniMail Calendar")]
[assembly: AssemblyProduct("UniMail Calendar")]
[assembly: AssemblyVersion("1.1.0.0")]

internal static class Launcher {
    [STAThread]
    private static void Main(string[] args) {
        if (args.Length == 1 && args[0] == "--tray") {
            Application.EnableVisualStyles();
            Application.Run(new UniMailTray());
            return;
        }
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string runtime = Path.Combine(root, @"runtime\pythonw.exe");
        string script = Path.Combine(root, @"app\main.py");
        try {
            var info = new ProcessStartInfo(runtime, "-B \"" + script + "\"");
            // Headless mode is for the portable-package acceptance test.
            if (args.Length == 3 && args[0] == "--headless" && args[1] == "--data-dir") {
                string folder = Path.GetFullPath(args[2]);
                info.Arguments += " --headless --data-dir \"" + folder.TrimEnd('\\') + "\"";
            }
            info.WorkingDirectory = root;
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            Process.Start(info);
        } catch (Exception ex) {
            MessageBox.Show("UniMail could not start.\n" + ex.Message, "UniMail", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }
}
