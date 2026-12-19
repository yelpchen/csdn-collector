import os
import sys
import threading
import traceback


def report_error(exc_type, exc, tb):
    from tkinter import messagebox
    stack = traceback.extract_tb(tb)
    location = f"{os.path.basename(stack[-1].filename)} 第 {stack[-1].lineno} 行" if stack else "启动阶段"
    messagebox.showerror("CSDN 采集清洗工具", f"{exc_type.__name__} · {location}\n请检查运行环境及目录权限。")


def main():
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        if stream is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
        elif hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.excepthook = report_error
    threading.excepthook = lambda args: report_error(args.exc_type, args.exc_value, args.exc_traceback)
    from csdn_collector.gui import Collector
    app = Collector()
    app.report_callback_exception = report_error
    if "--self-test" in sys.argv:
        app.withdraw()
        app.update_idletasks()
        app.destroy()
        return
    app.mainloop()


if __name__ == "__main__":
    main()
