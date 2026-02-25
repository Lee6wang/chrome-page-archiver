"""
main.py - Entry point for the Chrome Page Archiving Tool.
"""

import logging
import tkinter as tk
from tkinter import messagebox

from gui_app import ArchiveApp

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)


def on_close(app: ArchiveApp, root: tk.Tk) -> None:
    if app._worker_thread and app._worker_thread.is_alive():
        if not messagebox.askyesno("确认退出", "正在归档中，确定退出？"):
            return
    app._stop_event.set()
    app.client.disconnect()
    root.destroy()


def main() -> None:
    root = tk.Tk()
    root.title("Chrome 页面归档工具")
    root.minsize(800, 650)

    app = ArchiveApp(root)
    root.protocol("WM_DELETE_WINDOW", lambda: on_close(app, root))

    root.mainloop()


if __name__ == "__main__":
    main()
