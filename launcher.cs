using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class Program
{
    [STAThread]
    private static int Main()
    {
        string appDir = AppDomain.CurrentDomain.BaseDirectory;
        string scriptPath = Path.Combine(appDir, "mouse_clipboard_tool.py");

        if (!File.Exists(scriptPath))
        {
            MessageBox.Show(
                "找不到 mouse_clipboard_tool.py，请把 exe 和脚本放在同一个文件夹。",
                "启动失败",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
            return 1;
        }

        string pythonw = FindPythonw();
        if (pythonw == null)
        {
            MessageBox.Show(
                "找不到 pythonw.exe。请先安装 Python，或把 Python 加入 PATH。",
                "启动失败",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
            return 1;
        }

        try
        {
            ProcessStartInfo startInfo = new ProcessStartInfo
            {
                FileName = pythonw,
                Arguments = Quote(scriptPath),
                WorkingDirectory = appDir,
                UseShellExecute = false,
                CreateNoWindow = true
            };

            Process.Start(startInfo);
            return 0;
        }
        catch (Exception ex)
        {
            MessageBox.Show(
                "无法启动 Python 脚本：\n" + ex.Message,
                "启动失败",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
            return 1;
        }
    }

    private static string FindPythonw()
    {
        List<string> candidates = new List<string>
        {
            Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "pythonw.exe"),
            @"D:\python\pythonw.exe",
            @"C:\Python313\pythonw.exe",
            @"C:\Python312\pythonw.exe",
            @"C:\Python311\pythonw.exe",
            @"C:\Python310\pythonw.exe"
        };

        string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        if (!string.IsNullOrEmpty(localAppData))
        {
            string pythonRoot = Path.Combine(localAppData, "Programs", "Python");
            if (Directory.Exists(pythonRoot))
            {
                try
                {
                    string[] dirs = Directory.GetDirectories(pythonRoot, "Python3*");
                    Array.Sort(dirs);
                    Array.Reverse(dirs);
                    foreach (string dir in dirs)
                    {
                        candidates.Add(Path.Combine(dir, "pythonw.exe"));
                    }
                }
                catch
                {
                }
            }
        }

        foreach (string candidate in candidates)
        {
            if (File.Exists(candidate))
            {
                return candidate;
            }
        }

        string path = Environment.GetEnvironmentVariable("PATH") ?? "";
        foreach (string dir in path.Split(Path.PathSeparator))
        {
            try
            {
                string trimmed = dir.Trim();
                if (string.IsNullOrEmpty(trimmed))
                {
                    continue;
                }
                string candidate = Path.Combine(trimmed, "pythonw.exe");
                if (File.Exists(candidate))
                {
                    return candidate;
                }
            }
            catch
            {
            }
        }

        string pyw = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "pyw.exe");
        if (File.Exists(pyw))
        {
            return pyw;
        }

        return null;
    }

    private static string Quote(string value)
    {
        return "\"" + value.Replace("\"", "\\\"") + "\"";
    }
}
