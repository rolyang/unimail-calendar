using System;
using System.Collections.Generic;
using System.Drawing;
using System.Text;
using System.Threading;
using System.Windows.Forms;

// Standard streams are private inherited pipes. They carry menu actions and
// notification text; credentials never pass through the tray process.
internal sealed class UniMailTray : ApplicationContext {
    private readonly Control dispatcher = new Control();
    private readonly NotifyIcon icon = new NotifyIcon();
    private readonly ContextMenuStrip menu = new ContextMenuStrip();
    private readonly Queue<string[]> notices = new Queue<string[]>();
    private string[] current;
    private bool exiting;

    internal UniMailTray() {
        var handle = dispatcher.Handle;
        menu.Items.Add("打开日历", null, delegate { Emit("open"); });
        menu.Items.Add("立即收取", null, delegate { Emit("sync"); });
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add("退出 UniMail", null, delegate { Emit("quit"); });
        icon.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        icon.Text = "UniMail Calendar";
        icon.ContextMenuStrip = menu;
        icon.MouseClick += delegate(object sender, MouseEventArgs e) {
            if (e.Button == MouseButtons.Left) Emit("open");
        };
        icon.BalloonTipClicked += delegate {
            if (current != null) Emit("mail " + current[1]);
            FinishNotice();
        };
        icon.BalloonTipClosed += delegate { FinishNotice(); };
        icon.Visible = true;
        var reader = new Thread(ReadCommands);
        reader.IsBackground = true;
        reader.Start();
        Emit("ready");
    }

    private void Emit(string value) {
        try {
            Console.Out.WriteLine(value);
            Console.Out.Flush();
        } catch (System.IO.IOException) { ExitThread(); }
    }

    private static string Decode(string encoded) {
        return Encoding.UTF8.GetString(Convert.FromBase64String(encoded));
    }

    private void ReadCommands() {
        try {
            string line;
            while ((line = Console.In.ReadLine()) != null) {
                string command = line;
                dispatcher.BeginInvoke((Action)delegate { ProcessCommand(command); });
            }
        } catch (System.IO.IOException) {
        } catch (InvalidOperationException) { return; }
        try { dispatcher.BeginInvoke((Action)ExitThread); } catch (InvalidOperationException) {}
    }

    private void ProcessCommand(string line) {
        string[] fields = line.Split(' ');
        if (fields[0] == "quit") {
            ExitThread();
        } else if (fields[0] == "lang" && fields.Length == 2) {
            string[] labels = fields[1] == "de" ? new[] {"Kalender öffnen","Jetzt abrufen","UniMail beenden"}
                : fields[1] == "en" ? new[] {"Open calendar","Sync now","Quit UniMail"}
                : new[] {"打开日历","立即收取","退出 UniMail"};
            menu.Items[0].Text=labels[0]; menu.Items[1].Text=labels[1]; menu.Items[3].Text=labels[2];
        } else if (fields[0] == "new" && fields.Length == 4) {
            notices.Enqueue(fields);
            ShowNext();
        }
    }

    private void ShowNext() {
        if (exiting || current != null || notices.Count == 0) return;
        current = notices.Dequeue();
        icon.ShowBalloonTip(7000, Decode(current[2]), Decode(current[3]), ToolTipIcon.Info);
    }

    private void FinishNotice() {
        if (current == null || exiting) return;
        current = null;
        dispatcher.BeginInvoke((Action)ShowNext);
    }

    protected override void ExitThreadCore() {
        if (exiting) return;
        exiting = true;
        icon.Visible = false;
        icon.Dispose();
        menu.Dispose();
        dispatcher.Dispose();
        base.ExitThreadCore();
    }
}
