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

            using (Stream iconResource = OpenResource("ocr-cli.ico"))
            using (var icon = new Icon(iconResource))
            using (var session = new SetupSession(release))
            using (var window = new SetupWindow(release, session))
            {
                window.Icon = icon;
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
}

internal enum SetupAction
{
    ProbeRuntime,
    InstallRuntime,
    Install
}

internal sealed class SetupSession : IDisposable
{
    private readonly string release;
    private readonly string scratch;

    internal SetupSession(string release)
    {
        this.release = release;
        scratch = Path.Combine(Path.GetTempPath(), "pdomain-ocr-cli-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(scratch);
        try
        {
            foreach (string name in new[] { "install.ps1", "setup-worker.ps1", "ocr-cli.ico" })
            {
                using (Stream source = Setup.OpenResource(name))
                using (var file = new FileStream(Path.Combine(scratch, name), FileMode.CreateNew))
                    source.CopyTo(file);
            }
        }
        catch
        {
            Dispose();
            throw;
        }
    }

    internal int Run(SetupAction action, bool downloadModels, bool checkUpdates, IProgress<string> output)
    {
        string powerShell = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.System),
            @"WindowsPowerShell\v1.0\powershell.exe");
        string worker = Path.Combine(scratch, "setup-worker.ps1");
        string arguments = "-STA -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File \"" +
            worker + "\" -Mode " + action + " -ReleaseTag " + release;
        if (action == SetupAction.Install)
        {
            if (!downloadModels)
                arguments += " -SkipModels";
            if (checkUpdates)
                arguments += " -AutoUpdateCheck";
        }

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

    public void Dispose()
    {
        try
        {
            Directory.Delete(scratch, true);
        }
        catch (IOException error)
        {
            Trace.TraceWarning("Could not remove temporary setup files: " + error.Message);
        }
        catch (UnauthorizedAccessException error)
        {
            Trace.TraceWarning("Could not remove temporary setup files: " + error.Message);
        }
    }
}

