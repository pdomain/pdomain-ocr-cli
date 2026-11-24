using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;

internal static class Setup
{
    [STAThread]
    private static int Main()
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        try
        {
            string release;
            using (var reader = new StreamReader(OpenResource("release-tag")))
                release = reader.ReadToEnd();
            if (!Regex.IsMatch(release, @"\Av[0-9]+\.[0-9]+\.[0-9]+\z"))
                throw new InvalidDataException("Setup has an invalid release tag.");

            using (var window = new SetupWindow(release))
            {
                Application.Run(window);
                return window.Result;
            }
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, "OCR CLI Setup", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    internal static Stream OpenResource(string name)
    {
        Stream resource = Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
        if (resource == null)
            throw new InvalidDataException("Setup is missing " + name + ".");
        return resource;
    }

    internal static int Install(string release, bool downloadModels, bool checkUpdates, IProgress<string> output)
    {
        string scratch = Path.Combine(Path.GetTempPath(), "pdomain-ocr-cli-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(scratch);
        try
        {
            foreach (string name in new[] { "install.ps1", "setup-worker.ps1" })
            {
                using (Stream source = OpenResource(name))
                using (var file = new FileStream(Path.Combine(scratch, name), FileMode.CreateNew))
                    source.CopyTo(file);
            }

            string powerShell = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.System),
                @"WindowsPowerShell\v1.0\powershell.exe");
            string worker = Path.Combine(scratch, "setup-worker.ps1");
            string arguments = "-STA -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File \"" +
                worker + "\" -Mode Install -ReleaseTag " + release;
            if (!downloadModels)
                arguments += " -SkipModels";
            if (checkUpdates)
                arguments += " -AutoUpdateCheck";

            var start = new ProcessStartInfo(powerShell, arguments)
            {
                WorkingDirectory = scratch,
                CreateNoWindow = true,
                UseShellExecute = false,
                RedirectStandardOutput = true,
                RedirectStandardError = true
            };
            using (var process = new Process { StartInfo = start })
            {
                process.OutputDataReceived += delegate(object sender, DataReceivedEventArgs line)
                {
                    if (line.Data != null)
                        output.Report(line.Data);
                };
                process.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs line)
                {
                    if (line.Data != null)
                        output.Report(line.Data);
                };
                if (!process.Start())
                    throw new InvalidOperationException("Windows PowerShell did not start.");
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();
                process.WaitForExit();
                return process.ExitCode;
            }
        }
        finally
        {
            try
            {
                Directory.Delete(scratch, true);
            }
            catch (IOException error)
            {
                output.Report("Could not remove temporary setup files: " + error.Message);
            }
            catch (UnauthorizedAccessException error)
            {
                output.Report("Could not remove temporary setup files: " + error.Message);
            }
        }
    }
}

internal sealed class SetupWindow : Form
{
    private readonly string release;
    private readonly CheckBox downloadModels = new CheckBox
    {
        Text = "Download DocTR OCR and page layout models", Checked = true, AutoSize = true
    };
    private readonly CheckBox checkUpdates = new CheckBox
    {
        Text = "Automatically check for updates", AutoSize = true
    };
    private readonly TextBox log = new TextBox
    {
        Dock = DockStyle.Fill, Multiline = true, ReadOnly = true,
        ScrollBars = ScrollBars.Vertical, AccessibleName = "Setup log"
    };
    private readonly Label status = new Label
    {
        Dock = DockStyle.Fill, AutoSize = true, AccessibleName = "Setup status"
    };
    private readonly ProgressBar progress = new ProgressBar { Dock = DockStyle.Fill, Visible = false };
    private readonly Button install = new Button { Text = "Install", AutoSize = true };
    private readonly Button close = new Button { Text = "Cancel", AutoSize = true };
    private bool running;

    internal int Result { get; private set; }

    internal SetupWindow(string release)
    {
        this.release = release;
        Result = 1602;
        Text = "Install OCR CLI " + release;
        Size = new Size(630, 460);
        MinimumSize = new Size(500, 360);
        StartPosition = FormStartPosition.CenterScreen;
        status.Text = "Install pdomain-ocr for this Windows account.";

        var layout = new TableLayoutPanel
        {
            Dock = DockStyle.Fill, Padding = new Padding(12), ColumnCount = 1, RowCount = 6
        };
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));

        var buttons = new FlowLayoutPanel
        {
            Dock = DockStyle.Fill, AutoSize = true, FlowDirection = FlowDirection.RightToLeft,
            WrapContents = false
        };
        buttons.Controls.Add(close);
        buttons.Controls.Add(install);
        layout.Controls.Add(status, 0, 0);
        layout.Controls.Add(downloadModels, 0, 1);
        layout.Controls.Add(checkUpdates, 0, 2);
        layout.Controls.Add(progress, 0, 3);
        layout.Controls.Add(log, 0, 4);
        layout.Controls.Add(buttons, 0, 5);
        Controls.Add(layout);

        AcceptButton = install;
        CancelButton = close;
        install.Click += Install;
        close.Click += delegate { Close(); };
        FormClosing += delegate(object sender, FormClosingEventArgs closing) { closing.Cancel = running; };
    }

    private async void Install(object sender, EventArgs args)
    {
        running = true;
        bool models = downloadModels.Checked;
        bool updates = checkUpdates.Checked;
        install.Enabled = false;
        close.Enabled = false;
        downloadModels.Enabled = false;
        checkUpdates.Enabled = false;
        log.Clear();
        progress.Style = ProgressBarStyle.Marquee;
        progress.Visible = true;
        status.Text = "Installing OCR CLI. Setup may take several minutes.";
        var output = new Progress<string>(line =>
        {
            if (!IsDisposed)
                log.AppendText(line + Environment.NewLine);
        });

        try
        {
            Result = await Task.Run(() => Setup.Install(release, models, updates, output));
        }
        catch (Exception error)
        {
            Result = 1;
            log.AppendText(error.Message + Environment.NewLine);
        }
        finally
        {
            running = false;
            progress.Visible = false;
            close.Enabled = true;
            close.Text = "Close";
        }

        if (Result == 0)
            status.Text = "OCR CLI is ready. Open a new terminal and run pdomain-ocr --help.";
        else if (Result == 3010)
            status.Text = "Setup is complete. Restart Windows before running OCR.";
        else
        {
            status.Text = "Setup did not finish. See the log below.";
            install.Text = "Retry";
            install.Enabled = true;
            downloadModels.Enabled = true;
            checkUpdates.Enabled = true;
        }
    }
}
