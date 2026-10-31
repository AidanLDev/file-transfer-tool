"""File Transfer Tool - GUI for transferring media files to the Pi Plex server."""

import queue
import threading
import tkinter as tk
from tkinter import filedialog, simpledialog, ttk

import transfer as transfer_mod
from config import Settings
from remote_browser import RemoteFolderDialog

MEDIA_FILETYPES = [
    ("Media files", "*.mkv *.mp4 *.avi *.mov *.m4v *.wmv *.flv *.webm *.mp3 *.flac *.srt"),
    ("Video files", "*.mkv *.mp4 *.avi *.mov *.m4v *.wmv *.flv *.webm"),
    ("Subtitle files", "*.srt *.sub *.ass"),
    ("All files", "*.*"),
]

POLL_INTERVAL_MS = 100


class FileTransferApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("File Transfer Tool")
        self.root.geometry("560x400")
        self.root.minsize(480, 360)

        self.settings = Settings()
        self.selected_paths: list[str] = []
        self.msg_queue: queue.Queue = queue.Queue()

        main = ttk.Frame(root, padding=12)
        main.pack(fill=tk.BOTH, expand=True)

        # --- Source selection ---
        source_frame = ttk.LabelFrame(main, text="Source", padding=8)
        source_frame.pack(fill=tk.BOTH, expand=True)

        button_row = ttk.Frame(source_frame)
        button_row.pack(fill=tk.X)

        ttk.Button(button_row, text="Select Media File(s)...", command=self.select_files).pack(
            side=tk.LEFT
        )
        ttk.Button(button_row, text="Select Folder...", command=self.select_folder).pack(
            side=tk.LEFT, padx=(8, 0)
        )
        ttk.Button(button_row, text="Clear", command=self.clear_selection).pack(
            side=tk.LEFT, padx=(8, 0)
        )

        self.selection_list = tk.Listbox(source_frame, height=5)
        self.selection_list.pack(fill=tk.BOTH, expand=True, pady=(8, 0))

        # --- Destination ---
        dest_frame = ttk.LabelFrame(main, text="Destination (Pi)", padding=8)
        dest_frame.pack(fill=tk.X, pady=(8, 0))

        target_text = (
            f"Target: {self.settings.ssh_target}"
            if self.settings.is_configured
            else "Not configured — set PI_USER and PI_HOST in .env"
        )
        ttk.Label(dest_frame, text=target_text).pack(anchor=tk.W)

        dest_row = ttk.Frame(dest_frame)
        dest_row.pack(fill=tk.X, pady=(6, 0))
        ttk.Label(dest_row, text="Folder:").pack(side=tk.LEFT)
        self.dest_var = tk.StringVar(value=self.settings.default_dest)
        ttk.Entry(dest_row, textvariable=self.dest_var).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 0)
        )
        self.browse_button = ttk.Button(dest_row, text="Browse Pi...", command=self.browse_remote)
        self.browse_button.pack(side=tk.LEFT, padx=(6, 0))
        if not self.settings.is_configured:
            self.browse_button.state(["disabled"])

        # --- Transfer ---
        self.transfer_button = ttk.Button(main, text="Transfer", command=self.start_transfer)
        self.transfer_button.pack(fill=tk.X, pady=(8, 0))
        if not self.settings.is_configured:
            self.transfer_button.state(["disabled"])

        self.progress = ttk.Progressbar(main, mode="determinate")
        self.progress.pack(fill=tk.X, pady=(8, 0))

        self.status_var = tk.StringVar(value="No files selected")
        ttk.Label(main, textvariable=self.status_var, anchor=tk.W).pack(fill=tk.X, pady=(8, 0))

        self.root.after(POLL_INTERVAL_MS, self._poll_queue)

    # --- Source selection handlers ---

    def select_files(self):
        paths = filedialog.askopenfilenames(
            title="Select media file(s)",
            initialdir=self.settings.default_source,
            filetypes=MEDIA_FILETYPES,
        )
        if paths:
            self.selected_paths = list(paths)
            self.refresh_selection_list()

    def select_folder(self):
        path = filedialog.askdirectory(
            title="Select media folder", initialdir=self.settings.default_source
        )
        if path:
            self.selected_paths = [path]
            self.refresh_selection_list()

    def clear_selection(self):
        self.selected_paths = []
        self.refresh_selection_list()

    def refresh_selection_list(self):
        self.selection_list.delete(0, tk.END)
        for path in self.selected_paths:
            self.selection_list.insert(tk.END, path)
        count = len(self.selected_paths)
        self.status_var.set("No files selected" if count == 0 else f"{count} item(s) selected")

    # --- Destination ---

    def browse_remote(self):
        dialog = RemoteFolderDialog(
            self.root, self.settings, initial_path=self.dest_var.get().strip() or "/"
        )
        self.root.wait_window(dialog)
        if dialog.selected_path:
            self.dest_var.set(dialog.selected_path)

    # --- Transfer ---

    def start_transfer(self, password: str | None = None):
        if not self.selected_paths:
            self.status_var.set("Select a file or folder first")
            return
        dest = self.dest_var.get().strip()
        if not dest:
            self.status_var.set("Enter a destination folder on the Pi")
            return

        self.transfer_button.state(["disabled"])
        self.progress["value"] = 0
        self.status_var.set(f"Connecting to {self.settings.ssh_target}...")

        thread = threading.Thread(
            target=self._worker,
            args=(list(self.selected_paths), dest, password),
            daemon=True,
        )
        thread.start()

    def _worker(self, paths: list[str], dest: str, password: str | None):
        try:
            client = transfer_mod.connect(
                self.settings.pi_host, self.settings.pi_port, self.settings.pi_user, password
            )
        except transfer_mod.AuthenticationRequired:
            self.msg_queue.put(("auth",))
            return
        except Exception as exc:
            self.msg_queue.put(("error", f"Connection failed: {exc}"))
            return

        try:
            total = transfer_mod.total_size(paths)
            self.msg_queue.put(("total", total))
            transfer_mod.transfer(
                client,
                paths,
                dest,
                lambda done, name: self.msg_queue.put(("progress", done, name)),
            )
            scan_note = ""
            if self.settings.plex_token:
                self.msg_queue.put(("status", "Transfer complete — asking Plex to scan..."))
                try:
                    library = transfer_mod.scan_plex_library(client, self.settings.plex_token, dest)
                    scan_note = f", Plex scanning {library}"
                except Exception as exc:
                    scan_note = f", but Plex scan failed: {exc}"
            self.msg_queue.put(("done", len(paths), scan_note))
        except Exception as exc:
            self.msg_queue.put(("error", f"Transfer failed: {exc}"))
        finally:
            client.close()

    def _poll_queue(self):
        try:
            while True:
                msg = self.msg_queue.get_nowait()
                self._handle_message(msg)
        except queue.Empty:
            pass
        self.root.after(POLL_INTERVAL_MS, self._poll_queue)

    def _handle_message(self, msg: tuple):
        kind = msg[0]
        if kind == "total":
            self.progress["maximum"] = max(msg[1], 1)
        elif kind == "progress":
            done, name = msg[1], msg[2]
            self.progress["value"] = done
            total = self.progress["maximum"]
            self.status_var.set(f"{done / 1e6:,.1f} / {total / 1e6:,.1f} MB — {name}")
        elif kind == "done":
            self.progress["value"] = self.progress["maximum"]
            self.status_var.set(f"Transfer complete — {msg[1]} item(s) sent{msg[2]}")
            self.transfer_button.state(["!disabled"])
        elif kind == "status":
            self.status_var.set(msg[1])
        elif kind == "error":
            self.status_var.set(msg[1])
            self.transfer_button.state(["!disabled"])
        elif kind == "auth":
            self._prompt_password_and_retry()

    def _prompt_password_and_retry(self):
        password = simpledialog.askstring(
            "SSH Password",
            f"Key authentication failed.\nPassword for {self.settings.ssh_target}:",
            show="*",
            parent=self.root,
        )
        if password:
            self.start_transfer(password=password)
        else:
            self.status_var.set("Transfer cancelled — authentication required")
            self.transfer_button.state(["!disabled"])


def main():
    root = tk.Tk()
    FileTransferApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
