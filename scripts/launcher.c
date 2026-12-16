// 极简启动器：双击后在自己的目录里跑 `pythonw -X utf8 -m copilot gui`。
// 编译：gcc launcher.c -O2 -mwindows -luser32 -o ..\ArknightsCopilot.exe
#include <windows.h>
#include <wchar.h>

static void show_error(const wchar_t *message) {
    MessageBoxW(NULL, message, L"Arknights Copilot", MB_ICONERROR | MB_OK);
}

static int find_python(wchar_t *out, DWORD size) {
    static const wchar_t *venv = L".venv\\Scripts\\pythonw.exe";
    if (GetFileAttributesW(venv) != INVALID_FILE_ATTRIBUTES) {
        lstrcpynW(out, venv, (int)size);
        return 1;
    }
    static const wchar_t *names[] = {L"pythonw.exe", L"python.exe", L"pyw.exe", L"py.exe"};
    for (int i = 0; i < 4; ++i) {
        DWORD n = SearchPathW(NULL, names[i], NULL, size, out, NULL);
        if (n > 0 && n < size) {
            return 1;
        }
    }
    return 0;
}

int WINAPI WinMain(HINSTANCE instance, HINSTANCE prev, LPSTR cmdline, int show) {
    (void)instance;
    (void)prev;
    (void)cmdline;
    (void)show;

    wchar_t home[MAX_PATH];
    if (GetModuleFileNameW(NULL, home, MAX_PATH) == 0) {
        show_error(L"无法确定程序所在目录。");
        return 1;
    }
    wchar_t *slash = wcsrchr(home, L'\\');
    if (slash != NULL) {
        *slash = L'\0';
    }
    SetCurrentDirectoryW(home);

    wchar_t python[MAX_PATH] = {0};
    if (!find_python(python, MAX_PATH)) {
        show_error(L"找不到 Python。\n\n请先安装 64 位 Python 3.11 或更高版本，\n再双击项目根目录的「一键配置.cmd」。\n\n或双击 launch-gui.cmd 查看详细错误。");
        return 1;
    }

    wchar_t command[2048];
    wsprintfW(command, L"\"%ls\" -X utf8 -m copilot gui", python);

    STARTUPINFOW start = {0};
    start.cb = sizeof(start);
    PROCESS_INFORMATION process = {0};
    if (!CreateProcessW(NULL, command, NULL, NULL, FALSE, 0, NULL, home, &start, &process)) {
        show_error(L"启动失败：无法运行 Python。\n请双击同目录的 launch-gui.cmd 查看详细错误。");
        return 1;
    }
    CloseHandle(process.hThread);
    CloseHandle(process.hProcess);
    return 0;
}