internal sealed class SetupWindow : Form
{
    private readonly SetupSession session;
    private readonly Label modelExplanation = new Label
    {
        Text = "DocTR is the included OCR engine. Its models find and read text on scanned pages. " +
            "Separate machine-learning layout files help identify page regions and their reading order. " +
            "If you skip this step, OCR downloads any missing model files the first time you run it.",
        AutoSize = true
    };
    private readonly CheckBox downloadModels = new CheckBox
    {
        Text = "Pre-download DocTR OCR and page layout model files",
        Checked = true, AutoSize = true, Enabled = false
    };
    private readonly CheckBox checkUpdates = new CheckBox
    {
        Text = "Automatically check for updates", AutoSize = true, Enabled = false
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
    private readonly Button install = new Button { Text = "Install", AutoSize = true, Enabled = false };
    private readonly Button runtime = new Button { AutoSize = true, Visible = false };
    private readonly Button close = new Button { Text = "Cancel", AutoSize = true, Enabled = false };
    private bool running;
    private bool runtimeReady;
    private bool installRuntimeOffered;

    internal int Result { get; private set; }

    internal SetupWindow(string release, SetupSession session)
    {
        this.session = session;
        Result = 1602;
        Text = "Install OCR CLI " + release;
        Size = new Size(680, 460);
        MinimumSize = new Size(550, 360);
        StartPosition = FormStartPosition.CenterScreen;
        status.Text = "Checking the Microsoft Visual C++ Redistributable (x64).";

        var layout = new TableLayoutPanel
        {
            Dock = DockStyle.Fill, Padding = new Padding(12), ColumnCount = 1, RowCount = 7
        };
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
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
        buttons.Controls.Add(runtime);
        layout.Controls.Add(status, 0, 0);
        layout.Controls.Add(modelExplanation, 0, 1);
        layout.Controls.Add(downloadModels, 0, 2);
        layout.Controls.Add(checkUpdates, 0, 3);
        layout.Controls.Add(progress, 0, 4);
        layout.Controls.Add(log, 0, 5);
        layout.Controls.Add(buttons, 0, 6);
        layout.SizeChanged += delegate
        {
            int width = layout.ClientSize.Width - layout.Padding.Horizontal - modelExplanation.Margin.Horizontal;
            modelExplanation.MaximumSize = new Size(Math.Max(1, width), 0);
        };
        Controls.Add(layout);

        AcceptButton = install;
        CancelButton = close;
        Shown += async delegate { await CheckRuntime(); };
        install.Click += Install;
        runtime.Click += HandleRuntimeAction;
        close.Click += delegate { Close(); };
        FormClosing += delegate(object sender, FormClosingEventArgs closing) { closing.Cancel = running; };
    }

    private async Task<int> Run(SetupAction action, string message)
    {
        bool models = downloadModels.Checked;
        bool updates = checkUpdates.Checked;
        running = true;
        install.Enabled = false;
        runtime.Enabled = false;
        close.Enabled = false;
        downloadModels.Enabled = false;
        checkUpdates.Enabled = false;
        progress.Style = ProgressBarStyle.Marquee;
        progress.Visible = true;
        status.Text = message;
        var output = new Progress<string>(line =>
        {
            if (!IsDisposed)
                log.AppendText(line + Environment.NewLine);
        });

        try
        {
            return await Task.Run(() => session.Run(action, models, updates, output));
        }
        catch (Exception error)
        {
            log.AppendText(error.Message + Environment.NewLine);
            return 1;
        }
        finally
        {
            running = false;
            progress.Visible = false;
            close.Enabled = true;
            runtime.Enabled = true;
        }
    }

    private async Task CheckRuntime()
    {
        int result = await Run(SetupAction.ProbeRuntime, "Checking the Microsoft Visual C++ Redistributable (x64).");
        ShowRuntimeStatus(result);
    }

    private void ShowRuntimeStatus(int result)
    {
        runtimeReady = result == 0;
        installRuntimeOffered = result == 2;
        install.Enabled = runtimeReady;
        downloadModels.Enabled = runtimeReady;
        checkUpdates.Enabled = runtimeReady;
        runtime.Visible = !runtimeReady && result != 3010;
        runtime.Text = installRuntimeOffered ? "Install Visual C++ Runtime" : "Check Again";

        if (result == 3010)
        {
            Result = result;
            close.Text = "Close";
            status.Text = "Restart Windows, then reopen Setup to install OCR CLI.";
        }
        else if (runtimeReady)
            status.Text = "Visual C++ runtime is ready. Install pdomain-ocr for this Windows account.";
        else if (installRuntimeOffered)
            status.Text = "Install the Microsoft Visual C++ Redistributable (x64) before installing OCR CLI. Windows will ask for administrator permission.";
        else
            status.Text = "Setup could not check the Visual C++ runtime. See the log below.";
    }

    private async void HandleRuntimeAction(object sender, EventArgs args)
    {
        if (running || runtimeReady)
            return;
        if (!installRuntimeOffered)
        {
            await CheckRuntime();
            return;
        }

        int result = await Run(SetupAction.InstallRuntime, "Installing the Microsoft Visual C++ Redistributable (x64).");
        if (result == 3010)
        {
            Result = result;
            runtime.Visible = false;
            close.Text = "Close";
            status.Text = "Restart Windows, then reopen Setup to install OCR CLI.";
        }
        else if (result == 0)
        {
            await CheckRuntime();
        }
        else
        {
            status.Text = "Visual C++ runtime setup did not finish. See the log below.";
        }
    }

    private async void Install(object sender, EventArgs args)
    {
        if (running || !runtimeReady)
            return;

        Result = await Run(SetupAction.Install, "Installing OCR CLI. Setup may take several minutes.");
        close.Text = "Close";
        runtime.Visible = false;
        if (Result == 0)
            status.Text = "OCR CLI is ready. Open a new terminal and run pdomain-ocr --help.";
        else if (Result == 3010)
            status.Text = "Setup is complete. Restart Windows before running OCR.";
        else
        {
            await CheckRuntime();
            if (runtimeReady)
            {
                status.Text = "Setup did not finish. See the log below.";
                install.Text = "Retry";
            }
        }
    }
}
