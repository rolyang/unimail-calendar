using System;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

// Runs the release tray class and selects its real context-menu item, without
// moving the user's mouse or interacting with another application's tray icon.
internal class TrayMenuProbe {
    [STAThread]
    static void Main(string[] args) {
        Application.EnableVisualStyles();
        Type type = Assembly.LoadFrom(args[0]).GetType("UniMailTray", true);
        var context = (ApplicationContext)Activator.CreateInstance(type, true);
        var menu = (ContextMenuStrip)type.GetField("menu", BindingFlags.NonPublic | BindingFlags.Instance).GetValue(context);
        var timer = new Timer { Interval = 200 };
        timer.Tick += delegate {
            if (!File.Exists(args[1])) return;
            timer.Stop();
            menu.Items[3].PerformClick();
        };
        timer.Start();
        Application.Run(context);
        timer.Dispose();
    }
}
